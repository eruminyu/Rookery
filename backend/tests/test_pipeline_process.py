"""녹화 파이프라인의 시작·종료 테스트.

ffmpeg 자리에 짧은 Python 프로그램을 띄운다. 파이프가 막히거나 종료 요청에 답하지 않는
문제는 가짜 객체로는 드러나지 않는다.
"""

import asyncio
import json
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.core.config import get_settings
from app.engine.pipeline import RecordingState, YtdlpLivePipeline
from app.engine.pipeline.meter import TransferMeter
from app.engine.pipeline.ytdlp import _StreamInput

_FAKE_FFMPEG = r"""
import os, sys, threading, time

mode, path = sys.argv[1:3]
quit_requested = threading.Event()

def listen():
    if os.read(0, 1) == b"q":
        quit_requested.set()

threading.Thread(target=listen, daemon=True).start()
out = open(path, "ab", buffering=0)

if mode == "noisy":
    sys.stderr.write("non monotonous DTS\n" * 50_000)
if mode == "denied":
    sys.exit("Error opening input files: Server returned 403 Forbidden (access denied)")
if mode in ("ended", "disk_full"):
    out.write(b"x" * 1000)
    sys.exit(0 if mode == "ended" else "Error writing trailer: No space left on device")
if mode == "stalled":
    out.write(b"x" * 1000)
if mode == "console_closed":
    out.write(b"x" * 1000)
    os._exit(0xC000013A - 2**32)

while mode == "hung" or not quit_requested.is_set():
    if mode != "stalled":
        out.write(b"x" * 1000)
    time.sleep(0.02)
out.write(b"END")
"""


@pytest.fixture
def make_pipeline(tmp_path, monkeypatch):
    """ffmpeg 대신 정해진 방식으로 움직이는 프로그램을 띄우는 파이프라인을 만든다."""
    settings = get_settings()
    settings.download_dir = str(tmp_path / "rec")
    settings.live_format = "ts"
    monkeypatch.setattr(type(settings), "resolve_ffmpeg_path", lambda self: "ffmpeg")
    monkeypatch.setattr(YtdlpLivePipeline, "_STATS_INTERVAL", 0.05)
    script = tmp_path / "fake_ffmpeg.py"
    script.write_text(_FAKE_FFMPEG, encoding="utf-8")

    def make(mode: str) -> YtdlpLivePipeline:
        pipeline = YtdlpLivePipeline(channel_id="ch")
        streams = [_StreamInput(url="https://cdn.example.com/a.m3u8", http_headers={})]
        monkeypatch.setattr(pipeline, "_extract_streams", AsyncMock(return_value=streams))
        monkeypatch.setattr(
            pipeline,
            "_build_ffmpeg_command",
            lambda ffmpeg, streams, cookies, output: [
                sys.executable, "-X", "utf8", str(script), mode, str(output)
            ],
        )
        return pipeline

    return make


async def _start(pipeline: YtdlpLivePipeline, **kwargs) -> Path:
    return Path(await pipeline.start_recording(stream_obj="https://example.com/live", **kwargs))


async def _wait_for_data(pipeline: YtdlpLivePipeline) -> None:
    deadline = time.monotonic() + 10
    while not pipeline.file_size_bytes:
        assert time.monotonic() < deadline, "녹화 데이터가 들어오지 않았습니다."
        await asyncio.sleep(0.02)


