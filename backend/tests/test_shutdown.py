"""앱을 끝낼 때 녹화를 마무리하는지 확인한다.

어디에서 종료를 요청하든(트레이, Ctrl+C, 창 닫기, systemd) 녹화가 끝난 뒤에 앱이 끝나야 한다.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import threading
import time
import types
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI

import app.main as main_module
import app.server as server_module
from app.api.events import router as events_router
from app.core.config import get_settings
from app.engine.events import EventBus
from app.services.recorder import RecorderService
from app.services.uploads import UploadService


class _Conductor:
    """녹화를 마무리하는 데 시간이 걸리는 Conductor."""

    def __init__(self) -> None:
        self.events = EventBus()
        self.add_event_queue = self.events.subscribe
        self.remove_event_queue = self.events.unsubscribe
        self.close_event_streams = self.events.close
        self.closing = asyncio.Event()
        self.closed = 0
        self.delay = 0.0
        self.error: Exception | None = None

    def get_all_status(self) -> list:
        return []

    async def close(self) -> None:
        self.closing.set()
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        self.closed += 1


class _VodEngine:
    def __init__(self) -> None:
        self.closed = 0
        self.error: Exception | None = None

    async def shutdown(self) -> None:
        if self.error:
            raise self.error
        self.closed += 1


def _service() -> RecorderService:
    service = RecorderService(conductor=_Conductor(), auth=types.SimpleNamespace())
    service._vod_engine = _VodEngine()
    return service


class TestEventStreams:
    def test_closing_ends_every_subscriber(self):
        bus = EventBus()
        idle, slow = asyncio.Queue(), asyncio.Queue(maxsize=1)
        bus.subscribe(idle)
        bus.subscribe(slow)
        bus.publish("status_update", [])
        idle.get_nowait()

        bus.close()

        assert idle.get_nowait() is None
        assert slow.get_nowait() is None  # 가득 찬 큐에도 반드시 들어가야 한다.

    def test_late_subscriber_ends_at_once(self):
        bus = EventBus()
        bus.close()
        late = asyncio.Queue()
        bus.subscribe(late)
        assert late.get_nowait() is None


@pytest.mark.asyncio
class TestRecorderService:
    async def test_stops_recordings_and_downloads_once(self):
        service = _service()
        service.begin_shutdown()
        await service.shutdown()
        await service.shutdown()
        assert service._conductor.closed == 1
        assert service._vod_engine.closed == 1

    async def test_one_failure_does_not_skip_the_other(self):
        for broken in ("_conductor", "_vod_engine"):
            service = _service()
            getattr(service, broken).error = RuntimeError("고장")
            await service.shutdown()
            assert service._conductor.closed + service._vod_engine.closed == 1


@pytest.mark.asyncio
async def test_uploads_do_not_use_up_the_time_for_recordings(monkeypatch):
    """systemd가 기다려 주는 시간은 정해져 있다. 업로드를 먼저 멈추고 기다리면 녹화가 잘린다."""

    async def slow_to_stop():
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.3)

    recorder, uploads = _service(), UploadService()
    recorder._conductor.delay = 0.3
    uploads._worker = asyncio.create_task(slow_to_stop())
    await asyncio.sleep(0)
    monkeypatch.setattr(main_module, "_recorder_service", recorder)
    monkeypatch.setattr(main_module, "_upload_service", uploads)

    started = time.monotonic()
    await main_module.begin_shutdown()

    assert time.monotonic() - started < 0.5
    assert recorder._conductor.closed == 1
    assert uploads._worker.done()


@pytest.fixture
def service(monkeypatch):
    """`app.main`이 쓰는 서비스를 가짜로 바꾸고, 앱도 이벤트와 느린 요청만 있는 것으로 바꾼다."""
    fake = _service()

    @asynccontextmanager
    async def lifespan(app):
        yield
        await fake.shutdown()

    small_app = FastAPI(lifespan=lifespan)
    small_app.include_router(events_router)

    @small_app.get("/slow")
    async def slow():
        await asyncio.sleep(60)

    monkeypatch.setattr(main_module, "_recorder_service", fake)
    monkeypatch.setattr(main_module, "app", small_app)
    settings = get_settings()
    settings.host, settings.port = "127.0.0.1", 0
    return fake


async def _start(path: str):
    """서버를 띄우고 path에 연결해 둔다."""
    server = server_module.create_server()
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
    await writer.drain()
    return server, serving, reader, writer


@pytest.mark.asyncio
class TestServer:
    async def test_open_dashboard_does_not_hold_up_shutdown(self, service):
        server, serving, reader, writer = await _start("/api/events")
        await reader.readuntil(b"status_update")

        started = time.monotonic()
        server.should_exit = True
        await asyncio.wait_for(serving, timeout=10)
        writer.close()

        assert time.monotonic() - started < 2
        assert service._conductor.closed == 1

    async def test_recording_stops_before_waiting_for_requests(self, service, monkeypatch):
        """창을 닫으면 5초밖에 없다. 느린 요청이 그 시간을 다 쓰면 안 된다."""
        monkeypatch.setattr(server_module, "_REQUEST_GRACE", 1)
        server, serving, _, writer = await _start("/slow")
        await asyncio.sleep(0.2)

        server.should_exit = True
        await asyncio.wait_for(service._conductor.closing.wait(), timeout=0.5)
        assert not serving.done()

        await asyncio.wait_for(serving, timeout=10)
        writer.close()
        assert service._conductor.closed == 1

    async def test_second_ctrl_c_still_waits_for_the_recording(self, service, monkeypatch):
        monkeypatch.setattr(server_module, "_REQUEST_GRACE", 1)
        service._conductor.delay = 1.5
        server, serving, _, writer = await _start("/slow")
        await asyncio.sleep(0.2)

        server.should_exit = True
        await service._conductor.closing.wait()
        server.force_exit = True
        await asyncio.wait_for(serving, timeout=10)
        writer.close()

        assert service._conductor.closed == 1


class TestConsole:
    def test_ctrl_c_is_left_to_uvicorn_in_cli_mode(self):
        stopped = threading.Event()
        handler = server_module._console_event_handler(stopped.set, threading.Event(), False)
        assert handler(server_module._CTRL_C_EVENT) is False
        assert not stopped.is_set()

    def test_ctrl_c_stops_the_desktop_mode(self):
        stopped = threading.Event()
        handler = server_module._console_event_handler(stopped.set, threading.Event(), True)
        assert handler(server_module._CTRL_C_EVENT) is True
        assert stopped.is_set()

    @pytest.mark.parametrize("handle_ctrl_c", [True, False])
    def test_closing_the_window_waits_for_the_cleanup(self, handle_ctrl_c):
        """처리기가 돌아가는 순간 Windows가 프로세스를 끝내므로 정리가 끝날 때까지 붙잡아야 한다."""
        stopped, finished = threading.Event(), threading.Event()
        handler = server_module._console_event_handler(stopped.set, finished, handle_ctrl_c)
        result: list[bool] = []
        window = threading.Thread(target=lambda: result.append(handler(2)), daemon=True)
        window.start()

        assert stopped.wait(timeout=5)
        window.join(timeout=0.2)
        assert not result

        finished.set()
        window.join(timeout=5)
        assert result == [True]


    @pytest.mark.parametrize("ignored", [False, True], ids=["terminal", "nohup"])
    def test_closing_the_terminal_outside_windows(self, monkeypatch, ignored):
        """nohup으로 띄운 앱은 터미널을 닫아도 계속 녹화해야 한다."""
        installed: dict[int, object] = {}
        fake = types.SimpleNamespace(SIGHUP=1, SIGINT=2, SIGTERM=15, SIG_IGN=object())
        fake.getsignal = lambda number: fake.SIG_IGN if ignored and number == fake.SIGHUP else None
        fake.signal = installed.__setitem__
        monkeypatch.setattr(server_module, "signal", fake)
        monkeypatch.setattr(server_module, "sys", types.SimpleNamespace(platform="linux"))
        stopped = threading.Event()

        server_module.watch_console(stopped.set, threading.Event())
        assert list(installed) == ([] if ignored else [fake.SIGHUP])

        server_module.watch_console(stopped.set, threading.Event(), handle_ctrl_c=True)
        assert {fake.SIGINT, fake.SIGTERM} <= set(installed)
        installed[fake.SIGTERM](fake.SIGTERM, None)
        assert stopped.is_set()


class _Icon:
    """pystray.Icon처럼 stop()이 불릴 때까지 run()에서 멈춰 있는 아이콘."""

    current: "_Icon"

    def __init__(self, name, image, title, menu=None) -> None:
        self.menu = menu
        self.visible = False
        self.running = threading.Event()
        self._stopped = threading.Event()
        _Icon.current = self

    def run(self, setup=None) -> None:
        self.running.set()
        threading.Thread(target=setup, args=(self,), daemon=True).start()
        assert self._stopped.wait(timeout=10), "트레이가 끝나지 않았다"

    def stop(self) -> None:
        self._stopped.set()


@pytest.fixture
def launcher(monkeypatch):
    """실행 파일(run.py)을 모듈로 읽고, 화면에 보이는 것은 모두 가짜로 바꾼다."""
    pystray = types.ModuleType("pystray")
    pystray.Icon = _Icon
    pystray.MenuItem = lambda text, action, **_: types.SimpleNamespace(text=text, action=action)
    pystray.Menu = lambda *items: [item for item in items if item is not None]
    pystray.Menu.SEPARATOR = None
    image = types.ModuleType("PIL.Image")
    image.open = image.new = lambda *_: None
    draw = types.ModuleType("PIL.ImageDraw")
    pillow = types.ModuleType("PIL")
    pillow.Image, pillow.ImageDraw = image, draw
    for name, module in (
        ("pystray", pystray), ("PIL", pillow), ("PIL.Image", image), ("PIL.ImageDraw", draw),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    path = Path(__file__).resolve().parent.parent / "run.py"
    spec = importlib.util.spec_from_file_location("rookery_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "webbrowser", types.SimpleNamespace(open=lambda _url: None))
    # 실제로 등록하면 테스트를 Ctrl+C로 멈출 수 없게 된다.
    monkeypatch.setattr(server_module, "watch_console", lambda *_, **__: None)
    return module


def _choose_quit() -> None:
    icon = _Icon.current
    next(item for item in icon.menu if item.text == "종료").action(icon, None)


class _SlowServer:
    """시작하는 데 시간이 걸리는 서버. 포트를 이미 쓰고 있으면 시작하지 못하고 끝난다."""

    def __init__(self, port_free: bool = True) -> None:
        self.state = "starting"
        self.should_exit = False
        self._result = "started" if port_free else "failed"

    @property
    def started(self) -> bool:
        return self.state == "started"

    def run(self) -> None:
        time.sleep(0.3)
        self.state = self._result
        while self.started and not self.should_exit:
            time.sleep(0.01)


class TestDesktop:
    @pytest.mark.parametrize("from_menu", [True, False], ids=["menu", "elsewhere"])
    def test_tray_ends_with_the_app(self, launcher, from_menu):
        """메뉴 밖에서 종료를 요청해도(Ctrl+C, 창 닫기) 트레이가 함께 끝나야 한다."""
        stop_event = threading.Event()
        tray = threading.Thread(target=launcher._run_tray, args=("", stop_event), daemon=True)
        tray.start()
        time.sleep(0.1)

        _choose_quit() if from_menu else stop_event.set()

        tray.join(timeout=5)
        assert not tray.is_alive()
        assert stop_event.is_set()

    def test_quitting_waits_for_the_server_to_finish(self, launcher, monkeypatch):
        class Server:
            started = True
            should_exit = False
            cleaned_up = False

            def run(self):
                while not self.should_exit:
                    time.sleep(0.01)
                time.sleep(0.5)  # 녹화를 마무리하는 시간
                self.cleaned_up = True

        server = Server()
        monkeypatch.setattr(server_module, "create_server", lambda: server)
        threading.Timer(0.3, _choose_quit).start()

        launcher._run_desktop()

        assert server.cleaned_up

    @pytest.mark.parametrize(
        ("port_free", "state"), [(True, "started"), (False, "failed")], ids=["first", "second"]
    )
    def test_browser_waits_for_the_server(self, launcher, monkeypatch, port_free, state):
        """먼저 열면 "연결할 수 없음"이 나온다. 두 번째로 켰을 때도 열어야 켜 둔 화면으로 간다."""
        server = _SlowServer(port_free)
        opened = []

        def open_browser(_url):
            opened.append(server.state)
            _choose_quit()

        monkeypatch.setattr(launcher.webbrowser, "open", open_browser)
        monkeypatch.setattr(server_module, "create_server", lambda: server)

        launcher._run_desktop()

        assert opened == [state]

    def test_browser_stays_closed_when_quitting_during_the_start(self, launcher, monkeypatch):
        opened = []
        monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
        monkeypatch.setattr(server_module, "create_server", _SlowServer)
        threading.Timer(0.1, _choose_quit).start()

        launcher._run_desktop()
        time.sleep(0.3)  # 브라우저를 여는 스레드가 끝날 시간

        assert opened == []


class TestCli:
    @pytest.mark.parametrize(("started", "code"), [(True, None), (False, 3)])
    def test_exit_code_tells_a_failed_start(self, launcher, monkeypatch, started, code):
        def run():
            raise KeyboardInterrupt  # uvicorn은 정리를 마친 뒤 받은 신호를 다시 일으킨다.

        monkeypatch.setattr(
            server_module, "create_server", lambda: types.SimpleNamespace(started=started, run=run)
        )
        if code is None:
            launcher._run_cli()
        else:
            with pytest.raises(SystemExit) as error:
                launcher._run_cli()
            assert error.value.code == code
