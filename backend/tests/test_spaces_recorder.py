"""X Spaces 녹화기 테스트. yt-dlp 자리에 짧은 Python 프로그램을 띄운다."""

import asyncio
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.core.config import get_settings
from app.core.process import SPAWN_OPTIONS
from app.engine.base import Platform
from app.engine.conductor import Conductor
from app.engine.spaces_recorder import SpacesRecorder
from app.services.notifications import NotificationKind

KEY = "x_spaces:someone"

_FAKE_YTDLP = """
import os, sys, time

mode, output = sys.argv[1:3]
if mode == "expired":
    sys.exit("WARNING: 확인 중\\nERROR: [twitter:spaces] Could not authenticate you")
part = open(output + ".part", "ab", buffering=0)
part.write(b"x" * 1000)
if mode == "ended":
    part.close()
    os.rename(output + ".part", output)
    sys.exit(0)
if mode == "broken":
    sys.exit("ERROR: Unable to download fragment")
if mode == "console_closed":
    os._exit(0xC000013A - 2**32)
while True:
    part.write(b"x" * 1000)
    time.sleep(0.02)
"""


@pytest.fixture
def conductor(tmp_path, monkeypatch):
    """Space 채널 하나가 등록된 감시 엔진. mode로 yt-dlp의 행동을 정한다."""
    monkeypatch.setattr("app.engine.spaces_recorder.STATS_INTERVAL", 0.05)
    monkeypatch.setattr("app.engine.spaces_recorder.TERMINATE_TIMEOUT", 1.0)
    monkeypatch.setattr(Conductor, "_RETRY_DELAY", 0)
    script = tmp_path / "fake_ytdlp.py"
    script.write_text(_FAKE_YTDLP, encoding="utf-8")

    class Engine:
        mode = "recording"
        started = 0

        async def start_ytdlp_recording(self, **kwargs):
            Engine.started += 1
            output = str(tmp_path / f"space{Engine.started}.m4a")
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-X", "utf8", str(script), self.mode, output,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, **SPAWN_OPTIONS,
            )
            return process, output

        async def check_live_status(self, channel_id):
            return {"is_live": True, "channel_name": "someone", "title": "수다", "space_id": "1abc"}

    get_settings().max_record_retries = 2
    conductor = Conductor(notifier=Mock())
    conductor.add_channel("someone", platform=Platform.X_SPACES)
    conductor._running = True
    conductor.engine = Engine()
    conductor._spaces = SpacesRecorder(lambda: conductor.engine)
    conductor._x_spaces_engine = conductor.engine
    task = conductor._channels[KEY]
    task.is_live = True
    task._current_space_id = "1abc"
    return conductor


async def _finish(conductor) -> None:
    await asyncio.wait_for(conductor._channels[KEY].watch_task, timeout=15)


def _titles(conductor) -> list[str]:
    return [call.kwargs["title"] for call in conductor._notifier.notify.call_args_list]


@pytest.mark.asyncio
class TestSpacesRecording:
    async def test_status_has_the_same_numbers_as_other_platforms(self, conductor):
        await conductor._start_recording(KEY)
        await conductor._confirm_recording(conductor._channels[KEY])

        recording = conductor.get_all_status()[0]["recording"]

        assert recording["is_recording"] is True
        assert recording["file_size_bytes"] > 0
        assert recording["start_time"]
        assert recording["output_path"].endswith(".m4a")
        await conductor.stop_manual_recording(KEY)

    async def test_stop_keeps_what_was_recorded(self, conductor, tmp_path):
        await conductor._start_recording(KEY)
        await conductor._confirm_recording(conductor._channels[KEY])

        await conductor.stop_manual_recording(KEY)

        saved = tmp_path / "space1.m4a"
        size = saved.stat().st_size
        assert size > 0
        assert not Path(f"{saved}.part").exists()
        await asyncio.sleep(0.2)
        assert saved.stat().st_size == size, "yt-dlp가 살아 있습니다."
        history = conductor.get_live_history()
        assert [entry["output_path"] for entry in history] == [str(saved)]
        assert "⏹ 녹화 완료" in _titles(conductor)
        assert not conductor._channels[KEY].recording_broke_off, "멈춘 녹화를 다시 시작하면 안 된다."

    async def test_expired_cookie_is_not_shown_as_recording(self, conductor):
        """yt-dlp가 바로 실패해도 계속 녹화 중으로 표시됐다."""
        conductor.engine.mode = "expired"
        result = await conductor.start_manual_recording(KEY)

        assert "Could not authenticate you" in result["error"]
        assert conductor.get_all_status()[0]["recording"] is None
        assert _titles(conductor)[-1] == "❌ Spaces 녹화 시작 실패"
        assert conductor.get_live_history() == []

    async def test_end_of_space_is_recorded(self, conductor, tmp_path):
        conductor.engine.mode = "ended"
        await conductor._start_recording(KEY)
        await _finish(conductor)

        assert (tmp_path / "space1.m4a").stat().st_size == 1000
        assert conductor.get_live_history()[0]["file_size_bytes"] == 1000
        assert _titles(conductor)[-1] == "⏹ 녹화 완료"

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows 콘솔에만 있는 종료 코드다.")
    async def test_closing_the_window_is_not_a_failure(self, conductor):
        conductor.engine.mode = "console_closed"
        await conductor._start_recording(KEY)
        await _finish(conductor)

        assert _titles(conductor)[-1] == "⏹ 녹화 완료"
        assert conductor._channels[KEY].last_error is None

    async def test_broken_recording_is_kept_and_started_again(self, conductor, tmp_path):
        conductor.engine.mode = "broken"
        await conductor._start_recording(KEY)
        await _finish(conductor)
        assert (tmp_path / "space1.m4a").stat().st_size == 1000
        assert _titles(conductor)[-1] == "⚠️ 녹화 끊김"

        conductor.engine.mode = "recording"
        task = conductor._channels[KEY]
        await conductor._retry_stalled_recording(KEY, task)

        assert task.is_recording
        assert task.last_error is None
        await conductor.remove_channel(KEY)

    async def test_failed_starts_do_not_repeat_forever(self, conductor):
        task = conductor._channels[KEY]
        conductor.engine.mode = "ended"
        await conductor._start_recording(KEY)
        await _finish(conductor)
        task.spaces_meter._first_growth, task.spaces_meter._last_growth = 0.0, 3600.0

        task._current_space_id = None  # 주소를 알 수 없어 시작 자체가 실패한다.
        for _ in range(6):
            await conductor._retry_stalled_recording(KEY, task)

        assert task.recording_gave_up
        kinds = [c.kwargs["kind"] for c in conductor._notifier.notify.call_args_list]
        assert kinds.count(NotificationKind.RECORDING_FAILED) == 1

    async def test_healthy_recording_that_ends_is_checked_right_away(self, conductor, monkeypatch):
        """Space는 5분마다 확인하므로 그대로 두면 그만큼을 놓친다."""
        monkeypatch.setattr(Conductor, "_HEALTHY_RECORDING_SECONDS", 0)
        conductor.engine.mode = "ended"
        await conductor._start_recording(KEY)
        await _finish(conductor)
        assert conductor._scan_events[KEY].is_set()