@pytest.mark.asyncio
class TestStop:
    async def test_file_is_closed_before_stop_returns(self, make_pipeline):
        pipeline = make_pipeline("normal")
        path = await _start(pipeline)
        await _wait_for_data(pipeline)

        await pipeline.stop_recording()

        assert pipeline.state == RecordingState.COMPLETED
        assert pipeline.failure is None
        assert path.read_bytes().endswith(b"END")
        assert pipeline.file_size_bytes == path.stat().st_size

    async def test_heavy_ffmpeg_warnings_do_not_block_the_recording(self, make_pipeline):
        """stderr를 읽지 않으면 파이프가 가득 차 ffmpeg가 멈추고 강제 종료됐다."""
        pipeline = make_pipeline("noisy")
        path = await _start(pipeline)
        await asyncio.wait_for(_wait_for_data(pipeline), timeout=10)

        await pipeline.stop_recording()

        assert path.read_bytes().endswith(b"END")

    async def test_numbers_stop_moving_after_the_end(self, make_pipeline):
        pipeline = make_pipeline("normal")
        await _start(pipeline)
        await _wait_for_data(pipeline)
        await pipeline.stop_recording()

        first = pipeline.get_status()
        await asyncio.sleep(0.2)
        assert pipeline.get_status() == first
        assert first["download_speed"] == 0
        assert first["bitrate"] == 0

    async def test_unresponsive_ffmpeg_is_killed(self, make_pipeline, monkeypatch):
        monkeypatch.setattr(YtdlpLivePipeline, "_STOP_TIMEOUT", 0.5)
        pipeline = make_pipeline("hung")
        path = await _start(pipeline)
        await _wait_for_data(pipeline)

        await asyncio.wait_for(pipeline.stop_recording(), timeout=10)

        assert pipeline.state == RecordingState.COMPLETED
        size = path.stat().st_size
        await asyncio.sleep(0.2)
        assert path.stat().st_size == size, "녹화 프로세스가 살아 있습니다."

    async def test_two_stop_requests_wait_for_the_same_end(self, make_pipeline):
        pipeline = make_pipeline("normal")
        path = await _start(pipeline)
        await _wait_for_data(pipeline)

        await asyncio.gather(pipeline.stop_recording(), pipeline.stop_recording())

        assert path.read_bytes().endswith(b"END")


@pytest.mark.asyncio
class TestEndByItself:
    async def test_broadcast_end_is_completed(self, make_pipeline):
        pipeline = make_pipeline("ended")
        path = await _start(pipeline)
        await asyncio.wait_for(pipeline.wait_finished(), timeout=10)

        assert pipeline.state == RecordingState.COMPLETED
        assert pipeline.failure is None
        assert not pipeline.died_without_data
        # 통계 주기보다 빨리 끝나도 마지막 크기가 남아야 이력에 기록된다.
        assert pipeline.file_size_bytes == path.stat().st_size == 1000

    async def test_reason_is_kept_when_it_breaks_off(self, make_pipeline):
        pipeline = make_pipeline("disk_full")
        path = await _start(pipeline)
        await asyncio.wait_for(pipeline.wait_finished(), timeout=10)

        assert pipeline.state == RecordingState.ERROR
        assert "No space left on device" in pipeline.failure
        assert path.exists()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows 콘솔에만 있는 종료 코드다.")
    async def test_closing_the_window_is_not_a_failure(self, make_pipeline):
        """창을 닫으면 ffmpeg도 신호를 받아, 앱이 종료를 시작하기 전에 끝난다."""
        pipeline = make_pipeline("console_closed")
        await _start(pipeline)
        await asyncio.wait_for(pipeline.wait_finished(), timeout=10)

        assert pipeline.state == RecordingState.COMPLETED
        assert pipeline.failure is None

    async def test_empty_file_is_not_left_behind(self, make_pipeline):
        pipeline = make_pipeline("denied")
        path = await _start(pipeline)
        await asyncio.wait_for(pipeline.wait_finished(), timeout=10)

        assert pipeline.state == RecordingState.ERROR
        assert "403" in pipeline.failure
        assert pipeline.died_without_data
        assert not path.exists()

    async def test_recording_that_stops_growing_is_given_up(self, make_pipeline, monkeypatch):
        """감시 루프가 다시 시작할 수 있도록 오류로 끝나야 한다."""
        monkeypatch.setattr(YtdlpLivePipeline, "_STALL_TICKS", 5)
        pipeline = make_pipeline("stalled")
        path = await _start(pipeline)
        await asyncio.wait_for(pipeline.wait_finished(), timeout=10)

        assert pipeline.state == RecordingState.ERROR
        assert "받은 데이터가 없습니다" in pipeline.failure
        assert path.read_bytes().endswith(b"END"), "받은 부분은 정상적으로 닫혀야 합니다."


