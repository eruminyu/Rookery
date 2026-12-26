"""
Rookery: VOD Engine (yt-dlp 래퍼)
yt-dlp를 사용하여 치지직 VOD/클립을 다운로드한다.
취소, 일시정지, 재개 기능을 지원한다.
"""

from __future__ import annotations

import asyncio
import gc
import glob
import re
import threading
import traceback
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

import httpx

from app.core.config import get_settings
from app.core.errors import describe_error, describe_output
from app.core.http import USER_AGENT, get_http_client
from app.core.logger import logger
from app.core.process import SPAWN_OPTIONS, drain, kill_tree
from app.core.utils import clean_filename, reserve_path
from app.engine.auth import AuthManager
from app.engine.twitcasting import borrow_cookie_file, explain_unplayable, is_twitcasting_url
from app.engine.vod_worker import DownloadSlots, ProcessGroup, run_in_worker
from app.engine.youtube_cookies import explain_youtube_unplayable, is_youtube_url

# ── yt-dlp DASH MPD 파서 멍키패치 ──────────────────────────────
# 치지직 VOD(ABR_HLS 방식) 다운로드 시 Initialization의 sourceURL 및 SegmentURL의 media 속성이
# 누락되어 발생하는 KeyError를 방지하기 위해 동적으로 속성을 보완한다.
try:
    import yt_dlp.extractor.common as common
    original_parse_mpd_periods = common.InfoExtractor._parse_mpd_periods

    def patched_parse_mpd_periods(self, mpd_doc, *args, **kwargs):
        for elem in mpd_doc.iter():
            if elem.tag.endswith('}Initialization') or elem.tag == 'Initialization':
                if 'sourceURL' not in elem.attrib:
                    elem.attrib['sourceURL'] = ''
            elif elem.tag.endswith('}SegmentURL') or elem.tag == 'SegmentURL':
                if 'media' not in elem.attrib:
                    elem.attrib['media'] = ''
        return original_parse_mpd_periods(self, mpd_doc, *args, **kwargs)

    common.InfoExtractor._parse_mpd_periods = patched_parse_mpd_periods
    logger.info("✅ yt-dlp DASH MPD 파서 멍키패치 적용 완료")
except Exception as e:
    logger.error(f"❌ yt-dlp DASH MPD 파서 멍키패치 적용 실패: {e}")


# ── yt-dlp HLS 다운로더(HlsFD) #EXT-X-MAP 중복 선언 방어 패치 ──
# 인코딩 전 치지직 다시보기(liveRewindPlaybackJson 기반 fMP4 HLS)는 첫 세그먼트 앞에
# #EXT-X-MAP을 선언한 뒤, #EXT-X-DISCONTINUITY 직후 동일한 초기화 헤더를 가리키는
# #EXT-X-MAP을 한 번 더 내보낸다. yt-dlp 기본 HlsFD는 미디어 세그먼트 뒤에 #EXT-X-MAP이
# 나오면 무조건 "Initialization fragment found after media fragments" 오류로 중단하므로,
# 초기 #EXT-X-MAP이 이미 존재하는 스트림에서는 뒤따르는 중복 선언을 제거해 네이티브
# 다운로더(진행률·일시정지·취소 훅 유지)가 끊기지 않고 받도록 보정한다.
def _dedupe_hls_init_maps(manifest: str) -> str:
    """초기 #EXT-X-MAP이 이미 선언된 HLS 매니페스트에서 이후 중복 #EXT-X-MAP 줄을 제거한다."""
    seen_init_map = False
    seen_media_frag = False
    out_lines: list[str] = []
    for line in manifest.splitlines():
        stripped = line.strip()
        if stripped.startswith("#EXT-X-MAP"):
            if not seen_init_map and not seen_media_frag:
                seen_init_map = True
                out_lines.append(line)
            elif seen_init_map:
                # 이미 첫 세그먼트 전에 초기화 프래그먼트가 선언되었으므로 중복 태그를 건너뛴다.
                continue
            else:
                out_lines.append(line)
        else:
            if stripped and not stripped.startswith("#"):
                seen_media_frag = True
            out_lines.append(line)
    return "\n".join(out_lines)


def _has_late_only_hls_init_map(manifest: str) -> bool:
    """초기 #EXT-X-MAP 없이 미디어 세그먼트 뒤에만 #EXT-X-MAP이 등장하는지 판별한다."""
    seen_init_map = False
    seen_media_frag = False
    for line in manifest.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#EXT-X-MAP"):
            if not seen_media_frag:
                seen_init_map = True
            elif not seen_init_map:
                return True
        elif not stripped.startswith("#"):
            seen_media_frag = True
    return False


try:
    import yt_dlp.downloader.hls as _ytdlp_hls

    _original_hls_can_download = _ytdlp_hls.HlsFD.can_download
    _original_hls_real_download = _ytdlp_hls.HlsFD.real_download

    @classmethod  # type: ignore[misc]
    def _patched_hls_can_download(cls, manifest, info_dict, allow_unplayable_formats=False):
        if isinstance(manifest, str) and _has_late_only_hls_init_map(manifest):
            # 초기 헤더 없이 중간부터 초기화 세그먼트가 바뀌는 스트림은 FFmpegFD로 위임한다.
            return False
        cleaned = _dedupe_hls_init_maps(manifest) if isinstance(manifest, str) else manifest
        return _original_hls_can_download(cleaned, info_dict, allow_unplayable_formats)

    class _DedupedManifestUrlh:
        """HlsFD가 매니페스트를 읽을 때 중복 #EXT-X-MAP 줄을 정리하는 응답 래퍼."""

        def __init__(self, urlh: Any) -> None:
            self._urlh = urlh

        def __getattr__(self, name: str) -> Any:
            return getattr(self._urlh, name)

        def read(self, *args: Any, **kwargs: Any) -> Any:
            data = self._urlh.read(*args, **kwargs)
            if (
                isinstance(data, bytes)
                and data.lstrip().startswith(b"#EXTM3U")
                and b"#EXT-X-MAP" in data
            ):
                text = data.decode("utf-8", "ignore")
                if not _has_late_only_hls_init_map(text):
                    return _dedupe_hls_init_maps(text).encode("utf-8")
            return data

    def _patched_hls_real_download(self, filename, info_dict):
        if (
            isinstance(info_dict, dict)
            and isinstance(info_dict.get("hls_media_playlist_data"), str)
            and "#EXT-X-MAP" in info_dict["hls_media_playlist_data"]
            and not _has_late_only_hls_init_map(info_dict["hls_media_playlist_data"])
        ):
            info_dict = {
                **info_dict,
                "hls_media_playlist_data": _dedupe_hls_init_maps(
                    info_dict["hls_media_playlist_data"]
                ),
            }

        orig_urlopen = self.ydl.urlopen

        def _wrapped_urlopen(req):
            return _DedupedManifestUrlh(orig_urlopen(req))

        self.ydl.urlopen = _wrapped_urlopen
        try:
            return _original_hls_real_download(self, filename, info_dict)
        finally:
            self.ydl.urlopen = orig_urlopen

    _ytdlp_hls.HlsFD.can_download = _patched_hls_can_download
    _ytdlp_hls.HlsFD.real_download = _patched_hls_real_download
    logger.info("✅ yt-dlp HLS #EXT-X-MAP 중복 방어 패치 적용 완료")
except Exception as e:
    logger.error(f"❌ yt-dlp HLS #EXT-X-MAP 중복 방어 패치 적용 실패: {e}")

