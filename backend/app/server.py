"""
Rookery: 서버 실행과 종료

종료 요청은 트레이 메뉴, Ctrl+C, systemd, 콘솔 창 닫기에서 온다. 어디에서 오든 녹화를
마무리한 뒤에 끝나야 파일과 이력이 온전하므로, 서버를 띄우고 끝내는 방법을 여기에 모아 둔다.
"""

from __future__ import annotations

import signal
import socket
import sys
import threading
from typing import Any, Callable, Optional

import uvicorn

from app.core.config import get_settings
from app.core.logger import logger

#: 처리 중인 요청을 기다리는 시간(초). 넘기면 그 요청을 끊는다.
_REQUEST_GRACE = 5


class RookeryServer(uvicorn.Server):
    """종료할 때 녹화부터 마무리하는 서버."""

    async def shutdown(self, sockets: Optional[list[socket.socket]] = None) -> None:
        from app.main import begin_shutdown

        # uvicorn은 남은 요청이 모두 끝나야 종료 정리(lifespan)로 넘어간다. 콘솔 창을 닫으면
        # 주어지는 시간이 5초뿐이라, 요청을 기다리기 전에 녹화부터 마무리하기 시작한다.
        recorder_shutdown = begin_shutdown()
        await super().shutdown(sockets)

        # Ctrl+C를 두 번 누르면 uvicorn이 종료 정리를 건너뛴다. ffmpeg는 콘솔 신호를 받지
        # 않으므로, 여기서 기다리지 않으면 앱만 끝나고 녹화는 뒤에 남아 계속된다.
        if recorder_shutdown is not None:
            await recorder_shutdown


def create_server() -> RookeryServer:
    """설정에 맞춘 서버를 만든다."""
    from app.main import app

    settings = get_settings()
    return RookeryServer(
        uvicorn.Config(
            app,
            host=settings.host,
            port=settings.port,
            reload=False,
            loop="asyncio",
            log_level="info",
            # None이어야 uvicorn이 자기 stderr 핸들러를 달지 않는다.
            # 그래야 app.core.logger가 잡아둔 라우팅이 유지된다.
            log_config=None,
            timeout_graceful_shutdown=_REQUEST_GRACE,
        )
    )


# ── 콘솔 창과 터미널 ─────────────────────────────────────────

_CTRL_C_EVENT = 0
_CTRL_BREAK_EVENT = 1

#: Windows에 등록한 처리기. 참조가 사라지면 Windows가 해제된 함수를 부르게 된다.
_console_handlers: list[Any] = []


def _console_event_handler(
    request_stop: Callable[[], None], finished: threading.Event, handle_ctrl_c: bool
) -> Callable[[int], bool]:
    """콘솔 이벤트를 종료 요청으로 바꾸는 함수를 만든다."""

    def on_event(event: int) -> bool:
        if event in (_CTRL_C_EVENT, _CTRL_BREAK_EVENT):
            if handle_ctrl_c:
                request_stop()
            return handle_ctrl_c

        # 창 닫기. 이 함수가 돌아가는 즉시, 늦어도 5초 뒤에는 Windows가 프로세스를 끝낸다.
        # 녹화를 마무리할 때까지 여기서 기다려야 그 시간을 쓸 수 있다.
        request_stop()
        finished.wait(timeout=10)
        return True

    return on_event


def watch_console(
    request_stop: Callable[[], None], finished: threading.Event, handle_ctrl_c: bool = False
) -> None:
    """콘솔 창이나 터미널을 닫아도 녹화를 마무리하고 끝나게 한다. 메인 스레드에서 부른다.

    Args:
        request_stop: 종료를 요청하는 함수.
        finished: 정리가 끝나면 켜지는 이벤트.
        handle_ctrl_c: Ctrl+C도 여기서 처리할지. 메인 스레드에서 도는 uvicorn은 직접
            처리하지만, 트레이가 메인 스레드를 쓰는 데스크톱 모드에는 받을 곳이 없다.
    """
    if sys.platform != "win32":
        signals = [signal.SIGHUP]
        if handle_ctrl_c:
            signals += [signal.SIGINT, signal.SIGTERM]
        for number in signals:
            # nohup으로 띄우면 무시하도록 되어 있다. 터미널을 닫아도 계속 돌아야 하므로 그대로 둔다.
            if signal.getsignal(number) is not signal.SIG_IGN:
                signal.signal(number, lambda *_: request_stop())
        return

    import ctypes
    from ctypes import wintypes

    handler = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)(
        _console_event_handler(request_stop, finished, handle_ctrl_c)
    )
    if ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True):
        _console_handlers.append(handler)
    else:
        logger.warning("콘솔 창 닫기를 감지할 수 없습니다. 종료는 트레이나 Ctrl+C로 해주세요.")