@pytest.mark.asyncio
class TestStart:
    async def test_missing_ffmpeg_is_an_error_state(self, make_pipeline, monkeypatch):
        """IDLE로 남으면 감시 루프가 실패를 알아채지 못해 다시 시도하지 않는다."""

        def missing(self):
            raise FileNotFoundError("ffmpeg를 찾을 수 없습니다.")

        monkeypatch.setattr(type(get_settings()), "resolve_ffmpeg_path", missing)
        pipeline = make_pipeline("normal")
        with pytest.raises(FileNotFoundError):
            await _start(pipeline)
        assert pipeline.state == RecordingState.ERROR

    async def test_unusable_folder_is_an_error_state(self, make_pipeline, tmp_path):
        (tmp_path / "file").write_text("폴더가 아님", encoding="utf-8")
        pipeline = make_pipeline("normal")
        with pytest.raises(OSError):
            await _start(pipeline, output_dir=str(tmp_path / "file"))
        assert pipeline.state == RecordingState.ERROR

    async def test_same_name_does_not_overwrite_the_earlier_recording(self, make_pipeline):
        first, second = make_pipeline("ended"), make_pipeline("ended")
        one = await _start(first, filename="방송.ts")
        two = await _start(second, filename="방송.ts")
        await asyncio.wait_for(first.wait_finished(), timeout=10)
        await asyncio.wait_for(second.wait_finished(), timeout=10)

        assert (one.name, two.name) == ("방송.ts", "방송 (2).ts")
        assert one.stat().st_size == two.stat().st_size == 1000

    async def test_reserved_file_is_removed_when_ffmpeg_cannot_start(self, make_pipeline, monkeypatch):
        pipeline = make_pipeline("normal")
        monkeypatch.setattr(
            pipeline, "_build_ffmpeg_command", lambda *args: ["없는-프로그램-이름", "x"]
        )
        with pytest.raises(FileNotFoundError):
            await _start(pipeline)
        assert list(Path(get_settings().download_dir).iterdir()) == []

    async def test_requested_container_wins_over_the_setting(self, make_pipeline):
        get_settings().live_format = "mp4"
        pipeline = make_pipeline("ended")
        path = await _start(pipeline, container="ts")
        await asyncio.wait_for(pipeline.wait_finished(), timeout=10)
        assert path.suffix == ".ts"


@pytest.mark.asyncio
class TestExtraction:
    """yt-dlp 자리에도 Python 프로그램을 띄운다."""

    @pytest.fixture
    def pipeline(self, tmp_path, monkeypatch):
        """yt-dlp가 뜨면 표시 파일을 만들고, 끝내지 않으면 표시 파일을 계속 키운다."""
        script = tmp_path / "fake_ytdlp.py"
        script.write_text(
            "import sys, time\n"
            "while True:\n"
            f"    open({str(tmp_path / 'alive')!r}, 'a').write('x'); time.sleep(0.02)\n",
            encoding="utf-8",
        )
        original = asyncio.create_subprocess_exec

        async def spawn(program, *args, **kwargs):
            if program == "fake-ytdlp":
                return await original(sys.executable, str(script), **kwargs)
            return await original(program, *args, **kwargs)

        monkeypatch.setattr(type(get_settings()), "resolve_ytdlp_path", lambda self: "fake-ytdlp")
        monkeypatch.setattr("app.engine.pipeline.ytdlp.asyncio.create_subprocess_exec", spawn)
        self.alive = tmp_path / "alive"
        return YtdlpLivePipeline(channel_id="ch")

    async def _assert_killed(self):
        await asyncio.sleep(0.2)
        size = self.alive.stat().st_size
        await asyncio.sleep(0.2)
        assert self.alive.stat().st_size == size, "yt-dlp가 살아 있습니다."

    async def test_cancelling_the_start_kills_ytdlp(self, pipeline):
        start = asyncio.create_task(pipeline._extract_streams("https://example.com", "best", None))
        while not self.alive.exists():
            await asyncio.sleep(0.02)
        start.cancel()
        with pytest.raises(asyncio.CancelledError):
            await start
        await self._assert_killed()

    async def test_hanging_ytdlp_is_given_up(self, pipeline, monkeypatch):
        monkeypatch.setattr(YtdlpLivePipeline, "_EXTRACT_TIMEOUT", 1.0)
        with pytest.raises(RuntimeError, match="방송 주소를 찾지 못했습니다"):
            await pipeline._extract_streams("https://example.com", "best", None)
        await self._assert_killed()


