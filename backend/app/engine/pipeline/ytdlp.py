"""yt-dlp subprocess로 라이브를 녹화하는 파이프라인 (Chzzk/TwitCasting/YouTube)."""

from __future__ import annotations

import asyncio
import asyncio.subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.config import get_settings
from app.core.errors import describe_output
from app.core.logger import logger
from app.core.process import SPAWN_OPTIONS, drain, kill_tree, run_captured
from app.core.utils import ffmpeg_supports_extension_picky

from app.engine.pipeline.meter import TransferMeter
from app.engine.pipeline.state import RecordingState
from app.engine.youtube_cookies import is_youtube_url


@dataclass(frozen=True)
class _StreamInput:
    """ffmpeg에 전달할 개별 입력 스트림 정보."""

    url: str
    http_headers: dict[str, str]
    cookies: Optional[str] = None
    manifest_stream_number: int = 0
    protocol: Optional[str] = None
    acodec: Optional[str] = None


class YtdlpLivePipeline:
    """yt-dlp URL 추출 + ffmpeg 직접 녹화 파이프라인.

    yt-dlp는 라이브 HLS에 무조건 ffmpegFD를 사용하므로(--downloader native 무시),
    yt-dlp를 URL 추출 용도로만 쓰고 ffmpeg은 직접 제어한다.

    FFmpegPipeline과 동일한 인터페이스를 구현하므로 conductor.py에서
    별도 분기 없이 교체 사용 가능하다.
    """

    # quality 문자열 → yt-dlp format 문자열 매핑
    # YouTube 라이브는 합본 포맷 없이 video-only + audio-only HLS를 분리 제공하는 경우가
    # 많아, 합본 우선 후 분리 스트림(bestvideo+bestaudio)으로 폴백한다.
    _QUALITY_MAP: dict[str, str] = {
        "best":  "best/bestvideo+bestaudio",
        "1080p": "best[height<=1080]/bestvideo[height<=1080]+bestaudio/best/bestvideo+bestaudio",
        "720p":  "best[height<=720]/bestvideo[height<=720]+bestaudio/best/bestvideo+bestaudio",
        "480p":  "best[height<=480]/bestvideo[height<=480]+bestaudio/best/bestvideo+bestaudio",
    }

    # 녹화 형식(확장자) → ffmpeg 출력 옵션.
    # MP4는 조각 단위로 쓴다. 일반 MP4는 끝낼 때 색인을 쓰므로 중간에 끊기면 파일이 열리지 않는다.
    # MKV·MP4는 텍스트 자막까지 담으려다 실패할 수 있어 TS처럼 영상과 음성만 담는다.
    _CONTAINER_ARGS: dict[str, list[str]] = {
        "ts": ["-f", "mpegts"],
        "mkv": ["-sn", "-dn", "-f", "matroska"],
        "mp4": [
            "-sn", "-dn", "-f", "mp4",
            "-movflags", "+frag_keyframe+delay_moov+default_base_moof",
        ],
    }

    #: 방송 서버가 이 시간(마이크로초) 동안 아무것도 보내지 않으면 그 연결을 포기한다.
    #: 제한이 없으면 ffmpeg는 응답을 멈춘 서버를 끝없이 기다린다.
    _READ_TIMEOUT_US = 20_000_000
    #: yt-dlp가 방송 주소를 추출하는 데 허용하는 시간(초).
    _EXTRACT_TIMEOUT = 120.0
    #: 중지를 요청한 뒤 강제로 끝내기까지 기다리는 시간(초).
    _STOP_TIMEOUT = 10.0
    #: 녹화 통계를 갱신하는 주기(초).
    _STATS_INTERVAL = 2.0
    #: 파일이 이 횟수만큼 연속으로 자라지 않으면(약 5분) 멈춘 것으로 보고 다시 시작하게 한다.
    #: 방송인이 잠시 끊겨 새 조각이 없는 동안은 ffmpeg가 스스로 기다리므로 넉넉히 잡는다.
    _STALL_TICKS = 150

    def __init__(self, channel_id: str) -> None:
        self._channel_id = channel_id
        self._state = RecordingState.IDLE
        self._process: Optional[asyncio.subprocess.Process] = None
        self._output_path: Optional[str] = None
        self._start_time: Optional[datetime] = None
        self._end_time: Optional[datetime] = None
        self._stalled = False
        self._failure: Optional[str] = None
        self._meter = TransferMeter()
        # 정상 종료·오류·중지 중 무엇으로 끝났든 켜진다.
        self._finished = asyncio.Event()
        # asyncio는 태스크를 약하게만 참조하므로 끝날 때까지 들고 있는다.
        self._background: list[asyncio.Task] = []

    @property
    def state(self) -> RecordingState:
        return self._state

    @property
    def channel_id(self) -> str:
        return self._channel_id

    @property
    def output_path(self) -> Optional[str]:
        return self._output_path

    @property
    def duration_seconds(self) -> float:
        start = self._start_time
        if start is None:
            return 0.0
        return ((self._end_time or datetime.now()) - start).total_seconds()

    @property
    def file_size_bytes(self) -> int:
        return self._meter.size

    @property
    def download_speed(self) -> float:
        return self._meter.speed_mb

    @property
    def bitrate(self) -> float:
        return self._meter.bitrate_kbps

    @property
    def active_seconds(self) -> float:
        """실제로 데이터가 들어온 시간. 재시도 횟수를 다시 셀지 정하는 데 쓴다."""
        return self._meter.active_seconds

    @property
    def failure(self) -> Optional[str]:
        """녹화가 끊긴 이유. 끊기지 않았으면 None."""
        return self._failure

    @property
    def died_without_data(self) -> bool:
        """ffmpeg가 뜨기는 했지만 아무것도 받지 못하고 끝났는지."""
        return self._start_time is not None and self._finished.is_set() and self._meter.size == 0

    async def start_recording(
        self,
        stream_obj: Optional[object] = None,  # str URL (FFmpegPipeline 호환 시그니처)
        output_dir: Optional[str] = None,
        filename: Optional[str] = None,
        headers: Optional[dict[str, str]] = None,
        streamer_name: Optional[str] = None,
        title: Optional[str] = None,
        quality: str = "best",
        cookie_str: Optional[str] = None,
        fallback_cookie_file: Optional[str] = None,
        container: Optional[str] = None,
    ) -> str:
        """yt-dlp로 HLS URL을 추출한 뒤 ffmpeg으로 직접 녹화한다.

        Args:
            stream_obj: 라이브 URL 문자열 (예: https://chzzk.naver.com/live/{id})
            output_dir: 저장 디렉토리. None이면 settings.download_dir 사용.
            filename: 파일명. None이면 자동 생성.
            streamer_name: 파일명 자동 생성 시 사용할 채널명.
            title: 파일명 자동 생성 시 사용할 방송 제목.
            quality: 화질 ("best", "1080p", "720p", "480p").
            cookie_str: Chzzk 쿠키 문자열 (NID_AUT=...; NID_SES=...).
            fallback_cookie_file: 쿠키 없이 URL 추출에 실패했을 때만 쓰는 로그인 쿠키
                파일(TwitCasting). 빌려받은 사본이며 지우는 건 빌려준 쪽 몫이다.
            container: 녹화 형식("ts", "mkv", "mp4"). None이면 설정값을 쓴다.

        Returns:
            출력 파일 경로.
        """
        if self._state == RecordingState.RECORDING:
            logger.warning(f"[{self._channel_id}] 이미 녹화 중입니다.")
            return self._output_path or ""

        page_url = str(stream_obj) if stream_obj else ""
        settings = get_settings()

        if not filename:
            now = datetime.now()
            ts_str = now.strftime("%Y-%m-%d %H：%M")
            ext = container or settings.live_format or "ts"
            raw_name = f"[{streamer_name or self._channel_id}] {ts_str} {title or 'live'}"
            filename = self._clean_filename(raw_name) + f".{ext}"
        output_file = Path(output_dir or settings.download_dir) / filename

        try:
            # 저장 폴더와 ffmpeg는 주소를 추출하기 전에 확인한다. 추출은 10초 넘게 걸릴 수 있다.
            output_file.parent.mkdir(parents=True, exist_ok=True)
            ffmpeg_path = settings.resolve_ffmpeg_path()

            # ── Phase 1: yt-dlp로 스트림 URL + HTTP 헤더 추출 ──
            streams, use_stream_cookies = await self._resolve_streams(
                page_url, quality, cookie_str, fallback_cookie_file
            )

            # ── Phase 2: ffmpeg으로 직접 녹화 ──
            output_file = self._reserve_output(output_file)
            self._output_path = str(output_file)
            cmd = self._build_ffmpeg_command(
                ffmpeg_path, streams, use_stream_cookies, output_file
            )
            logger.info(
                f"[{self._channel_id}] ffmpeg 라이브 녹화 시작 (quality={quality}): {output_file}"
            )
            logger.debug(f"[{self._channel_id}] ffmpeg CMD: {self._loggable(cmd)}")
            await self._launch(cmd)
            return self._output_path
        except Exception:
            # 어느 단계에서 실패하든 ERROR로 남겨야 감시 루프가 다시 시도한다.
            self._state = RecordingState.ERROR
            raise
        finally:
            # 준비 중에 취소된 경우까지 포함해, 녹화로 이어지지 않으면 선점한 빈 파일을 치운다.
            if self._state != RecordingState.RECORDING:
                self._discard_empty_output()

    async def _resolve_streams(
        self,
        page_url: str,
        quality: str,
        cookie_str: Optional[str],
        fallback_cookie_file: Optional[str],
    ) -> tuple[list[_StreamInput], bool]:
        """스트림을 추출한다. 두 번째 값은 로그인 쿠키로 추출했는지 여부다.

        로그인 쿠키는 실패했을 때만 쓴다. 지금 되는 녹화는 그대로 두고,
        로그인 전용 라이브만 한 번 더 시도한다. yt-dlp가 로그인 요구를 여러 문구로
        알려서 문구로 가려내지 않고 추출 실패면 모두 다시 시도한다.
        """
        try:
            return await self._extract_streams(page_url, quality, cookie_str), False
        except Exception as e:
            if not fallback_cookie_file:
                raise
            logger.warning(
                f"[{self._channel_id}] 쿠키 없이 URL 추출 실패, 로그인 쿠키로 다시 시도: {e}"
            )
        return (
            await self._extract_streams(page_url, quality, None, cookie_file=fallback_cookie_file),
            True,
        )

    def _build_ffmpeg_command(
        self,
        ffmpeg_path: str,
        streams: list[_StreamInput],
        use_stream_cookies: bool,
        output_file: Path,
    ) -> list[str]:
        """ffmpeg 녹화 명령을 만든다."""
        cmd = [ffmpeg_path, "-hide_banner", "-loglevel", "error"]

        # HLS URL에 Akamai 인증 토큰이 이미 포함됨 (hdntl=...~hmac=...)
        # extension_picky(기본 true)가 세그먼트 포맷 vs URL 확장자 일치를 강제함.
        # Chzzk CDN은 .m4v 확장자를 사용하지만 MOV 디먹서의 확장자 목록에 없어 거부됨.
        # → ffmpeg 7.1.1+ 에서 엄격해진 보안 패치: 해당 버전 이상에서만 비활성화.
        # → ffmpeg 6.x (apt 기본) 등 구버전에서는 옵션 자체가 없거나 불필요하므로 생략.
        use_extension_picky = ffmpeg_supports_extension_picky(ffmpeg_path)
        if use_extension_picky:
            logger.debug(f"[{self._channel_id}] extension_picky 비활성화 적용 (ffmpeg 7.1.1+)")

        # 입력별 옵션(-extension_picky, -headers, -cookies, -re)은 각 -i 바로 앞에 붙어야 적용된다.
        logged_headers = False
        logged_cookies = False
        for stream in streams:
            if use_extension_picky:
                cmd += ["-extension_picky", "0"]
            cmd += ["-rw_timeout", str(self._READ_TIMEOUT_US)]
            # yt-dlp가 추출한 HTTP 헤더를 ffmpeg에 전달 (TwitCasting/YouTube 등 헤더 필요 플랫폼)
            # Chzzk는 HLS URL에 Akamai 토큰이 내장되어 있어 헤더 불필요 → http_headers가 비어 있음
            if stream.http_headers:
                header_str = "".join(f"{k}: {v}\r\n" for k, v in stream.http_headers.items())
                cmd += ["-headers", header_str]
                if not logged_headers:
                    logger.debug(
                        f"[{self._channel_id}] ffmpeg HTTP 헤더 주입: {list(stream.http_headers.keys())}"
                    )
                    logged_headers = True
            # 로그인 쿠키로 추출한 스트림은 받을 때도 로그인이 필요할 수 있다.
            # yt-dlp가 스트림 주소에 맞춰 골라 준 쿠키만 넘긴다 (yt-dlp FFmpegFD와 같은 방식).
            if use_stream_cookies and stream.cookies:
                cookie_lines = self._ffmpeg_cookies(stream.cookies)
                if cookie_lines:
                    cmd += ["-cookies", cookie_lines]
                    if not logged_cookies:
                        logger.debug(f"[{self._channel_id}] ffmpeg 로그인 쿠키 주입")
                        logged_cookies = True
            if stream.protocol == "http_dash_segments":
                # 라이브 DASH 입력은 최신 세그먼트보다 앞질러 읽지 않도록 실시간 속도로 읽는다.
                cmd += ["-re"]
            cmd += ["-i", stream.url]

        cmd += ["-c", "copy"]

        # video/audio 분리 스트림이면 모든 입력의 해당 스트림을 명시적으로 매핑한다.
        if len(streams) > 1:
            for idx, stream in enumerate(streams):
                cmd += ["-map", f"{idx}:{stream.manifest_stream_number}"]

        # 내용을 확장자와 같은 형식으로 저장한다. 모르는 확장자는 가장 튼튼한 MPEG-TS로 쓴다.
        container = output_file.suffix.lstrip(".").lower()
        if container == "mp4" and self._has_aac_audio(streams):
            # MPEG-TS 조각의 AAC를 조각 MP4에 그대로 담으면 ffmpeg가 첫 패킷에서 멈춘다.
            cmd += ["-bsf:a", "aac_adtstoasc"]
        cmd += self._CONTAINER_ARGS.get(container, self._CONTAINER_ARGS["ts"])

        cmd += ["-y", str(output_file)]
        return cmd

    @staticmethod
    def _has_aac_audio(streams: list[_StreamInput]) -> bool:
        """음성이 AAC인지. 코덱을 알 수 없으면 yt-dlp와 같이 AAC로 본다."""
        codecs = [s.acodec for s in streams if s.acodec != "none"]
        return all(not c or c.split(".")[0] in ("aac", "mp4a") for c in codecs)

    @staticmethod
    def _loggable(cmd: list[str]) -> str:
        """로그에 남길 명령줄. 로그인 쿠키는 가린다."""
        return " ".join(
            "***" if i and cmd[i - 1] == "-cookies" else arg for i, arg in enumerate(cmd)
        )

    @staticmethod
    def _reserve_output(path: Path) -> Path:
        """다른 녹화와 겹치지 않는 경로를 골라 빈 파일로 선점한다.

        파일명은 분 단위라 같은 분에 다시 시작하거나, 같은 제목의 방송을 두 플랫폼에서
        동시에 녹화하면 이름이 같아진다. ffmpeg는 묻지 않고 덮어쓰므로 앞 녹화가 사라진다.
        """
        candidate = path
        number = 1
        while True:
            try:
                candidate.touch(exist_ok=False)
                return candidate
            except FileExistsError:
                number += 1
                candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")

    def _discard_empty_output(self) -> None:
        """아무것도 받지 못한 빈 파일을 지운다."""
        if not self._output_path:
            return
        path = Path(self._output_path)
        try:
            if path.stat().st_size == 0:
                path.unlink()
                self._output_path = None
        except OSError:
            pass

    async def _launch(self, cmd: list[str]) -> None:
        """ffmpeg를 띄우고 종료 감시와 통계 갱신을 시작한다."""
        try:
            self._process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,   # 종료 시 'q' 전송용
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                **SPAWN_OPTIONS,
            )
        except FileNotFoundError:
            raise FileNotFoundError(f"FFmpeg를 찾을 수 없습니다: {cmd[0]}")
        self._state = RecordingState.RECORDING
        self._start_time = datetime.now()
        self._background = [
            asyncio.create_task(self._watch_process()),
            asyncio.create_task(self._update_statistics_loop()),
        ]

    async def _extract_streams(
        self,
        page_url: str,
        quality: str,
        cookie_str: Optional[str],
        cookie_file: Optional[str] = None,
    ) -> list[_StreamInput]:
        """yt-dlp로 라이브 스트림 URL과 입력별 HTTP 헤더/쿠키를 추출한다.

        cookie_file을 주면 cookie_str 대신 그 파일을 쓴다. 빌려받은 사본이라 지우지 않는다.

        Returns:
            ffmpeg에 넘길 _StreamInput 목록. 합본이면 1개, video/audio 분리 포맷이면 2개.
        """
        import json as _json

        ytdlp_path = get_settings().resolve_ytdlp_path()
        fmt = self._QUALITY_MAP.get(quality, self._QUALITY_MAP["best"])

        cmd = [ytdlp_path, page_url, "--format", fmt, "-j", "--no-warnings"]
        if is_youtube_url(page_url):
            # yt-dlp는 기본적으로 deno만 활성화하므로 deno가 없고 node만 있는 환경에서도
            # YouTube JS 챌린지를 풀 수 있도록 node 런타임을 추가로 허용한다.
            cmd += ["--js-runtimes", "node"]

        cookie_file_path: Optional[str] = None
        if cookie_file:
            cmd += ["--cookies", cookie_file]
        elif cookie_str:
            cookie_file_path = self._write_cookie_file(cookie_str)
            cmd += ["--cookies", cookie_file_path]

        logger.debug(f"[{self._channel_id}] yt-dlp URL 추출 CMD: {' '.join(cmd)}")

        try:
            code, stdout, stderr = await run_captured(*cmd, timeout=self._EXTRACT_TIMEOUT)
        except asyncio.TimeoutError:
            raise RuntimeError(
                f"yt-dlp가 {self._EXTRACT_TIMEOUT:.0f}초 안에 방송 주소를 찾지 못했습니다."
            )
        finally:
            if cookie_file_path:
                try:
                    Path(cookie_file_path).unlink(missing_ok=True)
                except Exception:
                    pass

        if code != 0:
            raise RuntimeError(f"yt-dlp URL 추출 실패 (code={code}): {stderr.strip()[-300:]}")

        info = _json.loads(stdout)

        top_headers: dict[str, str] = info.get("http_headers") or {}
        top_cookies: Optional[str] = info.get("cookies")
        streams: list[_StreamInput] = []

        # video/audio 분리 포맷이면 requested_formats의 모든 스트림을 순서대로 전달해야 무음이 되지 않는다.
        requested_formats = info.get("requested_formats") or []
        for fmt_info in requested_formats:
            fmt_url = fmt_info.get("url")
            if not fmt_url:
                continue
            streams.append(
                _StreamInput(
                    url=fmt_url,
                    http_headers=fmt_info.get("http_headers") or top_headers,
                    cookies=fmt_info.get("cookies") or top_cookies,
                    manifest_stream_number=fmt_info.get("manifest_stream_number") or 0,
                    protocol=fmt_info.get("protocol"),
                    acodec=fmt_info.get("acodec"),
                )
            )

        if not streams:
            hls_url: Optional[str] = info.get("url")
            if hls_url:
                streams.append(
                    _StreamInput(
                        url=hls_url,
                        http_headers=top_headers,
                        cookies=top_cookies,
                        manifest_stream_number=info.get("manifest_stream_number") or 0,
                        protocol=info.get("protocol"),
                        acodec=info.get("acodec"),
                    )
                )

        if not streams:
            raise RuntimeError("yt-dlp URL 추출 실패: HLS URL을 찾을 수 없음")

        logger.debug(
            f"[{self._channel_id}] 스트림 URL {len(streams)}개 추출 완료: {streams[0].url[:100]}..."
        )
        return streams

    @staticmethod
    def _ffmpeg_cookies(cookies: str) -> str:
        """yt-dlp `cookies` 필드를 ffmpeg `-cookies` 형식(쿠키마다 한 줄)으로 바꾼다.

        yt-dlp는 `-j` 출력의 http_headers에서 Cookie를 빼고 도메인 정보가 붙은
        `cookies` 필드로 따로 준다. ffmpeg도 도메인을 보고 보내도록 그대로 옮긴다.
        """
        from http.cookies import CookieError, SimpleCookie

        jar = SimpleCookie()
        try:
            jar.load(cookies)
        except CookieError as e:
            # 쿠키를 못 옮겨도 녹화 시도 자체는 막지 않는다.
            logger.warning(f"스트림 쿠키 해석 실패, 쿠키 없이 녹화합니다: {e}")
            return ""
        return "".join(
            f"{m.key}={m.value}; path={m['path'] or '/'}; domain={m['domain']};\r\n"
            for m in jar.values()
        )

    async def stop_recording(self) -> None:
        """ffmpeg에 정상 종료를 요청하고 파일이 닫힐 때까지 기다린다."""
        proc = self._process
        if proc is None or self._state not in (RecordingState.RECORDING, RecordingState.STOPPING):
            logger.warning(f"[{self._channel_id}] 녹화 중이 아닙니다.")
            return

        if self._state == RecordingState.RECORDING:
            self._state = RecordingState.STOPPING
            logger.info(f"[{self._channel_id}] ffmpeg 녹화 종료 요청...")
            self._request_quit(proc)
        await self._finish_or_kill(proc)

    async def wait_finished(self) -> None:
        """녹화가 어떤 이유로든 끝날 때까지 기다린다."""
        await self._finished.wait()

    @staticmethod
    def _request_quit(proc: asyncio.subprocess.Process) -> None:
        """ffmpeg에 'q'를 보내 파일을 마무리하고 끝내게 한다."""
        stdin = proc.stdin
        try:
            if stdin is None or stdin.is_closing():
                proc.terminate()
                return
            stdin.write(b"q")
            stdin.close()
        except OSError:
            # 이미 끝난 프로세스다. 뒤처리는 _watch_process가 한다.
            pass

    async def _finish_or_kill(self, proc: asyncio.subprocess.Process) -> None:
        """종료를 기다리다가 제한 시간이 지나면 강제로 끝낸다."""
        try:
            await asyncio.wait_for(self._finished.wait(), timeout=self._STOP_TIMEOUT)
            return
        except asyncio.TimeoutError:
            logger.warning(f"[{self._channel_id}] ffmpeg 종료 타임아웃. 강제 종료합니다.")
        await kill_tree(proc)
        try:
            await asyncio.wait_for(self._finished.wait(), timeout=self._STOP_TIMEOUT)
        except asyncio.TimeoutError:
            # 운영체제가 종료를 알려주지 않아도 중지 요청이 영원히 매달리면 안 된다.
            self._finish(RecordingState.COMPLETED)

    async def _watch_process(self) -> None:
        """ffmpeg가 끝나기를 기다렸다가 결과를 정한다.

        스스로 끝난 경우와 중지를 요청한 경우가 모두 여기를 지난다.
        """
        proc = self._process
        if proc is None:
            return

        stderr_task = asyncio.create_task(drain(proc.stderr))
        return_code = await proc.wait()
        await asyncio.wait({stderr_task}, timeout=2.0)

        if self._state == RecordingState.STOPPING:
            final = RecordingState.COMPLETED
        elif return_code != 0 or self._stalled:
            err_text = stderr_task.result() if stderr_task.done() else ""
            logger.error(
                f"[{self._channel_id}] ffmpeg 비정상 종료 (code={return_code}): {err_text[-2000:]}"
            )
            self._failure = (
                "오랫동안 받은 데이터가 없습니다."
                if self._stalled
                else describe_output(err_text) or f"ffmpeg가 오류로 끝났습니다 (코드 {return_code})."
            )
            final = RecordingState.ERROR
        else:
            final = RecordingState.COMPLETED
        self._finish(final)

    def _finish(self, state: RecordingState) -> None:
        """끝난 상태를 확정하고 기다리던 쪽에 알린다."""
        if self._finished.is_set():
            return
        self._update_statistics()  # 마지막으로 쓴 부분까지 크기에 반영한다.
        self._meter.stop()
        self._end_time = datetime.now()
        self._state = state
        self._process = None
        self._discard_empty_output()
        self._finished.set()
        logger.info(
            f"[{self._channel_id}] 녹화 종료 ({state.value}). "
            f"경과 시간: {self.duration_seconds:.0f}초, 파일: {self._output_path}"
        )

    def _update_statistics(self) -> None:
        """저장 중인 파일의 크기를 통계에 반영한다."""
        if not self._output_path:
            return
        try:
            self._meter.update(Path(self._output_path).stat().st_size)
        except OSError as e:
            logger.debug(f"[{self._channel_id}] 파일 크기 확인 실패: {e}")

    async def _update_statistics_loop(self) -> None:
        """녹화 중 통계를 갱신하고, 오래 멈춘 녹화를 끝내 다시 시작되게 한다."""
        while self._state == RecordingState.RECORDING:
            self._update_statistics()
            if self._meter.idle_ticks >= self._STALL_TICKS:
                proc = self._process
                if proc is None:
                    return
                logger.error(
                    f"[{self._channel_id}] 오랫동안 받은 데이터가 없어 녹화를 끊고 다시 시작합니다."
                )
                self._stalled = True
                self._request_quit(proc)
                await self._finish_or_kill(proc)
                return
            await asyncio.sleep(self._STATS_INTERVAL)

    def get_status(self) -> dict:
        """현재 녹화 상태를 딕셔너리로 반환 (FFmpegPipeline과 동일 구조)."""
        start = self._start_time
        return {
            "channel_id": self._channel_id,
            "state": self._state.value,
            "is_recording": self._state == RecordingState.RECORDING,
            "output_path": self._output_path,
            "output_file": self._output_path,  # conductor의 legacy 접근자 호환
            "duration_seconds": round(float(self.duration_seconds), 1),
            "start_time": start.isoformat() if start is not None else None,
            "file_size_bytes": self.file_size_bytes,
            "download_speed": round(self.download_speed, 2),
            "bitrate": round(self.bitrate, 1),
        }

    @staticmethod
    def _write_cookie_file(cookie_str: str) -> str:
        """쿠키 문자열을 Netscape 형식 임시 파일로 저장하고 경로를 반환한다."""
        import os
        lines = ["# Netscape HTTP Cookie File"]
        for part in cookie_str.split(";"):
            part = part.strip()
            if "=" not in part:
                continue
            name, _, value = part.partition("=")
            lines.append(
                f".naver.com\tTRUE\t/\tFALSE\t0\t{name.strip()}\t{value.strip()}"
            )
        fd, path = tempfile.mkstemp(prefix="chzzk_cookie_", suffix=".txt")
        try:
            os.write(fd, "\n".join(lines).encode())
        finally:
            os.close(fd)
        return path

    def _clean_filename(self, name: str) -> str:
        """파일명에서 사용할 수 없는 특수문자를 제거한다."""
        from app.core.utils import clean_filename
        return clean_filename(name, max_length=150)
