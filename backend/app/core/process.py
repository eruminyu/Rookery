"""
Rookery: 하위 프로세스 제어

yt-dlp는 자기 밑에 또 다른 프로세스(압축을 푼 본체, ffmpeg)를 띄운다. 맨 위 하나만
끝내면 나머지가 남아 계속 녹화하므로, 띄우고 끝내는 방법을 한곳에 모아 둔다.
"""

from __future__ import annotations

import asyncio
import asyncio.subprocess
import os
import signal
import subprocess
import sys
from typing import Any, Optional

from app.core.logger import logger

_IS_WINDOWS = sys.platform == "win32"

#: 녹화기를 띄울 때 함께 넘기는 옵션.
#: 터미널의 Ctrl+C가 녹화기에도 바로 전달되면 앱이 마무리하기 전에 녹화가 끊긴다.
#: 별도 그룹으로 띄워 종료 순서를 앱이 정하게 하고, POSIX에서는 그 그룹째로 끝낸다.
SPAWN_OPTIONS: dict[str, Any] = (
    {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    if _IS_WINDOWS
    else {"start_new_session": True}
)

#: 콘솔 창 닫기나 로그오프로 끝난 프로그램의 종료 코드 (Windows의 STATUS_CONTROL_C_EXIT).
#: 이 신호는 별도 그룹에도 전달되어 녹화기가 앱보다 먼저 끝난다. 사용자가 앱을 끈 것이므로
#: 녹화가 끊긴 것으로 다루지 않는다.
CONSOLE_CLOSED = 0xC000013A


async def drain(stream: Optional[asyncio.StreamReader], keep: int = 4000) -> str:
    """파이프를 끝까지 비우고 마지막 keep 바이트만 돌려준다.

    읽지 않고 두면 파이프가 가득 차는 순간 상대 프로세스가 출력에서 멈춘다.
    ffmpeg는 그 상태로 녹화를 멈추고 종료 요청에도 답하지 못한다.
    """
    if stream is None:
        return ""
    tail = b""
    try:
        while chunk := await stream.read(65536):
            tail = (tail + chunk)[-keep:]
    except OSError:
        # 프로세스가 강제로 끝나면 파이프가 오류로 닫힌다. 그때까지 읽은 것으로 충분하다.
        pass
    return tail.decode(errors="replace").strip()


async def run_captured(*cmd: str, timeout: float) -> tuple[int, str, str]:
    """프로그램을 실행하고 (종료 코드, 출력, 오류 출력)을 돌려준다.

    시간을 넘기거나 중간에 취소되면 자식까지 끝낸다. 그러지 않으면 기다리던 쪽만
    사라지고 yt-dlp는 뒤에서 계속 돈다.

    Raises:
        asyncio.TimeoutError: 제한 시간 안에 끝나지 않은 경우.
    """
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **SPAWN_OPTIONS,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        await kill_tree(proc)
        raise
    return proc.returncode or 0, stdout.decode(errors="replace"), stderr.decode(errors="replace")


async def kill_tree(proc: asyncio.subprocess.Process) -> None:
    """프로세스를 자식까지 포함해 강제로 끝낸다."""
    if proc.returncode is None and _IS_WINDOWS:
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/T", "/F", "/PID", str(proc.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        except OSError as e:
            logger.warning(f"하위 프로세스까지 끝내지 못했습니다 (pid={proc.pid}): {e}")
    elif not _IS_WINDOWS:
        # 부모가 먼저 끝났어도 같은 그룹의 자식은 남아 있을 수 있다.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass


async def stop_tree(proc: asyncio.subprocess.Process, timeout: float = 10.0) -> None:
    """yt-dlp에 정상 종료를 요청하고, 시간 안에 끝나지 않으면 자식까지 강제로 끝낸다.

    yt-dlp는 SIGINT를 받아야 ffmpeg에 종료를 부탁하고 파일을 닫는다. SIGTERM을 보내면
    혼자 죽어서 ffmpeg만 남는다. Windows에는 이에 해당하는 신호가 없어 바로 강제
    종료하는데, yt-dlp가 라이브를 MPEG-TS로 저장하므로 파일은 그대로 재생된다.
    """
    if proc.returncode is not None:
        return
    if not _IS_WINDOWS:
        try:
            os.killpg(proc.pid, signal.SIGINT)
            await asyncio.wait_for(proc.wait(), timeout=timeout)
            return
        except ProcessLookupError:
            return
        except asyncio.TimeoutError:
            logger.warning(f"yt-dlp가 응답하지 않아 강제 종료합니다 (pid={proc.pid}).")
    await kill_tree(proc)