class TestCommand:
    """ffmpeg 명령줄 구성."""

    def _build(self, monkeypatch, name: str, **stream) -> list[str]:
        monkeypatch.setattr(
            "app.engine.pipeline.ytdlp.ffmpeg_supports_extension_picky", lambda path: False
        )
        source = _StreamInput(url="https://cdn.example.com/a.m3u8", http_headers={}, **stream)
        return YtdlpLivePipeline("ch")._build_ffmpeg_command(
            "ffmpeg", [source], bool(stream.get("cookies")), Path(name)
        )

    @pytest.mark.parametrize(
        ("name", "muxer"),
        [("a.ts", "mpegts"), ("a.mkv", "matroska"), ("a.mp4", "mp4"), ("a.flv", "mpegts")],
    )
    def test_content_matches_the_extension(self, monkeypatch, name, muxer):
        cmd = self._build(monkeypatch, name)
        assert cmd[cmd.index("-f") + 1] == muxer

    def test_mp4_survives_an_abrupt_end(self, monkeypatch):
        cmd = self._build(monkeypatch, "a.mp4", acodec="mp4a.40.2")
        assert "frag_keyframe" in cmd[cmd.index("-movflags") + 1]
        assert "aac_adtstoasc" in cmd

    def test_aac_filter_is_not_applied_to_other_codecs(self, monkeypatch):
        assert "aac_adtstoasc" not in self._build(monkeypatch, "a.mp4", acodec="opus")

    def test_silent_server_does_not_hang_the_recording(self, monkeypatch):
        cmd = self._build(monkeypatch, "a.ts")
        assert cmd.index("-rw_timeout") < cmd.index("-i"), "입력 옵션은 -i 앞에 있어야 합니다."

    def test_login_cookies_are_not_logged(self, monkeypatch):
        cmd = self._build(monkeypatch, "a.ts", cookies="tc_ss=secret-value; Domain=.twitcasting.tv")
        assert any("secret-value" in arg for arg in cmd)
        assert "secret-value" not in YtdlpLivePipeline._loggable(cmd)


class TestTransferMeter:
    @pytest.fixture
    def clock(self, monkeypatch):
        now = {"t": 100.0}
        monkeypatch.setattr("app.engine.pipeline.meter.time.monotonic", lambda: now["t"])
        return now

    def test_speed_is_averaged_over_bursts(self, clock):
        """HLS는 조각을 몰아서 쓴다. 직전 값과만 비교하면 0과 최댓값을 오간다."""
        meter = TransferMeter()
        size = 0
        speeds = []
        for tick in range(20):
            if tick % 2 == 0:
                size += 4 * 1024 * 1024
            meter.update(size)
            speeds.append(meter.speed_mb)
            clock["t"] += 2.0
        assert all(0.7 < speed < 1.4 for speed in speeds[6:]), speeds

    def test_active_time_counts_only_while_data_arrives(self, clock):
        meter = TransferMeter()
        for size in (0, 10, 20, 30, 30, 30):
            meter.update(size)
            clock["t"] += 2.0
        assert meter.active_seconds == 4.0
        assert meter.idle_ticks == 2

    def test_no_data_means_no_active_time(self, clock):
        meter = TransferMeter()
        meter.update(0)
        assert (meter.active_seconds, meter.speed_mb, meter.bitrate_kbps) == (0.0, 0.0, 0.0)