from app.services.notifications import NotificationKind
from app.store.repositories import VodRepository

if TYPE_CHECKING:
    from app.services.notifications import NotificationService


class DownloadCancelledError(Exception):
    """다운로드 취소 예외."""


class NonRetryableDownloadError(Exception):
    """다시 시도해도 결과가 같은 실패. 메시지는 그대로 사용자에게 보여준다.

    로그인 전용 영상처럼 권한 때문에 막힌 경우 재시도는 시간만 쓰고,
    yt-dlp의 엉뚱한 오류 문구만 세 번 남긴다.
    """


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")
_CHZZK_VIDEO_RE = re.compile(r"chzzk\.naver\.com/video/(\d+)")


def _strip_ansi(text: str) -> str:
    """yt-dlp 예외 메시지에 섞여 들어올 수 있는 ANSI 색상 이스케이프 코드를 제거한다."""
    return _ANSI_ESCAPE_RE.sub("", text).strip()


async def explain_chzzk_unplayable(
    url: str,
    error: str,
    headers: dict[str, str],
    has_cookies: bool,
) -> Optional[str]:
    """치지직 VOD가 성인 인증·삭제·비공개 등으로 영구 재생 불가일 때 한국어 사유를 반환한다.

    일시적 네트워크 오류는 재시도로 복구될 수 있으므로 None을 돌려준다.
    """
    clean_err = _strip_ansi(error)
    lower_err = clean_err.lower()

    if "adult video is only available" in lower_err or (
        "adult" in lower_err and "only available" in lower_err
    ):
        if has_cookies:
            return (
                "성인 인증(연령 제한)이 필요한 치지직 VOD입니다. "
                "등록된 쿠키가 만료되었거나 성인 인증이 안 된 계정일 수 있으니 "
                "[설정 → 인증]에서 치지직 쿠키(NID_AUT, NID_SES)를 갱신해 주세요."
            )
        return (
            "성인 인증(로그인)이 필요한 치지직 VOD입니다. "
            "[설정 → 인증]에서 치지직 쿠키(NID_AUT, NID_SES)를 등록해 주세요."
        )

    if "http error 404" in lower_err:
        return "삭제되었거나 존재하지 않는 치지직 VOD입니다."

    if "http error 403" in lower_err or "http error 401" in lower_err:
        return "비공개이거나 접근 권한(구독자 전용 등)이 필요한 치지직 VOD라 다운로드할 수 없습니다."

    match = _CHZZK_VIDEO_RE.search(url)
    if not match:
        return None

    # 타임아웃·연결 끊김 등 일시적 네트워크 실패는 재시도하도록 그대로 둔다.
    if any(k in lower_err for k in ("timed out", "timeout", "connection reset", "temporary failure")):
        return None

    video_no = match.group(1)
    api_url = f"https://api.chzzk.naver.com/service/v3/videos/{video_no}"
    try:
        resp = await get_http_client().get(api_url, headers=headers)
    except httpx.HTTPError:
        return None

    if resp.status_code == 404:
        return "삭제되었거나 존재하지 않는 치지직 VOD입니다."
    if resp.status_code in (401, 403):
        return "비공개이거나 접근 권한(구독자 전용 등)이 필요한 치지직 VOD라 다운로드할 수 없습니다."
    if resp.status_code != 200:
        return None

    try:
        data = resp.json()
    except Exception:
        return None

    content = data.get("content")
    if not content:
        return "삭제되었거나 존재하지 않는 치지직 VOD입니다."

    has_stream = bool(content.get("inKey") or content.get("liveRewindPlaybackJson"))
    if content.get("adult") and not has_stream:
        if has_cookies:
            return (
                "성인 인증(연령 제한)이 필요한 치지직 VOD입니다. "
                "등록된 쿠키가 만료되었거나 성인 인증이 안 된 계정일 수 있으니 "
                "[설정 → 인증]에서 치지직 쿠키(NID_AUT, NID_SES)를 갱신해 주세요."
            )
        return (
            "성인 인증(로그인)이 필요한 치지직 VOD입니다. "
            "[설정 → 인증]에서 치지직 쿠키(NID_AUT, NID_SES)를 등록해 주세요."
        )

    if content.get("blindType") and not has_stream:
        return "블라인드(비공개) 처리된 치지직 VOD라 다운로드할 수 없습니다."

    if content.get("vodStatus") == "NONE" and not has_stream:
        return "치지직 서버에서 아직 다시보기 스트림을 준비 중인 영상입니다. 잠시 후 다시 시도해 주세요."

    return None


class VodDownloadState(str, Enum):
    """VOD 다운로드 상태."""

    IDLE = "idle"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"


#: 더 진행되지 않는 상태. 다시 받거나 목록에서 정리할 수 있다.
_FINISHED_STATES = (
    VodDownloadState.COMPLETED,
    VodDownloadState.ERROR,
    VodDownloadState.CANCELLED,
)

_INTERRUPTED_MESSAGE = "앱이 종료되어 중단되었습니다. 다시 다운로드해 주세요."


@dataclass
class VodDownloadTask:
    """개별 다운로드 작업."""

    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    url: str = ""
    title: str = "Unknown"
    state: VodDownloadState = VodDownloadState.IDLE
    progress: float = 0.0
    quality: str = "best"
    output_dir: str = ""
    output_path: Optional[str] = None
    expected_part_file: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # 다운로드 통계
    download_speed: float = 0.0  # MB/s
    downloaded_bytes: int = 0  # 바이트
    total_bytes: int = 0  # 바이트
    eta_seconds: int = 0  # 예상 남은 시간 (초)

    # 재시도 관련
    retry_count: int = 0  # 현재까지 재시도 횟수
    max_retries: int = 3  # 최대 재시도 횟수

    # 제어 플래그 (각 작업별 독립)
    cancel_flag: bool = False
    # 앱이 종료되어 멈추는 경우. 사용자가 취소한 것과 달리 받던 파일을 남긴다.
    interrupted: bool = False
    # 자리를 얻어 실제로 받는 중인지. 줄을 서거나 재시도를 쉬는 동안은 False다.
    attempting: bool = False
    pause_event: threading.Event = field(default_factory=threading.Event)
    download_task: Optional[asyncio.Task] = None
    processes: ProcessGroup = field(default_factory=ProcessGroup)
    # 이번 작업이 직접 쓴 파일. 취소하면 지운다.
    partial_files: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.pause_event.set()  # 초기 상태: 일시정지 아님


