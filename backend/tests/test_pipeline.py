"""
test_pipeline.py
RecordingState 전이, get_status() 반환 형식, _clean_filename() 특수문자 처리 테스트
"""

import pytest
from app.engine.pipeline import FFmpegPipeline, RecordingState


class TestRecordingState:
    """RecordingState Enum 테스트"""

    def test_all_states_exist(self):
        """모든 상태가 정의되어 있는지 확인"""
        assert RecordingState.IDLE == "idle"
        assert RecordingState.RECORDING == "recording"
        assert RecordingState.STOPPING == "stopping"
        assert RecordingState.ERROR == "error"
        assert RecordingState.COMPLETED == "completed"


class TestFFmpegPipeline:
    """FFmpegPipeline 클래스 테스트"""

    def test_initial_state(self):
        """초기 상태 확인"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        assert pipeline.state == RecordingState.IDLE
        assert pipeline.channel_id == "test_channel"
        assert pipeline.output_path is None
        assert pipeline.duration_seconds == 0.0
        assert pipeline.file_size_bytes == 0
        assert pipeline.download_speed == 0.0
        assert pipeline.bitrate == 0.0

    def test_get_status_idle(self):
        """IDLE 상태의 get_status() 반환 형식"""
        pipeline = FFmpegPipeline(channel_id="test_channel")
        status = pipeline.get_status()

        assert status["channel_id"] == "test_channel"
        assert status["state"] == "idle"
        assert status["is_recording"] is False
        assert status["output_path"] is None
        assert status["duration_seconds"] == 0.0
        assert status["start_time"] is None
        assert status["file_size_bytes"] == 0
        assert status["download_speed"] == 0.0
        assert status["bitrate"] == 0.0

    def test_clean_filename_basic(self):
        """기본 파일명 정리"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        # 정상적인 파일명 (공백 유지)
        result = pipeline._clean_filename("My Stream Title")
        assert result == "My Stream Title"

    def test_clean_filename_special_chars(self):
        """특수문자 제거 테스트"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        # Windows 금지 문자: \ / : * ? " < > |
        result = pipeline._clean_filename('Stream:Live/Test\\*?<>|"')
        assert "_" in result
        assert ":" not in result
        assert "/" not in result
        assert "\\" not in result
        assert "*" not in result
        assert "?" not in result
        assert '"' not in result
        assert "<" not in result
        assert ">" not in result
        assert "|" not in result

    def test_clean_filename_korean(self):
        """한글 파일명 유지"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        result = pipeline._clean_filename("[민성] 2026-02-17 19:30 방송제목")
        assert "민성" in result
        assert "방송제목" in result
        assert "2026-02-17 19_30" in result  # 콜론만 언더바로 바뀜
        # 콜론은 제거되어야 함
        assert ":" not in result

    def test_clean_filename_max_length(self):
        """파일명 길이 제한"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        long_name = "A" * 200
        result = pipeline._clean_filename(long_name)

        assert len(result) <= 150

    def test_clean_filename_empty(self):
        """빈 문자열 처리"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        result = pipeline._clean_filename("")
        assert result == ""

    def test_clean_filename_only_spaces(self):
        """공백만 있는 경우"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        result = pipeline._clean_filename("   ")
        # 공백을 언더바로 치환 후 strip하면 빈 문자열이 아닐 수 있음
        # 현재 구현: replace(" ", "_").strip() → "___".strip() → "___"
        assert len(result) <= 3  # 언더바만 남을 수 있음

    def test_clean_filename_complex(self):
        """복합 테스트: 실제 방송 제목 형식"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        # [스트리머] 2026-02-17 19:30 방송제목: 오늘은 게임방송!
        result = pipeline._clean_filename("[타냐] 2026-02-17 19:30 방송제목: 오늘은 게임방송!")

        assert "[타냐] 2026-02-17 19_30 방송제목_ 오늘은 게임방송!" in result
        assert "타냐" in result
        assert "방송제목" in result
        assert "게임방송" in result
        assert ":" not in result  # 콜론 제거됨
        assert len(result) <= 150

    def test_clean_filename_trailing_dots(self):
        """앞/뒤 점 처리"""
        pipeline = FFmpegPipeline(channel_id="test_channel")

        result = pipeline._clean_filename("...Test Stream...")
        # 현재 구현은 점을 명시적으로 제거하지 않음
        # 공백을 언더바로 치환: "...Test_Stream..."
        # strip()은 양옆 공백만 제거
        # 점은 Windows 파일명에서 허용되므로 그대로 유지됨
        assert "Test" in result
        assert "Stream" in result

    def test_state_transition_to_error(self):
        """ERROR 상태로 전환 시 get_status()"""
        pipeline = FFmpegPipeline(channel_id="test_channel")
        pipeline._state = RecordingState.ERROR

        status = pipeline.get_status()

        assert status["state"] == "error"
        assert status["is_recording"] is False

    def test_state_transition_to_completed(self):
        """COMPLETED 상태로 전환 시 get_status()"""
        pipeline = FFmpegPipeline(channel_id="test_channel")
        pipeline._state = RecordingState.COMPLETED

        status = pipeline.get_status()

        assert status["state"] == "completed"
        assert status["is_recording"] is False

    def test_state_transition_to_recording(self):
        """RECORDING 상태로 전환 시 get_status()"""
        pipeline = FFmpegPipeline(channel_id="test_channel")
        pipeline._state = RecordingState.RECORDING

        status = pipeline.get_status()

        assert status["state"] == "recording"
        assert status["is_recording"] is True


