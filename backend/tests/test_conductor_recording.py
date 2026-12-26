"""감시 엔진의 녹화 시작·중지·재시도·기록 테스트.

파이프라인만 가짜로 바꾸고 나머지(상태 조회 결과 반영, 저장소, 알림)는 실제 코드를 쓴다.
"""

import asyncio
import time
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.core.config import get_settings
from app.engine.base import Platform
from app.engine.conductor import Conductor
from app.engine.pipeline import RecordingState
from app.services.notifications import NotificationKind
from app.services.uploads import UploadService

KEY = "chzzk:ch1"


class FakePipeline:
    """테스트가 시키는 대로 끝나는 파이프라인."""

    instances: list["FakePipeline"] = []
    #: 다음 녹화들이 시작할 때 던질 오류. 비면 성공한다.
    start_errors: list[Exception] = []
    #: 녹화 준비에 걸리는 시간.
    prepare_seconds = 0.0
    stop_seconds = 0.0
    #: 시작하자마자 받은 용량.
    initial_bytes = 1000
    output_path = "live.ts"

    def __init__(self, channel_id: str) -> None:
        self.state = RecordingState.IDLE
        self.failure: str | None = None
        self.size = 0
        self.active_seconds = 0.0
        self.kwargs: dict = {}
        self._finished = asyncio.Event()
        FakePipeline.instances.append(self)

    @property
    def died_without_data(self) -> bool:
        return self._finished.is_set() and self.size == 0

    async def start_recording(self, **kwargs) -> str:
        self.kwargs = kwargs
        await asyncio.sleep(self.prepare_seconds)
        if FakePipeline.start_errors:
            self.state = RecordingState.ERROR
            raise FakePipeline.start_errors.pop(0)
        self.state = RecordingState.RECORDING
        self.size = self.initial_bytes
        return "live.ts"

    async def stop_recording(self) -> None:
        self.state = RecordingState.STOPPING
        await asyncio.sleep(self.stop_seconds)
        self.end()

    async def wait_finished(self) -> None:
        await self._finished.wait()

    def end(self, failure: str | None = None, active_seconds: float = 0.0) -> None:
        self.failure = failure
        self.active_seconds = active_seconds
        self.state = RecordingState.ERROR if failure else RecordingState.COMPLETED
        self._finished.set()

    def get_status(self) -> dict:
        return {
            "state": self.state.value,
            "is_recording": self.state == RecordingState.RECORDING,
            "output_path": self.output_path,
            "start_time": "2026-12-25T10:00:00",
            "duration_seconds": 90.0,
            "file_size_bytes": self.size,
        }