class VodEngine:
    """yt-dlp 기반 VOD/클립 다운로드 엔진.

    치지직 다시보기 및 클립 URL을 파싱하여 고속 다운로드한다.
    인증 쿠키를 통해 성인 인증 영상에도 접근 가능하다.
    취소, 일시정지, 재개 기능을 제공한다.

    다중 다운로드를 지원하며, task_id로 각 작업을 관리한다.
    """

    def __init__(
        self,
        auth: Optional[AuthManager] = None,
        notifier: Optional[NotificationService] = None,
        repo: Optional[VodRepository] = None,
        on_file_ready: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        Args:
            on_file_ready: 다 받은 파일의 경로를 받는 함수. 예외를 던지면 안 된다.
        """
        self._auth = auth or AuthManager()
        self._tasks: dict[str, VodDownloadTask] = {}
        self._notifier = notifier
        self._on_file_ready = on_file_ready
        self._repo = repo or VodRepository()
        self._semaphore = DownloadSlots(lambda: max(1, get_settings().vod_max_concurrent))

        self._load_history()

    def _notify(
        self,
        kind: NotificationKind,
        title: str,
        description: str = "",
        color: str = "green",
        fields: Optional[dict[str, str]] = None,
    ) -> None:
        """알림을 큐에 넣는다. 논블로킹이며 다운로드 흐름을 막지 않는다."""
        if self._notifier is None:
            return
        self._notifier.notify(
            kind=kind,
            title=title,
            description=description,
            color=color,
            fields=fields,
        )

    @property
    def state(self) -> VodDownloadState:
        """하위 호환성을 위한 속성. 첫 번째 작업의 상태 반환."""
        if not self._tasks:
            return VodDownloadState.IDLE
        first_task = next(iter(self._tasks.values()))
        return first_task.state

    @property
    def progress(self) -> float:
        """하위 호환성을 위한 속성. 첫 번째 작업의 진행률 반환."""
        if not self._tasks:
            return 0.0
        first_task = next(iter(self._tasks.values()))
        return first_task.progress

    # 프론트엔드 화질 프리셋(best, 1080p, 720p, 480p)을 yt-dlp 포맷 셀렉터로 변환한다.
    # 사용자가 직접 format_id를 지정한 경우에는 그대로 통과시킨다.
    _QUALITY_MAP: dict[str, str] = {
        "best": "bestvideo*+bestaudio/best",
        "1080p": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "720p": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        "480p": "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
    }

    def _is_chzzk_url(self, url: str) -> bool:
        """치지직 URL(또는 클립 재생용 네이버 네온플레이어 URL)인지 확인."""
        return "chzzk.naver.com" in url or "apis.naver.com/neonplayer/" in url

    def _is_x_spaces_url(self, url: str) -> bool:
        """X Spaces 재생목록(CDN) URL인지 확인.

        x.com/i/spaces/... 같은 페이지 주소는 재생목록이 아니라 yt-dlp가 풀어야 한다.
        """
        return "pscp.tv" in url

    def _build_ytdlp_options(
        self,
        task: VodDownloadTask,
        progress_callback: Optional[Callable[[dict], None]] = None,
        cookie_file: Optional[str] = None,
        url: Optional[str] = None,
    ) -> dict[str, Any]:
        """yt-dlp 옵션 딕셔너리를 구성한다.

        cookie_file은 빌려받은 임시 사본이어야 한다. yt-dlp가 끝날 때 이 파일을 다시 쓴다.
        url은 실제로 받을 주소가 작업에 적힌 주소와 다를 때(클립) 넘긴다.
        """
        settings = get_settings()
        url = url or task.url
        ffmpeg_path = settings.resolve_ffmpeg_path()
        ffmpeg_dir = str(Path(ffmpeg_path).parent)

        # 제목이 같아도 다른 영상이면 기존 파일로 오인해 건너뛰지 않도록 구분한다.
        name = "[%(uploader,channel)s] %(title)s [%(extractor_key)s-%(id)s].%(ext)s"
        if url != task.url:
            # 클립의 재생 주소에는 긴 키가 붙어 있어 이 주소로 지은 이름은 200자를 넘는다.
            # Windows에서는 저장 폴더 경로가 45자만 돼도 파일을 만들지 못하므로, 짧은 이름으로
            # 받고 끝난 뒤에 제목으로 바꾼다.
            name = f"{task.task_id}.%(ext)s"

        opts: dict[str, Any] = {
            "format": self._QUALITY_MAP.get(task.quality, task.quality),
            "outtmpl": str(Path(task.output_dir) / name),
            "merge_output_format": settings.vod_format,
            "ffmpeg_location": ffmpeg_dir,
            # 재생목록에서 고른 영상 주소에는 목록 ID가 붙어 있다. 그 영상 하나만 받는다.
            "noplaylist": True,
            # 장시간 다시보기에서 개별 HLS/DASH 세그먼트가 일시 지연되어도 작업 전체가
            # 바로 깨지지 않도록 세그먼트 단위 재시도와 소켓 타임아웃을 지정한다.
            "retries": 5,
            "fragment_retries": 5,
            "socket_timeout": 30,
            # yt-dlp-ejs 서명/n-챌린지 풀이에 시스템의 Deno 또는 Node.js 런타임을 허용한다.
            "js_runtimes": {"deno": {}, "node": {}},
            "no_warnings": True,
            "quiet": True,
            "no_color": True,
        }

        # 치지직 URL인 경우에만 User-Agent 및 인증 쿠키 주입
        if self._is_chzzk_url(url):
            opts["http_headers"] = {"User-Agent": USER_AGENT}
            cookies = self._auth.get_cookies()
            if cookies and not cookie_file:
                # HTTP 헤더로 Cookie를 넘기면 yt-dlp가 보안 경고를 내고 다운로드 URL
                # 도메인으로만 쿠키 범위를 좁히므로, Netscape 쿠키 스트림으로 전달한다.
                opts["cookiefile"] = cookies.to_cookie_stream()

        if cookie_file:
            opts["cookiefile"] = cookie_file

        # X Spaces / Periscope CDN URL인 경우 오디오 전용 포맷 강제
        # pscp.tv는 오디오 전용 HLS — "best"로 요청하면 video+audio 조합 포맷을 찾다가
        # 빈 파일 반환. "bestaudio/best"로 오버라이드해야 정상 다운로드됨.
        if self._is_x_spaces_url(url):
            opts["format"] = "bestaudio/best"
            opts["merge_output_format"] = "m4a"
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
            logger.debug(f"[{task.task_id}] X Spaces URL 감지 → format=bestaudio/best, m4a 오디오 전용 출력")

        # 진행률 콜백
        if progress_callback:
            opts["progress_hooks"] = [progress_callback]

        # 속도 제한 (MB/s → bytes/s)
        if settings.vod_max_speed > 0:
            opts["ratelimit"] = settings.vod_max_speed * 1024 * 1024  # MB/s to bytes/s

        return opts

    def _make_progress_callback(self, task: VodDownloadTask) -> Callable[[dict], None]:
        """task별 진행률 콜백 생성."""
        def _on_progress(d: dict) -> None:
            """yt-dlp 진행률 콜백 핸들러.

            이 콜백 내에서 취소/일시정지를 제어한다.
            yt-dlp가 주기적으로 이 콜백을 호출하므로, 여기서 blocking하면 일시정지 효과가 나타남.
            """
            # 취소 체크 — 즉시 예외로 yt-dlp를 중단
            if task.cancel_flag:
                raise DownloadCancelledError("다운로드가 취소되었습니다.")

            # 일시정지 체크 — event가 set될 때까지 blocking
            task.pause_event.wait()

            # 다시 취소 체크 (일시정지 해제 후 취소된 경우)
            if task.cancel_flag:
                raise DownloadCancelledError("다운로드가 취소되었습니다.")

            if d.get("status") == "downloading":
                # 전에 받아 둔 파일을 다시 쓰는 경우에는 이 상태를 거치지 않는다. 그런 파일은
                # 여기 기록되지 않으므로 취소해도 지워지지 않는다.
                if filename := d.get("filename"):
                    task.partial_files.add(filename)

                total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
                downloaded = d.get("downloaded_bytes", 0)
                if total > 0:
                    task.progress = (downloaded / total) * 100

                # 다운로드 통계 업데이트
                task.downloaded_bytes = downloaded
                task.total_bytes = total

                # 속도 (bytes/s → MB/s)
                speed_bytes = d.get("speed", 0) or 0
                task.download_speed = speed_bytes / (1024 * 1024) if speed_bytes > 0 else 0.0

                # 예상 남은 시간 (초)
                task.eta_seconds = d.get("eta", 0) or 0

            elif d.get("status") == "finished":
                task.progress = 100.0

        return _on_progress

    async def get_video_info(self, url: str) -> dict:
        """VOD/클립의 메타데이터를 조회한다.

        Returns:
            title, duration, thumbnail, formats 등.
        """
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": False,
            "noplaylist": True,
            "js_runtimes": {"deno": {}, "node": {}},
        }

        # 치지직 URL인 경우에만 User-Agent 및 인증 쿠키 주입
        if self._is_chzzk_url(url):
            opts["http_headers"] = {"User-Agent": USER_AGENT}
            cookies = self._auth.get_cookies()
            if cookies:
                opts["cookiefile"] = cookies.to_cookie_stream()

        def _extract() -> dict[str, Any] | None:
            import yt_dlp
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(url, download=False)

        with borrow_cookie_file(url) as cookie_file:
            if cookie_file:
                opts["cookiefile"] = cookie_file
            info: dict[str, Any] | None = await run_in_worker(_extract)

        if not info:
            raise ValueError(f"영상 정보를 가져올 수 없습니다: {url}")

        formats = []
        for f in info.get("formats", []):
            formats.append({
                "format_id": f.get("format_id"),
                "ext": f.get("ext"),
                "resolution": f.get("resolution", "audio only"),
                "filesize": f.get("filesize"),
            })

        return {
            "title": info.get("title", "Unknown"),
            "duration": info.get("duration", 0),
            "thumbnail": info.get("thumbnail", ""),
            "uploader": info.get("uploader", ""),
            "formats": formats,
            "url": url,
        }

    async def download(
        self,
        url: str,
        output_dir: Optional[str] = None,
        quality: str = "best",
    ) -> str:
        """VOD/클립 다운로드를 시작한다.

        Args:
            url: 치지직 VOD/클립 URL 또는 유튜브 등 yt-dlp 지원 사이트 URL.
            output_dir: 저장 디렉토리.
            quality: 화질 ('best', 'worst', 또는 format_id).

        Returns:
            task_id (작업 추적용 UUID).
        """
        settings = get_settings()

        if output_dir is not None:
            # 명시적으로 경로가 주어진 경우 → 그대로 사용
            save_dir = output_dir
        elif not settings.split_download_dirs:
            # 분할 경로 비활성화 → 기본 download_dir 사용
            save_dir = settings.download_dir
        elif self._is_chzzk_url(url):
            # 분할 경로 활성화 + 치지직 URL → vod_chzzk_dir (미설정 시 download_dir 폴백)
            save_dir = settings.vod_chzzk_dir or settings.download_dir
        else:
            # 분할 경로 활성화 + 외부 URL → vod_external_dir (미설정 시 download_dir 폴백)
            save_dir = settings.vod_external_dir or settings.download_dir

        Path(save_dir).mkdir(parents=True, exist_ok=True)

        # 새 작업 생성
        task = VodDownloadTask(
            url=url,
            quality=quality,
            output_dir=save_dir,
            state=VodDownloadState.IDLE,
        )

        # 새 작업을 맨 앞에 추가 (최신 항목이 위로)
        new_tasks = {task.task_id: task}
        new_tasks.update(self._tasks)
        self._tasks = new_tasks
        self._save_history()

        # 백그라운드에서 다운로드 시작
        task.download_task = asyncio.create_task(self._run_download(task.task_id))

        logger.info(f"[{task.task_id}] VOD 다운로드 작업 추가: {url} (화질: {quality})")
        return task.task_id

    async def _run_download(self, task_id: str) -> None:
        """실제 다운로드 실행 (동시 실행 개수 제어).

        자리는 한 번의 시도 동안만 쥐고, 재시도는 자리를 반납한 뒤에 다시 줄을 선다.
        자리를 쥔 채 또 얻으려 하면, 동시 개수가 1일 때는 첫 재시도가 자기 자신을 기다리며
        멈추고, 여러 작업이 한꺼번에 실패하면 서로의 자리를 기다리며 교착된다.
        """
        task = self._tasks.get(task_id)
        if not task:
            logger.error(f"[{task_id}] 작업을 찾을 수 없습니다.")
            return

        while True:
            async with self._semaphore:  # 동시 다운로드 제한
                should_retry = await self._attempt_download(task)
            if not should_retry:
                return

            # 일시적 오류일 가능성이 있으므로 잠시 대기 후 재시도.
            # 자리는 이미 반납했으니 기다리는 동안 대기 중인 다른 다운로드가 쓸 수 있다.
            await asyncio.sleep(3 * task.retry_count)  # 백오프: 3초, 6초, 9초...

            # 진행률 초기화 후 재시도
            task.progress = 0.0
            task.download_speed = 0.0
            task.downloaded_bytes = 0

    async def _attempt_download(self, task: VodDownloadTask) -> bool:
        """자리를 쥔 상태에서 한 번 시도한다. 다시 시도해야 하면 True를 돌려준다."""
        if task.cancel_flag:
            # 줄을 서거나 재시도를 쉬는 사이에 멈췄다. 상태는 그때 정리했다.
            return False

        task_id = task.task_id
        task.attempting = True
        # 재시도를 쉬는 동안 일시정지했으면 그 상태를 지켜야 재개할 수 있다.
        task.state = (
            VodDownloadState.DOWNLOADING if task.pause_event.is_set() else VodDownloadState.PAUSED
        )
        task.started_at = datetime.now()
        logger.info(f"[{task_id}] 다운로드 시작: {task.url}")

        try:
            if self._is_chzzk_url(task.url) and "/clips/" in task.url:
                await self._download_clip(task_id, task)
            elif self._is_x_spaces_url(task.url):
                await self._download_x_spaces_replay(task_id, task)
            else:
                await self._download_external(task_id, task)
            return False

        except asyncio.CancelledError:
            # 앱이 종료되며 태스크가 취소됨 → 재시도하지 않음
            if not task.cancel_flag:
                task.interrupted = True
            self._mark_stopped(task)
            raise  # CancelledError는 반드시 재전파

        except Exception as e:
            # 멈추라는 요청으로 ffmpeg를 끝내면 다운로드 실패로 보고된다.
            if not task.cancel_flag and not isinstance(e, DownloadCancelledError):
                return self._handle_failure(task, e)

        finally:
            task.attempting = False

        # 예외가 사라진 뒤에 정리한다. 그 전에는 yt-dlp가 쓰던 파일이 아직 열려 있다.
        self._mark_stopped(task)
        return False

    def _handle_failure(self, task: VodDownloadTask, error: Exception) -> bool:
        """실패한 시도를 기록한다. 다시 시도할 만하면 True를 돌려준다."""
        reason = _strip_ansi(describe_error(error))

        if isinstance(error, NonRetryableDownloadError):
            logger.error(f"[{task.task_id}] 다운로드 불가: {reason}")
            self._fail(task, reason)
            return False

        task.retry_count += 1
        if task.retry_count < task.max_retries:
            logger.warning(
                f"[{task.task_id}] 다운로드 실패 (재시도 {task.retry_count}/{task.max_retries}): {reason}"
            )
            task.error_message = f"재시도 중... ({task.retry_count}/{task.max_retries}): {reason}"
            return True

        logger.error(f"[{task.task_id}] 최대 재시도 횟수 초과: {reason}")
        logger.error(f"[{task.task_id}] 상세 트레이스:\n{''.join(traceback.format_exception(error))}")
        self._fail(task, f"재시도 {task.max_retries}회 실패: {reason}")
        return False

    def _fail(self, task: VodDownloadTask, message: str) -> None:
        """작업을 실패로 끝내고 이력과 알림을 남긴다."""
        task.state = VodDownloadState.ERROR
        task.error_message = message
        self._save_history()
        self._notify(
            NotificationKind.VOD_FAILED,
            title="❌ VOD 다운로드 실패",
            description=f"제목: **{task.title if task.title != 'Unknown' else task.url}**",
            color="red",
            fields={"오류": message},
        )

    def _complete(self, task: VodDownloadTask, filepath: str, spaces: bool = False) -> None:
        """작업을 완료로 끝내고 이력과 알림을 남긴다."""
        task.state = VodDownloadState.COMPLETED
        task.completed_at = datetime.now()
        task.output_path = filepath
        task.progress = 100.0
        # 재시도 끝에 성공했으면 "재시도 중" 문구가 남아 있다.
        task.error_message = None
        logger.info(f"[{task.task_id}] 다운로드 완료: {filepath}")
        self._save_history()
        if self._on_file_ready is not None:
            self._on_file_ready(filepath)

        try:
            file_size = Path(filepath).stat().st_size / (1024 * 1024)
        except OSError:
            file_size = 0.0
        duration = (
            (task.completed_at - task.started_at).total_seconds() if task.started_at else 0
        )
        self._notify(
            NotificationKind.VOD_COMPLETED,
            title="📥 X Spaces 다운로드 완료" if spaces else "📥 VOD 다운로드 완료",
            description=(
                f"파일: **{Path(filepath).name}**" if spaces else f"제목: **{task.title}**"
            ),
            color="green",
            fields={
                **({} if spaces else {"화질": task.quality}),
                "파일 크기": f"{file_size:.1f} MB",
                "다운로드 시간": (
                    f"{duration // 60:.0f}분 {duration % 60:.0f}초" if duration > 0 else "N/A"
                ),
                "저장 경로": filepath,
            },
        )

    def active_files(self) -> list[str]:
        """지금 받고 있는 파일들. 영상과 음성을 따로 받는 동안의 임시 파일도 같은 이름으로 시작한다."""
        return [
            task.expected_part_file.removesuffix(".part")
            for task in self._tasks.values()
            if task.expected_part_file and task.state not in _FINISHED_STATES
        ]

    def _request_stop(self, task: VodDownloadTask) -> None:
        """작업에 멈추라고 알린다. 받는 중이면 실제로 멈췄을 때 상태가 정해진다."""
        task.cancel_flag = True
        # 일시정지한 작업은 스레드가 잠들어 있어 깨워야 요청을 알아차린다.
        task.pause_event.set()
        # ffmpeg가 도는 동안에는 진행률 콜백이 불리지 않아 직접 끝내야 한다.
        task.processes.kill_all()

        if task.attempting:
            task.state = VodDownloadState.CANCELLING
        else:
            self._mark_stopped(task)

    def _mark_stopped(self, task: VodDownloadTask) -> None:
        """멈춘 작업의 상태를 정리한다."""
        task.download_speed = 0.0
        if task.interrupted:
            task.state = VodDownloadState.ERROR
            task.error_message = _INTERRUPTED_MESSAGE
            logger.info(f"[{task.task_id}] 앱 종료로 다운로드 중단됨: {task.url}")
        else:
            task.state = VodDownloadState.CANCELLED
            task.progress = 0.0
            task.error_message = None
            self._cleanup_part_files(task)
            logger.info(f"[{task.task_id}] 다운로드 취소됨: {task.url}")
        self._save_history()

    async def shutdown(self, timeout: float = 5.0) -> None:
        """앱을 끝낼 때 진행 중인 다운로드를 모두 멈춘다.

        받던 파일은 남겨 두어 다시 받을 때 이어지게 하고, 목록에는 중단된 것으로 남긴다.
        """
        active = [t for t in self._tasks.values() if t.state not in _FINISHED_STATES]
        for task in active:
            # 이미 취소 중인 작업은 사용자가 고른 대로 끝낸다.
            if task.state != VodDownloadState.CANCELLING:
                task.interrupted = True
                self._request_stop(task)

        running = {t.download_task for t in active if t.download_task and not t.download_task.done()}
        attempts = {t.download_task for t in active if t.attempting and t.download_task in running}
        if attempts:
            await asyncio.wait(attempts, timeout=timeout)

        leftover = {t for t in running if not t.done()}
        for download in leftover:
            download.cancel()
        if leftover:
            await asyncio.wait(leftover, timeout=1.0)

    def _cleanup_part_files(self, task: VodDownloadTask) -> None:
        """취소한 작업이 받던 파일을 지운다. keep_download_parts 설정이 켜져 있으면 남긴다."""
        if get_settings().keep_download_parts:
            return

        targets = {Path(name) for name in task.partial_files}
        bases = set(targets)
        if task.expected_part_file:
            # 완성된 이름의 파일은 전에 받아 둔 것일 수 있어 건드리지 않는다.
            final = Path(task.expected_part_file.removesuffix(".part"))
            bases.add(final)
            targets.add(final.with_name(f"{final.stem}.temp{final.suffix}"))
        for base in bases:
            targets.update(base.with_name(base.name + suffix) for suffix in (".part", ".ytdl"))
            targets.update(base.parent.glob(f"{glob.escape(base.name)}.part-Frag*"))
        if not targets:
            return

        # yt-dlp는 중단될 때 파일을 닫지 않고 객체가 사라질 때 닫히게 둔다. Windows는 열린
        # 파일을 지우지 못한다.
        gc.collect()
        for path in targets:
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                logger.warning(f"[{task.task_id}] 받던 파일을 지우지 못했습니다: {e}")
        task.partial_files.clear()

    async def _download_clip(self, task_id: str, task: VodDownloadTask) -> None:
        """치지직 클립 전용 다운로드.

        yt-dlp chzzk:video 익스트랙터는 숫자 ID만 지원하므로, 클립 play-info API에서
        직접 재생 URL을 추출해 yt-dlp에 전달한다.

        시도 순서:
        1. ABR_HLS: videoId(해시) + inKey → MPD URL → yt-dlp
        2. HLS: liveRewindPlaybackJson → HLS path → yt-dlp
        """
        import json as _json

        match = re.search(r"/clips/([^/?#]+)", task.url)
        if not match:
            raise RuntimeError(f"클립 URL 파싱 실패: {task.url}")

        clip_id = match.group(1)
        api_url = f"https://api.chzzk.naver.com/service/v1/play-info/clip/{clip_id}"
        headers = self._auth.get_http_headers()

        async with httpx.AsyncClient() as client:
            resp = await client.get(api_url, headers=headers, timeout=10.0)
            if resp.status_code == 404:
                raise NonRetryableDownloadError("삭제되었거나 존재하지 않는 치지직 클립입니다.")
            if resp.status_code in (401, 403):
                raise NonRetryableDownloadError(
                    "성인 인증 또는 접근 권한이 필요한 치지직 클립입니다. [설정 → 인증]에서 치지직 쿠키를 확인해 주세요."
                )
            resp.raise_for_status()
            data = resp.json()

        content = data.get("content") or {}
        if content.get("adult") and not (
            content.get("inKey") or content.get("liveRewindPlaybackJson") or content.get("playbackJson")
        ):
            raise NonRetryableDownloadError(
                "성인 인증(로그인)이 필요한 치지직 클립입니다. [설정 → 인증]에서 치지직 쿠키(NID_AUT, NID_SES)를 등록해 주세요."
            )

        # 클립 제목 · 채널명 추출
        clip_title = content.get("contentTitle") or "Unknown Clip"
        owner = content.get("ownerChannel") or {}
        channel_name = owner.get("channelName") or "Unknown"

        # 파일명에 쓸 수 없는 문자 제거
        def _sanitize(s: str) -> str:
            return re.sub(r'[\\/:*?"<>|]', "_", s).strip()

        safe_title = _sanitize(clip_title)
        safe_channel = _sanitize(channel_name)
        task.title = f"[{safe_channel}] {safe_title}"
        logger.info(f"[{task_id}] 클립 메타: channel={channel_name!r}, title={clip_title!r}")

        # 재생 URL은 곧 만료된다. 작업에 적힌 주소는 그대로 두어야 이력과 재시도가 클립 주소를 쓴다.
        # 방법 1: ABR_HLS (videoId 해시 + inKey → MPD URL)
        video_id = content.get("videoId")
        in_key = content.get("inKey")
        if video_id and in_key:
            playback_url = (
                f"https://apis.naver.com/neonplayer/vodplay/v1/playback/{video_id}"
                f"?key={in_key}&env=real&lc=en_US&cpl=en_US"
            )
            logger.info(f"[{task_id}] 클립 ABR_HLS 재생 URL 사용: {playback_url.split('?')[0]}")
            await self._download_external(task_id, task, url=playback_url, title=task.title)
            return

        # 방법 2: HLS (liveRewindPlaybackJson 또는 playbackJson)
        for json_key in ("liveRewindPlaybackJson", "playbackJson"):
            raw = content.get(json_key)
            if not raw:
                continue
            try:
                playback = _json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                continue
            for media in (playback.get("media") or []):
                hls_path = media.get("path") or ""
                if hls_path.startswith("http"):
                    logger.info(f"[{task_id}] 클립 HLS URL 사용 ({json_key}): {hls_path.split('?')[0]}")
                    await self._download_external(task_id, task, url=hls_path, title=task.title)
                    return

        raise RuntimeError(
            f"클립 재생 URL을 추출할 수 없습니다. "
            f"content 키: {list(content.keys())}"
        )

    def _rename_output(self, task_id: str, filepath: str, title: str) -> str:
        """받는 동안 쓴 임시 이름을 title로 바꾸고 새 경로를 돌려준다."""
        src = Path(filepath)
        if not src.exists():
            return filepath
        dst: Optional[Path] = None
        try:
            dst = reserve_path(src.with_name(f"{clean_filename(title)}{src.suffix}"))
            src.replace(dst)
        except OSError as e:
            if dst is not None:
                dst.unlink(missing_ok=True)
            logger.warning(f"[{task_id}] 클립 파일명 변경 실패: {e}")
            return filepath
        logger.info(f"[{task_id}] 클립 파일명 변경: {src.name} → {dst.name}")
        return str(dst)

    async def _download_x_spaces_replay(self, task_id: str, task: VodDownloadTask) -> None:
        """pscp.tv master_playlist.m3u8을 ffmpeg로 직접 다운로드한다.

        yt-dlp 대신 Colab 방식(playlist 파싱 → chunk URL 절대경로 재작성 → ffmpeg)을 사용.
        pscp.tv CDN의 상대경로 chunk URL 구조 때문에 yt-dlp generic HLS extractor가 실패하는 문제 해결.
        """
        from urllib.parse import urlparse

        settings = get_settings()
        ffmpeg_path = settings.resolve_ffmpeg_path()
        master_url = task.url

        # 1. master_playlist.m3u8 파싱 → sub-playlist URL 추출
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(master_url)
            resp.raise_for_status()
            master_text = resp.text

        parsed = urlparse(master_url)
        playlist_path = None
        for line in master_text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith('#'):
                playlist_path = stripped
                break

        if not playlist_path:
            raise RuntimeError("master_playlist.m3u8에서 sub-playlist URL을 찾을 수 없습니다.")

        if playlist_path.startswith('http'):
            playlist_url = playlist_path
        elif playlist_path.startswith('/'):
            playlist_url = f"{parsed.scheme}://{parsed.netloc}{playlist_path}"
        else:
            playlist_url = master_url.rsplit('/', 1)[0] + '/' + playlist_path

        # 2. sub-playlist 가져오기 → chunk URL 절대경로로 재작성
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(playlist_url)
            resp.raise_for_status()
            playlist_text = resp.text

        base_url = re.sub(r"master_playlist\.m3u8.*", "", master_url)

        def _abs(line: str) -> str:
            s = line.strip()
            if not s or s.startswith('#'):
                return line
            if s.startswith('http'):
                return line
            if s.startswith('/'):
                return f"{parsed.scheme}://{parsed.netloc}{s}"
            return base_url + s

        playlist_abs = '\n'.join(_abs(l) for l in playlist_text.splitlines())

        self._raise_if_stopped(task)

        # 3. 출력 파일명. 재시도하면 같은 파일에 처음부터 다시 받는다.
        if not task.output_path:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            task.title = f"[X Spaces] {timestamp}"
            task.output_path = str(
                reserve_path(Path(task.output_dir) / f"[XSpaces] {timestamp}.m4a")
            )
        output_path = Path(task.output_path)
        logger.info(f"[{task_id}] X Spaces ffmpeg 다운로드 시작: {output_path.name}")

        # 4. 고친 목록을 임시 .m3u8 파일로 저장해 ffmpeg로 받는다.
        tmp_m3u8 = Path(task.output_dir) / f"_tmp_{task_id}.m3u8"
        try:
            tmp_m3u8.write_text(playlist_abs, encoding='utf-8')
            proc = await asyncio.create_subprocess_exec(
                ffmpeg_path, "-nostdin", "-y",
                "-protocol_whitelist", "file,https,tls,tcp,crypto",
                # 응답이 멈춘 조각 하나를 영원히 기다리지 않고 다음 조각으로 넘어간다.
                "-rw_timeout", "30000000",
                "-i", str(tmp_m3u8),
                "-c", "copy",
                "-vn",
                str(output_path),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                **SPAWN_OPTIONS,
            )
            task.processes.add(proc)
            try:
                stderr = await drain(proc.stderr)
                await proc.wait()
            except asyncio.CancelledError:
                await kill_tree(proc)
                raise

            if proc.returncode != 0:
                self._raise_if_stopped(task)
                reason = describe_output(stderr) or "오류 출력이 없습니다."
                raise RuntimeError(f"ffmpeg 오류 (code={proc.returncode}): {reason}")

            if not output_path.exists() or output_path.stat().st_size == 0:
                raise RuntimeError("다운로드 완료 후 파일이 없거나 비어 있습니다.")

            self._complete(task, str(output_path), spaces=True)
        except (DownloadCancelledError, asyncio.CancelledError):
            # 도중에 끝낸 m4a는 재생되지 않고 이어받을 수도 없다.
            output_path.unlink(missing_ok=True)
            task.output_path = None
            raise
        finally:
            tmp_m3u8.unlink(missing_ok=True)
            # 아무것도 받지 못했으면 이름을 맡아 두려고 만든 빈 파일만 남는다.
            with suppress(OSError):
                if output_path.stat().st_size == 0:
                    output_path.unlink()

    @staticmethod
    def _raise_if_stopped(task: VodDownloadTask) -> None:
        if task.cancel_flag:
            raise DownloadCancelledError("다운로드가 취소되었습니다.")

    async def _download_external(
        self,
        task_id: str,
        task: VodDownloadTask,
        url: Optional[str] = None,
        title: Optional[str] = None,
    ) -> None:
        """yt-dlp를 사용한 외부 URL(유튜브 등) 다운로드.

        클립처럼 실제로 받을 주소와 제목을 따로 알아낸 경우 url과 title로 넘긴다.
        """
        source = url or task.url
        # 메타데이터 추출부터 실제 다운로드까지 같은 쿠키 사본을 쓰고, 끝나면 지운다.
        with borrow_cookie_file(source) as cookie_file:
            filepath = await self._download_with_ytdlp(task_id, task, cookie_file, source, title)
        if title:
            filepath = self._rename_output(task_id, filepath, title)
        self._complete(task, filepath)

    async def _download_with_ytdlp(
        self,
        task_id: str,
        task: VodDownloadTask,
        cookie_file: Optional[str],
        url: str,
        title: Optional[str],
    ) -> str:
        """url을 받아 저장한 파일의 경로를 돌려준다."""
        import yt_dlp

        # 1. 메타데이터 추출
        opts_info = self._build_ytdlp_options(
            task, progress_callback=None, cookie_file=cookie_file, url=url
        )

        def _extract_info() -> dict[str, Any] | None:
            with yt_dlp.YoutubeDL(opts_info) as ydl:
                return ydl.extract_info(url, download=False)

        try:
            info: dict[str, Any] | None = await run_in_worker(_extract_info, task.processes)
        except Exception as e:
            self._raise_if_stopped(task)
            if is_twitcasting_url(url):
                reason = await explain_unplayable(
                    url, str(e), has_cookies=cookie_file is not None
                )
                if reason:
                    raise NonRetryableDownloadError(reason) from e
            elif self._is_chzzk_url(url):
                reason = await explain_chzzk_unplayable(
                    url,
                    str(e),
                    headers=self._auth.get_http_headers(),
                    has_cookies=self._auth.is_authenticated,
                )
                if reason:
                    raise NonRetryableDownloadError(reason) from e
            elif is_youtube_url(url):
                reason = explain_youtube_unplayable(
                    str(e), has_cookies=cookie_file is not None
                )
                if reason:
                    raise NonRetryableDownloadError(reason) from e
            raise

        # 조회하는 동안에는 진행률 콜백이 없어 취소 요청을 여기서 처음 확인한다.
        self._raise_if_stopped(task)
        if not info:
            raise RuntimeError("영상 정보를 가져올 수 없습니다.")

        if title is None:
            uploader = info.get("uploader") or info.get("channel") or "Unknown Channel"
            task.title = f"[{uploader}] {info.get('title', 'Unknown')}"
        logger.info(f"[{task_id}] 외부 VOD 메타데이터: {task.title}")
        self._save_history()

        # 예상 파일명 저장
        with yt_dlp.YoutubeDL(opts_info) as ydl:
            expected_file = ydl.prepare_filename(info)
            task.expected_part_file = expected_file + ".part"

        # 2. 실제 다운로드
        opts = self._build_ytdlp_options(
            task,
            progress_callback=self._make_progress_callback(task),
            cookie_file=cookie_file,
            url=url,
        )

        def _download() -> str:
            with yt_dlp.YoutubeDL(opts) as ydl:
                result = ydl.extract_info(url, download=True) or {}
            # 라이브 제목에는 시각이 붙어 조회할 때와 이름이 달라질 수 있다. 실제로 저장한
            # 경로를 쓰고, 재생목록처럼 알 수 없을 때만 예상 이름을 쓴다.
            saved = result.get("requested_downloads") or [{}]
            return saved[-1].get("filepath") or expected_file

        return await run_in_worker(_download, task.processes)

    def cancel_download(self, task_id: str) -> dict[str, Any]:
        """특정 다운로드를 취소한다."""
        task = self._tasks.get(task_id)
        if not task:
            return {"error": "작업을 찾을 수 없습니다.", "task_id": task_id}

        if task.state in _FINISHED_STATES or task.state == VodDownloadState.CANCELLING:
            return {
                "error": "취소할 다운로드가 없습니다.",
                "state": task.state.value,
                "task_id": task_id,
            }

        logger.info(f"[{task_id}] 다운로드 취소 요청...")
        self._request_stop(task)
        return {
            "message": "다운로드 취소 요청됨.",
            "state": task.state.value,
            "task_id": task_id,
        }

    def pause_download(self, task_id: str) -> dict[str, Any]:
        """특정 다운로드를 일시정지한다."""
        task = self._tasks.get(task_id)
        if not task:
            return {"error": "작업을 찾을 수 없습니다.", "task_id": task_id}

        if task.state != VodDownloadState.DOWNLOADING:
            return {
                "error": "일시정지할 다운로드가 없습니다.",
                "state": task.state.value,
                "task_id": task_id,
            }

        logger.info(f"[{task_id}] 다운로드 일시정지 요청...")
        task.pause_event.clear()  # progress callback에서 blocking
        task.state = VodDownloadState.PAUSED
        return {
            "message": "다운로드가 일시정지되었습니다.",
            "state": task.state.value,
            "task_id": task_id,
        }

    def resume_download(self, task_id: str) -> dict[str, Any]:
        """일시정지된 다운로드를 재개한다."""
        task = self._tasks.get(task_id)
        if not task:
            return {"error": "작업을 찾을 수 없습니다.", "task_id": task_id}

        if task.state != VodDownloadState.PAUSED:
            return {
                "error": "재개할 다운로드가 없습니다.",
                "state": task.state.value,
                "task_id": task_id,
            }

        logger.info(f"[{task_id}] 다운로드 재개 요청...")
        task.pause_event.set()  # progress callback 해제
        task.state = VodDownloadState.DOWNLOADING
        return {
            "message": "다운로드가 재개되었습니다.",
            "state": task.state.value,
            "task_id": task_id,
        }


    async def retry_download(self, task_id: str) -> str:
        """완료·실패·취소된 작업을 재다운로드한다."""
        old_task = self._tasks.get(task_id)
        if not old_task:
            raise ValueError("작업을 찾을 수 없습니다.")

        if old_task.state not in _FINISHED_STATES:
            raise ValueError(
                f"재다운로드는 끝나거나 취소된 작업만 가능합니다. 현재 상태: {old_task.state.value}"
            )

        logger.info(f"[{task_id}] 재다운로드 요청 - URL: {old_task.url}, 화질: {old_task.quality}")

        # 기존 작업 정보를 기반으로 새 다운로드 시작
        new_task_id = await self.download(
            url=old_task.url,
            output_dir=old_task.output_dir,
            quality=old_task.quality,
        )

        logger.info(f"[{task_id}] → 새 작업 생성: {new_task_id}")
        return new_task_id

    def get_task_status(self, task_id: str) -> dict[str, Any]:
        """특정 작업의 상태를 반환한다."""
        task = self._tasks.get(task_id)
        if not task:
            return {"error": "작업을 찾을 수 없습니다.", "task_id": task_id}

        return {
            "task_id": task.task_id,
            "url": task.url,
            "title": task.title,
            "state": task.state.value,
            "progress": round(task.progress, 1),
            "quality": task.quality,
            "output_path": task.output_path,
            "error_message": task.error_message,
            "created_at": task.created_at.isoformat(),
            "started_at": task.started_at.isoformat() if task.started_at else None,
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            # 다운로드 통계
            "download_speed": round(task.download_speed, 2),  # MB/s
            "downloaded_bytes": task.downloaded_bytes,
            "total_bytes": task.total_bytes,
            "eta_seconds": task.eta_seconds,
        }

    def list_all_tasks(self) -> list[dict[str, Any]]:
        """모든 작업 목록을 반환한다."""
        return [self.get_task_status(tid) for tid in self._tasks.keys()]

    def reorder_tasks(self, task_ids: list[str]) -> dict[str, Any]:
        """작업 순서를 재정렬한다.

        Args:
            task_ids: 새로운 순서대로 정렬된 task_id 리스트

        Returns:
            성공 메시지 또는 에러
        """
        # 모든 task_id가 유효한지 확인
        for tid in task_ids:
            if tid not in self._tasks:
                return {"error": f"존재하지 않는 작업 ID: {tid}"}

        # 제공된 task_ids와 현재 tasks의 개수가 일치하는지 확인
        if len(task_ids) != len(self._tasks):
            return {
                "error": f"작업 개수 불일치: 제공={len(task_ids)}, 현재={len(self._tasks)}"
            }

        # 새로운 순서로 재정렬
        new_tasks: dict[str, VodDownloadTask] = {}
        for tid in task_ids:
            new_tasks[tid] = self._tasks[tid]

        self._tasks = new_tasks
        logger.info(f"작업 순서 재정렬 완료: {len(task_ids)}개")

        return {"message": "작업 순서가 변경되었습니다.", "count": len(task_ids)}

    def clear_completed_tasks(self) -> dict[str, Any]:
        """완료·실패·취소된 작업들을 일괄 삭제한다.

        Returns:
            삭제된 작업 개수 및 메시지
        """
        before_count = len(self._tasks)

        # 아직 진행 중인 작업만 남김
        active_tasks = {
            tid: task
            for tid, task in self._tasks.items()
            if task.state not in _FINISHED_STATES
        }

        deleted_count = before_count - len(active_tasks)
        self._tasks = active_tasks
        self._save_history()

        logger.info(f"완료된 작업 정리: {deleted_count}개 삭제됨")

        return {
            "message": f"{deleted_count}개의 완료된 작업이 삭제되었습니다.",
            "deleted_count": deleted_count,
            "remaining_count": len(active_tasks),
        }

    def open_file_location(self, task_id: str) -> dict[str, Any]:
        """작업의 출력 파일 위치를 탐색기로 엽니다.

        Args:
            task_id: 작업 ID

        Returns:
            성공/실패 메시지
        """
        task = self._tasks.get(task_id)
        if not task:
            return {"error": "작업을 찾을 수 없습니다."}

        if not task.output_path:
            return {"error": "출력 파일 경로가 없습니다."}

        output_file = Path(task.output_path)
        if not output_file.exists():
            return {"error": "파일이 존재하지 않습니다."}

        # OS별로 파일 탐색기 열기
        import platform
        import subprocess

        try:
            system = platform.system()
            if system == "Windows":
                # Windows: explorer /select,"파일경로"
                subprocess.run(["explorer", "/select,", str(output_file)], check=False)
            elif system == "Darwin":  # macOS
                # macOS: open -R "파일경로"
                subprocess.run(["open", "-R", str(output_file)], check=False)
            else:  # Linux
                # Linux: xdg-open "폴더경로"
                subprocess.run(["xdg-open", str(output_file.parent)], check=False)

            logger.info(f"[{task_id}] 파일 위치 열기: {output_file}")
            return {"message": "파일 위치를 열었습니다.", "path": str(output_file)}

        except Exception as e:
            logger.error(f"[{task_id}] 파일 위치 열기 실패: {e}")
            return {"error": f"파일 위치를 열 수 없습니다: {str(e)}"}

    def get_status(self) -> dict[str, Any]:
        """하위 호환성을 위한 메서드. 첫 번째 작업의 상태 반환."""
        if not self._tasks:
            return {
                "state": VodDownloadState.IDLE.value,
                "progress": 0.0,
                "title": None,
            }

        first_task = next(iter(self._tasks.values()))
        return {
            "state": first_task.state.value,
            "progress": round(first_task.progress, 1),
            "title": first_task.title,
        }

    @staticmethod
    def _parse_dt(value: Optional[str]) -> Optional[datetime]:
        """ISO 문자열을 datetime으로 되돌린다. 깨져 있으면 None."""
        if not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return None

    def _load_history(self) -> None:
        """저장소에서 작업을 복원한다. 받던 중이던 작업은 중단된 것으로 되살린다."""
        try:
            records = self._repo.list_all()
        except Exception as e:
            logger.warning(f"VOD 이력 로드 실패: {e}")
            return

        restored = 0
        for record in records:
            state = record.get("state")
            message = record.get("error_message")
            if state not in ("completed", "error"):
                # 끝나지 않은 채 저장돼 있으면 정전이나 강제 종료로 앱이 먼저 끝난 것이다.
                state, message = "error", _INTERRUPTED_MESSAGE
            try:
                task = VodDownloadTask(
                    task_id=record["task_id"],
                    url=record["url"],
                    title=record.get("title"),
                    state=VodDownloadState(state),
                    progress=record.get("progress") or 0.0,
                    quality=record.get("quality") or "best",
                    output_dir=record.get("output_dir") or "",
                    output_path=record.get("output_path"),
                    error_message=message,
                    created_at=self._parse_dt(record.get("created_at")) or datetime.now(),
                    started_at=self._parse_dt(record.get("started_at")),
                    completed_at=self._parse_dt(record.get("completed_at")),
                )
            except Exception as e:
                # 한 건이 깨져도 나머지 이력은 살린다.
                logger.warning(f"VOD 이력 항목 복원 실패 ({record.get('task_id')}): {e}")
                continue
            self._tasks[task.task_id] = task
            restored += 1

        if restored:
            logger.info(f"VOD 다운로드 이력 로드 완료: {restored}개")

    def _save_history(self) -> None:
        """작업 목록을 저장소에 반영한다. 취소한 작업은 다음 실행까지 남기지 않는다."""
        try:
            records = {
                task.task_id: {
                    "url": task.url,
                    "title": task.title,
                    "state": task.state.value,
                    "progress": task.progress,
                    "quality": task.quality,
                    "output_dir": task.output_dir,
                    "output_path": task.output_path,
                    "error_message": task.error_message,
                    "created_at": task.created_at.isoformat(),
                    "started_at": task.started_at.isoformat() if task.started_at else None,
                    "completed_at": task.completed_at.isoformat() if task.completed_at else None,
                }
                for task in self._tasks.values()
                if task.state not in (VodDownloadState.CANCELLING, VodDownloadState.CANCELLED)
            }
            # 취소/삭제된 작업까지 반영해야 하므로 전체 교체한다.
            # 완료 작업은 보통 수십 건 수준이라 비용이 문제되지 않는다.
            self._repo.replace_all(records)
            logger.debug(f"VOD 다운로드 이력 저장 완료: {len(records)}개")
        except Exception as e:
            logger.warning(f"VOD 이력 저장 실패: {e}")