class TestYtdlpLiveCookieFallback:
    """TwitCasting 로그인 쿠키는 쿠키 없이 URL 추출에 실패했을 때만 쓴다.

    지금 잘 되는 녹화 경로를 그대로 두면서, 로그인 전용 라이브만 한 번 더 시도한다.
    """

    LIVE_URL = "https://twitcasting.tv/someone"
    LENT = "/tmp/tc_cookie_lent.txt"

    @pytest.fixture
    def pipeline(self, monkeypatch):
        from unittest.mock import AsyncMock
        from app.engine.pipeline import YtdlpLivePipeline
        from app.engine.pipeline import ytdlp as ytdlp_module

        monkeypatch.setattr("app.core.config.Settings.resolve_ffmpeg_path", lambda self: "ffmpeg")
        monkeypatch.setattr(ytdlp_module, "ffmpeg_supports_extension_picky", lambda path: False)
        pipeline = YtdlpLivePipeline(channel_id="someone")
        monkeypatch.setattr(pipeline, "_watch_process", AsyncMock())
        monkeypatch.setattr(pipeline, "_update_statistics_loop", AsyncMock())
        return pipeline

    @pytest.fixture
    def ffmpeg_cmds(self, monkeypatch):
        from unittest.mock import MagicMock

        cmds = []

        async def fake_exec(*cmd, **kwargs):
            cmds.append(list(cmd))
            return MagicMock()

        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", fake_exec)
        return cmds

    async def _start(self, pipeline, tmp_path, fallback_cookie_file):
        return await pipeline.start_recording(
            stream_obj=self.LIVE_URL,
            output_dir=str(tmp_path),
            filename="live.ts",
            fallback_cookie_file=fallback_cookie_file,
        )

    @pytest.mark.asyncio
    async def test_success_never_uses_the_cookie(self, pipeline, ffmpeg_cmds, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock
        from app.engine.pipeline.ytdlp import _StreamInput

        extract = AsyncMock(return_value=[_StreamInput(url="https://hls.example/live.m3u8", http_headers={})])
        monkeypatch.setattr(pipeline, "_extract_streams", extract)

        await self._start(pipeline, tmp_path, self.LENT)

        extract.assert_awaited_once()
        assert extract.await_args.kwargs.get("cookie_file") is None
        assert "-cookies" not in ffmpeg_cmds[0]

    @pytest.mark.asyncio
    async def test_failure_retries_once_with_the_cookie(self, pipeline, ffmpeg_cmds, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock
        from app.engine.pipeline.ytdlp import _StreamInput

        extract = AsyncMock(side_effect=[
            RuntimeError("yt-dlp URL 추출 실패 (code=1): ERROR: This video is only available for registered users"),
            [
                _StreamInput(
                    url="https://hls.twitcasting.tv/live.m3u8",
                    http_headers={"Origin": "https://twitcasting.tv"},
                    cookies="tc_ss=abc; Domain=.twitcasting.tv; Path=/; Secure; Expires=1790000000",
                )
            ],
        ])
        monkeypatch.setattr(pipeline, "_extract_streams", extract)

        await self._start(pipeline, tmp_path, self.LENT)

        assert extract.await_count == 2
        assert extract.await_args_list[1].kwargs["cookie_file"] == self.LENT
        cmd = ffmpeg_cmds[0]
        # yt-dlp의 FFmpegFD처럼 스트림 주소에 맞는 쿠키만 ffmpeg에 넘긴다.
        assert cmd[cmd.index("-cookies") + 1] == "tc_ss=abc; path=/; domain=.twitcasting.tv;\r\n"
        assert cmd.index("-cookies") < cmd.index("-i")

    @pytest.mark.asyncio
    async def test_failure_without_cookie_is_raised(self, pipeline, ffmpeg_cmds, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock

        extract = AsyncMock(side_effect=RuntimeError("yt-dlp URL 추출 실패"))
        monkeypatch.setattr(pipeline, "_extract_streams", extract)

        with pytest.raises(RuntimeError):
            await self._start(pipeline, tmp_path, None)

        extract.assert_awaited_once()
        assert pipeline.state == RecordingState.ERROR
        assert ffmpeg_cmds == []

    @pytest.mark.asyncio
    async def test_cookie_retry_failure_is_raised(self, pipeline, ffmpeg_cmds, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock

        extract = AsyncMock(side_effect=[RuntimeError("first"), RuntimeError("second")])
        monkeypatch.setattr(pipeline, "_extract_streams", extract)

        with pytest.raises(RuntimeError, match="second"):
            await self._start(pipeline, tmp_path, self.LENT)

        assert pipeline.state == RecordingState.ERROR
        assert ffmpeg_cmds == []

    @pytest.mark.asyncio
    async def test_extract_uses_the_lent_file_and_leaves_it(self, pipeline, tmp_path, monkeypatch):
        """빌려받은 사본은 빌려준 쪽이 지운다. 여기서 지우면 재시도 때 쿠키가 사라진다."""
        import json

        lent = tmp_path / "lent.txt"
        lent.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
        monkeypatch.setattr(
            "app.core.config.Settings.resolve_ytdlp_path", lambda self, auto_download=False: "yt-dlp"
        )
        cmds = []
        payload = {
            "url": "https://hls.twitcasting.tv/live.m3u8",
            "http_headers": {"Origin": "https://twitcasting.tv"},
            "cookies": "tc_ss=abc; Domain=.twitcasting.tv; Path=/",
        }

        class FakeProc:
            returncode = 0

            async def communicate(self):
                return json.dumps(payload).encode(), b""

        async def fake_exec(*cmd, **kwargs):
            cmds.append(list(cmd))
            return FakeProc()

        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", fake_exec)

        streams = await pipeline._extract_streams(
            self.LIVE_URL, "best", "NID_AUT=a; NID_SES=b", cookie_file=str(lent)
        )

        cmd = cmds[0]
        assert cmd[cmd.index("--cookies") + 1] == str(lent)
        assert cmd.count("--cookies") == 1
        assert lent.exists()
        assert len(streams) == 1
        assert streams[0].url == payload["url"]
        assert streams[0].http_headers == payload["http_headers"]
        assert streams[0].cookies == payload["cookies"]


class TestYtdlpSplitStreamsAndYoutube:
    """YouTube 라이브 분리 스트림(video+audio) 추출 및 ffmpeg 다중 입력 매핑 테스트."""

    @pytest.fixture
    def pipeline(self, monkeypatch):
        from unittest.mock import AsyncMock
        from app.engine.pipeline import YtdlpLivePipeline
        from app.engine.pipeline import ytdlp as ytdlp_module

        monkeypatch.setattr("app.core.config.Settings.resolve_ffmpeg_path", lambda self: "ffmpeg")
        monkeypatch.setattr(
            "app.core.config.Settings.resolve_ytdlp_path", lambda self, auto_download=False: "yt-dlp"
        )
        monkeypatch.setattr(ytdlp_module, "ffmpeg_supports_extension_picky", lambda path: False)
        pipeline = YtdlpLivePipeline(channel_id="@ArisugawaRinne")
        monkeypatch.setattr(pipeline, "_watch_process", AsyncMock())
        monkeypatch.setattr(pipeline, "_update_statistics_loop", AsyncMock())
        return pipeline

    @pytest.mark.asyncio
    async def test_extract_streams_returns_all_split_formats_and_passes_node_runtime(self, pipeline, monkeypatch):
        import json

        cmds = []
        payload = {
            "url": None,
            "http_headers": {"User-Agent": "UA-Top"},
            "requested_formats": [
                {
                    "format_id": "231",
                    "url": "https://manifest.googlevideo.com/video.m3u8",
                    "http_headers": {"User-Agent": "UA-Video"},
                    "manifest_stream_number": 0,
                    "protocol": "m3u8_native",
                },
                {
                    "format_id": "234",
                    "url": "https://manifest.googlevideo.com/audio.m3u8",
                    "http_headers": {"User-Agent": "UA-Audio"},
                    "manifest_stream_number": 0,
                    "protocol": "m3u8_native",
                },
            ],
        }

        class FakeProc:
            returncode = 0

            async def communicate(self):
                return json.dumps(payload).encode(), b""

        async def fake_exec(*cmd, **kwargs):
            cmds.append(list(cmd))
            return FakeProc()

        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", fake_exec)

        streams = await pipeline._extract_streams(
            "https://www.youtube.com/@ArisugawaRinne/live", "480p", None
        )

        cmd = cmds[0]
        assert cmd[cmd.index("--format") + 1] == (
            "best[height<=480]/bestvideo[height<=480]+bestaudio/best/bestvideo+bestaudio"
        )
        assert cmd[cmd.index("--js-runtimes") + 1] == "node"
        assert len(streams) == 2
        assert streams[0].url == "https://manifest.googlevideo.com/video.m3u8"
        assert streams[0].http_headers == {"User-Agent": "UA-Video"}
        assert streams[1].url == "https://manifest.googlevideo.com/audio.m3u8"
        assert streams[1].http_headers == {"User-Agent": "UA-Audio"}

    @pytest.mark.asyncio
    async def test_non_youtube_url_does_not_add_js_runtimes(self, pipeline, monkeypatch):
        import json

        cmds = []
        payload = {"url": "https://hls.twitcasting.tv/live.m3u8", "http_headers": {}}

        class FakeProc:
            returncode = 0

            async def communicate(self):
                return json.dumps(payload).encode(), b""

        async def fake_exec(*cmd, **kwargs):
            cmds.append(list(cmd))
            return FakeProc()

        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", fake_exec)

        await pipeline._extract_streams("https://twitcasting.tv/someone", "best", None)
        assert "--js-runtimes" not in cmds[0]

    @pytest.mark.asyncio
    async def test_start_recording_maps_split_streams_with_per_input_headers(self, pipeline, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock
        from app.engine.pipeline.ytdlp import _StreamInput

        extract = AsyncMock(
            return_value=[
                _StreamInput(
                    url="https://manifest.googlevideo.com/video.m3u8",
                    http_headers={"User-Agent": "UA-Video"},
                    manifest_stream_number=0,
                    protocol="m3u8_native",
                ),
                _StreamInput(
                    url="https://manifest.googlevideo.com/audio.m3u8",
                    http_headers={"User-Agent": "UA-Audio"},
                    manifest_stream_number=1,
                    protocol="m3u8_native",
                ),
            ]
        )
        monkeypatch.setattr(pipeline, "_extract_streams", extract)

        ffmpeg_cmds = []

        async def fake_exec(*cmd, **kwargs):
            ffmpeg_cmds.append(list(cmd))
            return MagicMock()

        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", fake_exec)

        await pipeline.start_recording(
            stream_obj="https://www.youtube.com/@ArisugawaRinne/live",
            output_dir=str(tmp_path),
            filename="yt_live.ts",
            quality="480p",
        )

        cmd = ffmpeg_cmds[0]
        i_indices = [idx for idx, arg in enumerate(cmd) if arg == "-i"]
        h_indices = [idx for idx, arg in enumerate(cmd) if arg == "-headers"]
        assert len(i_indices) == 2
        assert len(h_indices) == 2
        assert h_indices[0] < i_indices[0] < h_indices[1] < i_indices[1]
        assert cmd[i_indices[0] + 1] == "https://manifest.googlevideo.com/video.m3u8"
        assert cmd[i_indices[1] + 1] == "https://manifest.googlevideo.com/audio.m3u8"
        assert cmd[cmd.index("-c") + 1] == "copy"
        map_positions = [idx for idx, arg in enumerate(cmd) if arg == "-map"]
        assert [cmd[idx + 1] for idx in map_positions] == ["0:0", "1:1"]
        assert cmd[cmd.index("-f") + 1] == "mpegts"
        assert "-cookies" not in cmd

    @pytest.mark.asyncio
    async def test_cookie_fallback_injects_cookies_for_each_split_stream(self, pipeline, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock
        from app.engine.pipeline.ytdlp import _StreamInput

        extract = AsyncMock(
            side_effect=[
                RuntimeError("yt-dlp URL 추출 실패"),
                [
                    _StreamInput(
                        url="https://manifest.googlevideo.com/video.m3u8",
                        http_headers={"User-Agent": "UA"},
                        cookies="SID=v1; Domain=.youtube.com; Path=/",
                    ),
                    _StreamInput(
                        url="https://manifest.googlevideo.com/audio.m3u8",
                        http_headers={"User-Agent": "UA"},
                        cookies="SID=v1; Domain=.youtube.com; Path=/",
                    ),
                ],
            ]
        )
        monkeypatch.setattr(pipeline, "_extract_streams", extract)

        ffmpeg_cmds = []

        async def fake_exec(*cmd, **kwargs):
            ffmpeg_cmds.append(list(cmd))
            return MagicMock()

        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", fake_exec)

        await pipeline.start_recording(
            stream_obj="https://www.youtube.com/@ArisugawaRinne/live",
            output_dir=str(tmp_path),
            filename="yt_live.ts",
            fallback_cookie_file="/tmp/yt_cookies.txt",
        )

        cmd = ffmpeg_cmds[0]
        c_indices = [idx for idx, arg in enumerate(cmd) if arg == "-cookies"]
        i_indices = [idx for idx, arg in enumerate(cmd) if arg == "-i"]
        assert len(c_indices) == 2
        assert c_indices[0] < i_indices[0] < c_indices[1] < i_indices[1]
        assert [cmd[idx + 1] for idx in [i for i, a in enumerate(cmd) if a == "-map"]] == ["0:0", "1:0"]