class Platforms:
    """상태 조회 결과를 순서대로 돌려주는 가짜 플랫폼. 마지막 값은 계속 되풀이한다."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls = 0

    async def check_live_status(self, channel_id: str) -> dict:
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get_stream_url(self, channel_id: str) -> str:
        return f"https://example.com/{channel_id}"


def live(**extra) -> dict:
    return {"is_live": True, "channel_name": "스트리머", "title": "방송", **extra}


OFFLINE = {"is_live": False, "channel_name": None, "title": None}


@pytest.fixture
def conductor(monkeypatch):
    """대기 시간을 없앤 감시 엔진. 채널 하나(KEY)가 등록돼 있다."""
    monkeypatch.setattr("app.engine.conductor.YtdlpLivePipeline", FakePipeline)
    monkeypatch.setattr(Conductor, "_CDN_READY_DELAY", 0)
    monkeypatch.setattr(Conductor, "_RETRY_DELAY", 0)
    monkeypatch.setattr(Conductor, "_INTERVAL_RECHECK", 0.01)
    monkeypatch.setattr(FakePipeline, "instances", [])
    monkeypatch.setattr(FakePipeline, "start_errors", [])
    get_settings().monitor_interval = 0.01
    get_settings().max_record_retries = 2
    get_settings().chat_archive_enabled = False

    conductor = Conductor(notifier=Mock())
    conductor.add_channel("ch1")
    conductor._running = True
    conductor._chzzk_engine = Platforms(httpx.ConnectError("테스트에서는 접속하지 않는다"))
    return conductor


def set_platform(conductor: Conductor, *answers) -> Platforms:
    platform = Platforms(*answers)
    conductor._chzzk_engine = platform
    return platform


def notices(conductor: Conductor, kind: NotificationKind | None = None) -> list[dict]:
    sent = [call.kwargs for call in conductor._notifier.notify.call_args_list]
    return [n for n in sent if kind is None or n["kind"] == kind]


async def until(condition, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "제한 시간 안에 조건이 충족되지 않았습니다."
        await asyncio.sleep(0.005)


@pytest.mark.asyncio
class TestStartOnce:
    async def test_overlapping_starts_share_one_recorder(self, conductor, monkeypatch):
        """자동 시작을 준비하는 동안 수동으로 시작하면 녹화기가 두 개 붙었다."""
        monkeypatch.setattr(FakePipeline, "prepare_seconds", 0.1)
        platform = set_platform(conductor, live())
        automatic = asyncio.create_task(conductor._start_recording(KEY))
        await asyncio.sleep(0.02)

        result = await conductor.start_manual_recording(KEY)
        await automatic

        assert len(FakePipeline.instances) == 1
        assert result["is_recording"] is True
        assert "error" not in result
        assert platform.calls == 0, "준비 중이면 상태를 다시 조회할 이유가 없다."

    async def test_stop_during_preparation_cancels_it(self, conductor, monkeypatch):
        monkeypatch.setattr(FakePipeline, "prepare_seconds", 30)
        set_platform(conductor, live())
        start = asyncio.create_task(conductor.start_manual_recording(KEY))
        await until(lambda: FakePipeline.instances)

        stopped = await conductor.stop_manual_recording(KEY)

        assert "취소" in stopped["message"]
        assert "중지" in (await start)["error"]
        assert conductor._channels[KEY].pipeline is None


@pytest.mark.asyncio
class TestRemoveChannel:
    async def test_recording_is_stopped_first(self, conductor):
        """목록에서 먼저 빼면 녹화 프로세스만 남고 멈출 방법이 없어진다."""
        set_platform(conductor, live())
        await conductor._start_recording(KEY)

        await conductor.remove_channel(KEY)

        assert FakePipeline.instances[0].state == RecordingState.COMPLETED
        assert KEY not in conductor._channels
        assert len(conductor.get_live_history()) == 1

    async def test_preparation_is_cancelled(self, conductor, monkeypatch):
        monkeypatch.setattr(FakePipeline, "prepare_seconds", 30)
        set_platform(conductor, live())
        start = asyncio.create_task(conductor._start_recording(KEY))
        await until(lambda: FakePipeline.instances)

        await asyncio.wait_for(conductor.remove_channel(KEY), timeout=5)

        await start
        assert FakePipeline.instances[0].state == RecordingState.IDLE

    async def test_removing_twice_is_harmless(self, conductor, monkeypatch):
        monkeypatch.setattr(FakePipeline, "stop_seconds", 0.05)
        await conductor._start_recording(KEY)
        await asyncio.gather(conductor.remove_channel(KEY), conductor.remove_channel(KEY))
        assert KEY not in conductor._channels

    async def test_channel_goes_away_even_if_stopping_fails(self, conductor, monkeypatch):
        monkeypatch.setattr(conductor, "_stop_recording", AsyncMock(side_effect=OSError("고장")))
        await conductor.remove_channel(KEY)
        assert KEY not in conductor._channels


@pytest.mark.asyncio
class TestResultIsRecorded:
    async def _record(self, conductor):
        await conductor._start_recording(KEY, channel_name="스트리머", title="방송")
        return FakePipeline.instances[-1]

    async def test_broadcast_that_ends_by_itself(self, conductor):
        pipeline = await self._record(conductor)
        # 방송이 끝나면 플랫폼이 채널명을 주지 않기도 한다.
        conductor._apply_status(conductor._channels[KEY], OFFLINE)
        pipeline.end()
        await until(conductor.get_live_history)

        assert conductor.get_live_history()[0]["channel_name"] == "스트리머"
        assert len(notices(conductor, NotificationKind.RECORDING_COMPLETED)) == 1

    async def test_manual_stop_is_recorded_exactly_once(self, conductor):
        await self._record(conductor)
        await conductor.stop_manual_recording(KEY)

        assert len(conductor.get_live_history()) == 1
        assert len(notices(conductor, NotificationKind.RECORDING_COMPLETED)) == 1

    async def test_broken_recording_is_kept_and_reported(self, conductor):
        pipeline = await self._record(conductor)
        pipeline.end(failure="No space left on device")
        await until(conductor.get_live_history)

        assert not notices(conductor, NotificationKind.RECORDING_COMPLETED)
        notice = notices(conductor, NotificationKind.RECORDING_FAILED)[0]
        assert notice["fields"]["이유"] == "No space left on device"
        assert "자동으로 다시 녹화" in notice["description"]
        assert "No space left" in conductor.get_all_status()[0]["last_error"]

    async def test_manual_channel_is_told_to_press_the_button(self, conductor):
        conductor._channels[KEY].auto_record = False
        pipeline = await self._record(conductor)
        pipeline.end(failure="끊김")
        await until(lambda: notices(conductor, NotificationKind.RECORDING_FAILED))
        notice = notices(conductor, NotificationKind.RECORDING_FAILED)[0]
        assert "녹화 버튼" in notice["description"]

    async def test_recording_without_data_is_not_a_result(self, conductor):
        pipeline = await self._record(conductor)
        pipeline.size = 0
        pipeline.end()
        await asyncio.sleep(0.02)
        assert conductor.get_live_history() == []
        assert not notices(conductor, NotificationKind.RECORDING_COMPLETED)

    async def test_finished_file_is_handed_over(self, conductor):
        """끊긴 녹화도 그 지점까지는 볼 수 있으므로 함께 넘긴다. 받은 것이 없으면 넘길 파일도 없다."""
        ready: list[str] = []
        conductor._on_file_ready = ready.append
        for size, failure, expected in ((0, None, 0), (1000, None, 1), (1000, "끊김", 2)):
            pipeline = await self._record(conductor)
            pipeline.size = size
            assert conductor.active_files() == ["live.ts"]
            pipeline.end(failure=failure)
            await asyncio.sleep(0.02)
            assert ready == ["live.ts"] * expected
            assert conductor.active_files() == []

    async def test_upload_trouble_does_not_reach_the_recording(self, conductor, tmp_path, monkeypatch):
        get_settings().upload_enabled = True
        monkeypatch.setattr(FakePipeline, "output_path", str(tmp_path / "live.ts"))
        (tmp_path / "live.ts").write_bytes(b"video")
        service = UploadService()
        service._repo = Mock(add=Mock(side_effect=RuntimeError("저장소 고장")))
        conductor._on_file_ready = service.enqueue

        (await self._record(conductor)).end()
        await until(conductor.get_live_history)

        assert service._repo.add.called
        assert len(notices(conductor, NotificationKind.RECORDING_COMPLETED)) == 1

    async def test_app_shutdown_records_every_channel_together(self, conductor, monkeypatch):
        monkeypatch.setattr(FakePipeline, "stop_seconds", 0.2)
        for number in range(2, 6):
            conductor.add_channel(f"ch{number}")
        await asyncio.gather(*(conductor._start_recording(key) for key in conductor._channels))

        began = time.monotonic()
        await conductor.stop()

        assert time.monotonic() - began < 0.6, "채널 수만큼 종료가 늦어지면 안 된다."
        assert len(conductor.get_live_history()) == 5


@pytest.mark.asyncio
class TestRetry:
    @pytest.fixture
    def task(self, conductor):
        task = conductor._channels[KEY]
        task.is_live = True
        return task

    async def _break(self, conductor, seconds: float) -> None:
        FakePipeline.instances[-1].end(failure="끊김", active_seconds=seconds)
        await until(lambda: conductor._channels[KEY].record_error)

    async def test_long_recordings_do_not_use_up_the_retries(self, conductor, task):
        """긴 방송에서 가끔 끊기는 것만으로 녹화를 포기하면 안 된다."""
        await conductor._start_recording(KEY)
        for _ in range(6):
            await self._break(conductor, seconds=600)
            await conductor._retry_stalled_recording(KEY, task)
            assert task.is_recording
        assert task.last_error is None

    async def test_gives_up_once_and_says_so(self, conductor, task):
        await conductor._start_recording(KEY)
        await self._break(conductor, seconds=600)
        FakePipeline.start_errors.extend(RuntimeError("접근 거부") for _ in range(10))
        for _ in range(6):
            await conductor._retry_stalled_recording(KEY, task)

        assert len(FakePipeline.instances) == 1 + 2, "설정한 횟수만 다시 시도한다."
        titles = [n["title"] for n in notices(conductor, NotificationKind.RECORDING_FAILED)]
        assert titles == ["⚠️ 녹화 끊김", "❌ 녹화 중단"]
        # 다음 조회에서도 지워지지 않아야 사용자가 볼 수 있다.
        conductor._apply_status(task, live())
        assert task.last_error == "최대 재시도 횟수 초과로 녹화 중단됨"

    async def test_retries_turned_off(self, conductor, task):
        get_settings().max_record_retries = 0
        await conductor._start_recording(KEY)
        await self._break(conductor, seconds=600)
        await conductor._retry_stalled_recording(KEY, task)

        assert len(FakePipeline.instances) == 1
        sent = notices(conductor, NotificationKind.RECORDING_FAILED)
        assert [n["title"] for n in sent] == ["⚠️ 녹화 끊김"]
        assert "녹화 버튼" in sent[0]["description"]

    async def test_failed_retry_after_the_end_is_not_reported(self, conductor, task):
        """방송이 막 끝난 직후에는 플랫폼이 잠시 더 '방송 중'이라고 답한다."""
        await conductor._start_recording(KEY)
        FakePipeline.instances[-1].end()
        FakePipeline.start_errors.append(RuntimeError("방송 중이 아님"))
        await conductor._retry_stalled_recording(KEY, task)
        await conductor._handle_live_ended(KEY, task)

        assert not notices(conductor, NotificationKind.RECORDING_FAILED)
        assert len(notices(conductor, NotificationKind.RECORDING_COMPLETED)) == 1
        assert task.last_error is None

    async def test_failed_start_is_retried(self, conductor, task):
        """저장 폴더를 잠시 쓸 수 없었던 경우. 예전에는 방송이 끝날 때까지 시도하지 않았다."""
        FakePipeline.start_errors.append(OSError("폴더 없음"))
        await conductor._start_recording(KEY)
        assert "폴더 없음" in task.last_error

        await conductor._retry_stalled_recording(KEY, task)
        assert task.is_recording
        assert task.last_error is None

    async def test_failure_before_the_recorder_exists_still_counts(self, conductor, task, monkeypatch):
        await conductor._start_recording(KEY)
        await self._break(conductor, seconds=600)
        monkeypatch.setattr(
            conductor._chzzk_engine, "get_stream_url", Mock(side_effect=ValueError("주소 오류"))
        )
        for _ in range(6):
            await conductor._retry_stalled_recording(KEY, task)
        assert task.recording_gave_up, "앞 녹화가 길었다고 계속 다시 시도하면 안 된다."

    async def test_user_can_stop_while_a_retry_is_pending(self, conductor, task, monkeypatch):
        monkeypatch.setattr(Conductor, "_RETRY_DELAY", 0.1)
        await conductor._start_recording(KEY)
        await self._break(conductor, seconds=600)
        retry = asyncio.create_task(conductor._retry_stalled_recording(KEY, task))
        await asyncio.sleep(0.02)

        await conductor.stop_manual_recording(KEY)
        await retry

        assert len(FakePipeline.instances) == 1

    async def test_container_falls_back_when_nothing_was_written(self, conductor, task):
        """고른 형식이 방송과 맞지 않으면 형식을 바꿔서라도 녹화한다."""
        await conductor._start_recording(KEY)
        FakePipeline.instances[-1].size = 0
        await self._break(conductor, seconds=0)
        await conductor._retry_stalled_recording(KEY, task)

        assert FakePipeline.instances[0].kwargs["container"] is None
        assert FakePipeline.instances[1].kwargs["container"] == "ts"

    async def test_manual_restart_gets_fresh_retries(self, conductor, task):
        set_platform(conductor, live())
        task.retry_count = 3
        task.fail_recording("최대 재시도 횟수 초과로 녹화 중단됨")
        task.recording_gave_up = True

        await conductor.start_manual_recording(KEY)
        await self._break(conductor, seconds=1)
        await conductor._retry_stalled_recording(KEY, task)

        assert task.is_recording


@pytest.mark.asyncio
class TestManualStart:
    async def test_failure_is_returned(self, conductor):
        set_platform(conductor, live())
        conductor._channels[KEY].is_live = True
        FakePipeline.start_errors.append(RuntimeError("로그인이 필요합니다"))
        result = await conductor.start_manual_recording(KEY)
        assert "로그인이 필요합니다" in result["error"]

    async def test_recorder_that_dies_at_once_is_a_failure(self, conductor, monkeypatch):
        monkeypatch.setattr(FakePipeline, "initial_bytes", 0)
        set_platform(conductor, live())
        start = asyncio.create_task(conductor.start_manual_recording(KEY))
        await until(lambda: FakePipeline.instances and conductor._channels[KEY].is_recording)
        FakePipeline.instances[0].end(failure="Server returned 403 Forbidden")
        assert "403" in (await start)["error"]

    async def test_offline_channel_does_not_keep_the_error(self, conductor):
        set_platform(conductor, OFFLINE)
        FakePipeline.start_errors.append(RuntimeError("방송 중이 아닙니다"))
        result = await conductor.start_manual_recording(KEY)
        assert "방송 중이 아닙니다" in result["error"]
        assert conductor.get_all_status()[0]["last_error"] is None

    async def test_already_recording(self, conductor):
        set_platform(conductor, live())
        await conductor.start_manual_recording(KEY)
        result = await conductor.start_manual_recording(KEY)
        assert result["error"] == "이미 녹화 중입니다."
        assert result["is_recording"] is True


@pytest.mark.asyncio
class TestStopAll:
    async def test_pending_and_broken_channels_are_included(self, conductor, monkeypatch):
        for number in (2, 3, 4):
            conductor.add_channel(f"ch{number}")
        await conductor._start_recording(KEY)
        await conductor._start_recording("chzzk:ch2")
        FakePipeline.instances[1].end(failure="끊김")
        await until(lambda: conductor._channels["chzzk:ch2"].record_error)
        monkeypatch.setattr(FakePipeline, "prepare_seconds", 30)
        start = asyncio.create_task(conductor._start_recording("chzzk:ch3"))
        await until(lambda: len(FakePipeline.instances) == 3)

        result = await conductor.stop_all_recordings()
        await start

        assert result["stopped_count"] == 2, "녹화 중이거나 준비 중인 채널만 센다."
        assert not any(
            t.is_recording or t.is_starting or t.recording_broke_off
            for t in conductor._channels.values()
        )


@pytest.mark.asyncio
class TestMonitorLoop:
    @pytest.fixture
    def run(self, conductor):
        """감시 루프를 돌리고 테스트가 끝나면 멈춘다."""
        tasks = []

        def start():
            tasks.append(asyncio.create_task(conductor._monitor_channel(KEY)))

        yield start
        conductor._running = False
        for task in tasks:
            task.cancel()

    async def test_failed_check_does_not_end_the_recording(self, conductor, run):
        platform = set_platform(
            conductor, live(), httpx.ConnectError("끊김"), httpx.ConnectError("끊김"), live()
        )
        run()
        await until(lambda: platform.calls >= 5)
        assert len(FakePipeline.instances) == 1
        assert FakePipeline.instances[0].state == RecordingState.RECORDING

    async def test_error_is_shown_without_secrets(self, conductor, run):
        get_settings().nid_ses = "session-secret-value"
        set_platform(conductor, RuntimeError("Illegal header session-secret-value"))
        run()
        await until(lambda: conductor.get_all_status()[0]["last_error"])
        shown = conductor.get_all_status()[0]["last_error"]
        assert shown.startswith("감시 오류:")
        assert "secret" not in shown

    async def test_screen_is_updated_when_something_visible_changes(self, conductor, run):
        """자동 녹화를 끈 채널은 방송이 시작돼도 화면이 갱신되지 않았다."""
        conductor._channels[KEY].auto_record = False
        queue: asyncio.Queue = asyncio.Queue()
        conductor.add_event_queue(queue)
        platform = set_platform(conductor, live(), live(), live(title="새 제목"))
        run()
        await until(lambda: platform.calls >= 6)

        messages = [queue.get_nowait() for _ in range(queue.qsize())]
        assert len(messages) == 2, "바뀐 것이 없으면 보내지 않는다."
        assert '"is_live": true' in messages[0]
        assert "새 제목" in messages[1]

    async def test_interval_change_applies_while_waiting(self, conductor, run):
        get_settings().monitor_interval = 300
        platform = set_platform(conductor, OFFLINE)
        run()
        await until(lambda: platform.calls == 1)
        get_settings().monitor_interval = 0.01
        await until(lambda: platform.calls >= 3, timeout=2)

    async def test_scan_requested_while_busy_is_not_lost(self, conductor, run):
        get_settings().monitor_interval = 300
        platform = set_platform(conductor, OFFLINE)
        conductor.trigger_scan_now(KEY)
        run()
        await until(lambda: platform.calls == 2, timeout=2)

    async def test_monitoring_resumed_mid_broadcast_records_again(self, conductor):
        set_platform(conductor, live())
        conductor._running = False
        await conductor.start()
        await until(lambda: len(FakePipeline.instances) == 1)
        await conductor.stop()

        await conductor.start()
        await until(lambda: len(FakePipeline.instances) == 2)
        await conductor.stop()


@pytest.mark.asyncio
class TestCaptureSpace:
    async def test_monitor_still_sees_the_start(self, conductor, monkeypatch):
        """/capture-space가 먼저 라이브로 표시하면 자동 녹화가 시작되지 않았다."""
        conductor.add_channel("someone", platform=Platform.X_SPACES)
        key = "x_spaces:someone"
        engine = Platforms(live(space_id="1abc", m3u8_url="https://cdn/dynamic.m3u8"))
        monkeypatch.setattr(conductor, "_get_engine", lambda platform: engine)

        result = await conductor.capture_space("someone")

        assert result["captured"] and result["is_live"]
        assert conductor._channels[key].is_live is False
        assert conductor._scan_events[key].is_set()
