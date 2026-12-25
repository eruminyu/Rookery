"""
Rookery: VOD 작업 실행 도구

yt-dlp를 라이브러리로 부르면 워커 스레드 안에서 끝까지 돌고, 라이브와 병합 단계에서는
ffmpeg를 따로 띄워 놓고 기다린다. 어느 쪽도 밖에서 멈추는 방법을 주지 않으므로, 스레드와
하위 프로세스, 동시 실행 자리를 다루는 코드를 여기에 모아 둔다.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from typing import Any, Callable, Optional, TypeVar

from app.core.logger import logger

T = TypeVar("T")

#: 줄을 선 작업이 바뀐 동시 개수를 다시 확인하는 간격(초).
_LIMIT_RECHECK = 3.0


class DownloadSlots:
    """동시 다운로드 자리.

    asyncio.Semaphore는 만든 뒤에 개수를 바꿀 수 없어 설정을 바꿔도 재시작해야 했다.
    여기서는 자리를 내줄 때마다 현재 설정을 읽는다.
    """

    def __init__(self, limit: Callable[[], int]) -> None:
        self._limit = limit
        self._in_use = 0
        self._waiting: deque[asyncio.Future[None]] = deque()

    def locked(self) -> bool:
        """빈자리가 없는지 여부."""
        return self._in_use >= self._limit()

    def _hand_out(self) -> None:
        """빈자리를 먼저 온 순서대로 넘긴다."""
        while self._waiting and not self.locked():
            waiter = self._waiting.popleft()
            if not waiter.done():
                self._in_use += 1
                waiter.set_result(None)

    def _release(self) -> None:
        self._in_use -= 1
        self._hand_out()

    async def __aenter__(self) -> None:
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiting.append(waiter)
        self._hand_out()
        try:
            while not waiter.done():
                await asyncio.wait([waiter], timeout=_LIMIT_RECHECK)
                self._hand_out()
        except asyncio.CancelledError:
            # 자리를 넘겨받은 순간에 취소되면 돌려줘야 한다. 그러지 않으면 자리가 영영 줄어든다.
            if not waiter.cancel():
                self._release()
            raise

    async def __aexit__(self, *_exc: object) -> None:
        self._release()


class ProcessGroup:
    """작업 하나가 띄운 하위 프로세스들.

    취소 요청은 이벤트 루프에서, 프로세스 시작은 워커 스레드에서 일어난다. 멈춘 뒤에
    새로 뜬 프로세스도 바로 끝내야 취소가 새어 나가지 않는다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._processes: list[Any] = []
        self._stopped = False

    def add(self, process: Any) -> None:
        with self._lock:
            self._processes.append(process)
            stopped = self._stopped
        if stopped:
            self._kill(process)

    def kill_all(self) -> None:
        with self._lock:
            self._stopped = True
            processes = list(self._processes)
        for process in processes:
            self._kill(process)

    @staticmethod
    def _kill(process: Any) -> None:
        try:
            process.kill()
        except OSError:
            # 이미 끝난 프로세스다.
            pass


_worker = threading.local()


def _track_ytdlp_processes() -> None:
    """yt-dlp가 띄우는 프로세스를 지금 돌고 있는 작업에 등록하게 한다.

    yt-dlp는 ffmpeg가 끝날 때까지 진행률 콜백을 부르지 않는다. 라이브를 받거나 큰 파일을
    합치는 동안 취소하려면 ffmpeg를 직접 끝내는 수밖에 없다.
    """
    from yt_dlp.utils import Popen

    original_init = Popen.__init__

    def tracked_init(self: Any, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        group: Optional[ProcessGroup] = getattr(_worker, "processes", None)
        if group is not None:
            group.add(self)

    Popen.__init__ = tracked_init


try:
    _track_ytdlp_processes()
except Exception as e:
    logger.error(f"❌ yt-dlp 하위 프로세스 추적 패치 적용 실패: {e}")


async def run_in_worker(func: Callable[[], T], processes: Optional[ProcessGroup] = None) -> T:
    """func를 데몬 스레드에서 실행하고 결과를 기다린다.

    asyncio.to_thread의 스레드가 남아 있으면 파이썬이 종료되지 않는다. 응답 없는 서버를
    기다리는 yt-dlp 하나 때문에 앱이 몇 분씩 남지 않도록 데몬 스레드를 쓴다.
    """
    loop = asyncio.get_running_loop()
    finished: asyncio.Future[None] = loop.create_future()
    outcome: dict[str, Any] = {}

    def notify() -> None:
        if not finished.done():
            finished.set_result(None)

    def work() -> None:
        _worker.processes = processes
        try:
            outcome["result"] = func()
        except BaseException as e:
            outcome["error"] = e
        try:
            loop.call_soon_threadsafe(notify)
        except RuntimeError:
            # 앱이 먼저 끝나 이벤트 루프가 닫혔다. 결과를 받을 쪽이 없다.
            pass

    thread = threading.Thread(target=work, name="vod-worker", daemon=True)
    thread.start()
    await finished
    # 예외는 yt-dlp가 쓰던 파일까지 붙들고 있다. 스레드나 future에 남아 있으면 취소한 쪽이
    # 그 파일을 지우지 못하므로(Windows), 스레드를 끝내고 예외는 따로 꺼내 던진다.
    thread.join()
    if "error" in outcome:
        raise outcome.pop("error")
    return outcome["result"]
