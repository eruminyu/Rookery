"""
Rookery: Google Drive 업로드

끝난 녹화와 VOD를 Google Drive에 하나씩 올린다.

업로드 때문에 녹화가 멈추면 안 된다. 녹화 쪽에서 부르는 함수는 enqueue() 하나뿐이고,
이 함수는 기다리지도 예외를 던지지도 않는다. 나머지는 모두 별도의 작업에서 일어난다.

올릴 파일은 두 곳에서 온다.
    - 녹화나 다운로드가 끝나는 순간 (enqueue)
    - 저장 폴더를 훑어서 (앱을 켤 때와 하루에 한 번). 이미 쌓여 있던 파일과, 앱이 갑자기 꺼져
      완료 지점을 지나지 못한 파일을 찾는다.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import stat
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional, TypeVar

from app.core.config import get_settings
from app.core.logger import logger
from app.core.rclone import FailureKind, Rclone, RcloneError, RcloneMissing, RemoteFile
from app.core.rclone_install import install_rclone
from app.services.drive_account import ACCOUNT_REMOTE, DriveAccount, account_config, can_log_in
from app.services.notifications import NotificationKind, NotificationService
from app.store.db import get_database
from app.store.repositories import UploadRepository, UploadState

_T = TypeVar("_T")

_GB = 10**9
_HOUR = 3600.0
_DAY = 86400.0

VIDEO_SUFFIXES = {".ts", ".mp4", ".mkv"}

#: 완료 신호 없이 찾은 파일은 마지막으로 바뀐 뒤 이만큼(초) 지나야 다 쓴 것으로 본다.
_SETTLE_SECONDS = 15 * 60
#: 연결 문제로 실패했을 때 같은 파일을 다시 시도하기까지 기다리는 시간(초).
#: 다 쓰면 그 파일은 하루 뒤로 미루고 다음 파일로 넘어간다.
_RETRY_DELAYS = (60, 300, 1800, 1800)
#: 저장 폴더가 보이지 않을 때 다시 확인하는 간격(초).
_OFFLINE_RECHECK = 600
#: 예상하지 못한 오류나 밖에서 끝낸 전송 뒤에 쉬는 시간(초).
_PAUSE_AFTER_ERROR = 60.0
#: Drive에 남은 용량이 이보다 적으면 미리 알린다.
_LOW_SPACE_BYTES = 200 * _GB
#: 하루 한 번 하는 일(폴더 훑기, 요약 알림)을 하는 시각.
_DAILY_HOUR = 9
#: 앱을 끝낼 때 전송이 멈추기를 기다리는 최대 시간(초).
_STOP_TIMEOUT = 5.0

_PAUSED_KEY = "upload_paused"

#: 휴지통과 NAS가 만드는 폴더. 점으로 시작하는 폴더는 이름과 관계없이 건너뛴다.
_SKIPPED_FOLDERS = {
    "$RECYCLE.BIN", "System Volume Information", "#recycle", "@Recycle", "@eaDir", "lost+found",
}
#: 받다 만 VOD가 남기는 파일의 이름. yt-dlp는 영상과 음성을 따로 받는 동안 이름 뒤에 포맷 번호를
#: 붙이고(`제목 [Youtube-ID].f137.mp4`), 합치는 동안에는 `.temp`를 붙인다.
_INTERMEDIATE_NAME = re.compile(r"(\.f\d{2,}(-\w+)*|\]\.f[\w-]+|\.temp)$")


@dataclass
class _Current:
    """지금 다루는 파일."""

    id: int
    path: str
    size: int
    #: 보내는 중인지. 아니면 Drive에 이미 있는지 확인하는 중이다.
    sending: bool = False
    sent: int = 0
    speed: float = 0.0


def _make_client(remote: str) -> Rclone:
    command = [get_settings().resolve_rclone_path()]
    return Rclone(command, remote) if remote else Rclone(command, ACCOUNT_REMOTE, account_config())


class UploadService:
    """업로드 대기열과 그것을 처리하는 작업 하나."""

    def __init__(
        self,
        notifier: Optional[NotificationService] = None,
        repo: Optional[UploadRepository] = None,
        make_client: Callable[[str], Rclone] = _make_client,
    ) -> None:
        self._notifier = notifier
        self._repo = repo or UploadRepository()
        self._make_client = make_client
        self._active_files: Callable[[], Iterable[str]] = list
        #: 앱에서 로그인한 Google 계정.
        self.account = DriveAccount(self._switch_account)
        #: 연결을 확인하는 동안과 계정을 바꾸는 동안 잠근다.
        self._connecting = asyncio.Lock()

        self._wake = asyncio.Event()
        self._worker: Optional[asyncio.Task[None]] = None
        self._handling: Optional[asyncio.Task[None]] = None
        self._shutdown_task: Optional[asyncio.Task[None]] = None
        self._current: Optional[_Current] = None

        self._paused = False
        #: 사람이 고칠 때까지 멈춘 이유.
        self._blocked: Optional[str] = None
        #: 이 시각까지는 아무 파일도 올리지 않는다.
        self._hold_until = 0.0
        self._hold_reason: Optional[str] = None
        #: 다음에 폴더를 훑을 시각. 0이면 바로 훑는다.
        self._daily_at = 0.0

        #: 쓸 수 있는지 확인을 마친 rclone.
        self._client: Optional[Rclone] = None
        #: Drive에 있는 파일들. 폴더를 훑을 때마다 새로 받는다.
        self._drive_files: Optional[list[RemoteFile]] = None
        self._free_bytes: Optional[int] = None
        self._space_checked_at = 0.0
        self._low_space = False
        self._failure_noticed_at = 0.0

    # ── 녹화 쪽에서 부르는 함수 ─────────────────────────

    def enqueue(self, path: str) -> None:
        """다 쓴 파일을 대기열에 넣는다. 기다리지 않으며 예외를 던지지 않는다.

        녹화를 마무리하는 도중에 불린다. 여기서 실패해도 녹화 이력과 알림은 남아야 하고,
        놓친 파일은 폴더를 훑을 때 다시 찾는다.
        """
        try:
            if not get_settings().upload_enabled:
                return
            if os.path.splitext(path)[1].lower() not in VIDEO_SUFFIXES:
                return
            path = os.path.abspath(path)
            info = os.stat(path)
            if info.st_size and self._repo.add([(path, info.st_size, info.st_mtime_ns)]):
                logger.info(f"[업로드] 대기열에 추가: {os.path.basename(path)}")
                self._wake.set()
        except Exception as e:
            logger.error(f"[업로드] 대기열에 넣지 못했습니다: {path}: {e}")

    # ── 시작과 종료 ─────────────────────────────────────

    def start(self, active_files: Callable[[], Iterable[str]]) -> None:
        """올리기 시작한다.

        Args:
            active_files: 지금 녹화하거나 받고 있는 파일들을 돌려주는 함수.
        """
        self._active_files = active_files
        self._paused = get_database().get_meta(_PAUSED_KEY) == "1"
        self._worker = asyncio.create_task(self._run())

    def begin_shutdown(self) -> asyncio.Task[None]:
        """보내던 것을 멈추기 시작하고 그 작업을 돌려준다. 여러 번 불러도 한 번만 멈춘다."""
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.create_task(self._shut_down())
        return self._shutdown_task

    async def shutdown(self) -> None:
        """보내던 것을 멈추고 rclone을 끝낸다. 그 파일은 다음에 켤 때 다시 올린다."""
        await self.begin_shutdown()

    async def _shut_down(self) -> None:
        self.account.cancel_login()
        if self._worker is None:
            return
        self._worker.cancel()
        _, running = await asyncio.wait({self._worker}, timeout=_STOP_TIMEOUT)
        if running:
            logger.error("[업로드] 전송이 제때 멈추지 않았습니다.")

    # ── 조작 ────────────────────────────────────────────

    def pause(self) -> None:
        """올리기를 멈춘다. 앱을 다시 켜도 멈춘 채로 있는다."""
        self._paused = True
        get_database().set_meta(_PAUSED_KEY, "1")
        self._cancel_current()

    def resume(self) -> None:
        """멈춘 업로드를 다시 시작한다. 문제가 있었으면 처음부터 다시 확인한다."""
        self._paused = False
        get_database().set_meta(_PAUSED_KEY, "0")
        self._start_over()

    def settings_changed(self) -> None:
        """바뀐 설정을 적용한다. 보내던 파일은 껐을 때만 멈춘다."""
        if not get_settings().upload_enabled:
            self._cancel_current()
        self._start_over()

    def retry(self, upload_id: int) -> bool:
        """실패한 파일을 바로 다시 시도한다. 실패한 파일이 아니면 False."""
        if not self._repo.retry(upload_id):
            return False
        self._hold_until, self._hold_reason = 0.0, None
        self._wake.set()
        return True

    async def check_remote(self, remote: str) -> None:
        """이 Drive에 올릴 수 있는지 로그인까지 확인한다. 올릴 수 없으면 이유를 담아 실패한다.

        Args:
            remote: 사용자가 rclone에 직접 등록한 이름. 비어 있으면 앱에서 로그인한 계정을 확인한다.
        """
        async with self._connecting:
            self._free_bytes = await (await self._connect(remote)).free_bytes()

    async def scan(self) -> int:
        """저장 폴더를 훑어 처음 보는 파일을 대기열에 넣고, 넣은 개수를 돌려준다."""
        busy = tuple(os.path.splitext(os.path.abspath(path))[0] for path in self._active_files())
        written_before = time.time() - _SETTLE_SECONDS
        found = await _in_thread(
            lambda cancelled: _find_videos(_storage_folders(), busy, written_before, cancelled)
        )
        added = self._repo.add(found)
        if added:
            logger.info(f"[업로드] 저장 폴더에서 올릴 파일 {added}개를 찾았습니다.")
            self._wake.set()
        return added

    async def _switch_account(self, apply: Callable[[], None]) -> None:
        """보내던 파일을 멈추고 나서 로그인 정보를 바꾼다.

        rclone은 도는 도중에 새로 받은 토큰을 설정 파일에 적는다. 멈추지 않고 바꾸면 새 계정의
        설정에 앞 계정의 토큰이 들어갈 수 있다.
        """
        async with self._connecting:
            self._client = None
            if self._handling is not None:
                self._handling.cancel()
                await asyncio.wait({self._handling})
            apply()
        self._start_over()

    def _cancel_current(self) -> None:
        if self._handling is not None:
            self._handling.cancel()

    def _start_over(self) -> None:
        self._blocked = None
        self._hold_until, self._hold_reason = 0.0, None
        self._client = None
        self._drive_files = None
        self._space_checked_at = 0.0
        self._wake.set()

    # ── 상태 ────────────────────────────────────────────

    def get_status(self) -> dict:
        """화면에 보여줄 상태."""
        settings = get_settings()
        now = time.time()
        message, resume_at = None, None
        if not settings.upload_enabled:
            state = "off"
        elif self._paused:
            state = "paused"
        elif self._blocked:
            state, message = "blocked", self._blocked
        elif self._current is not None:
            state = "uploading" if self._current.sending else "checking"
        elif now < self._hold_until:
            state, message, resume_at = "waiting", self._hold_reason, self._hold_until
        else:
            state = "idle"

        current = None
        if self._current is not None:
            remaining = max(0, self._current.size - self._current.sent)
            current = {
                "id": self._current.id,
                "name": os.path.basename(self._current.path),
                "path": self._current.path,
                "size_bytes": self._current.size,
                "sent_bytes": self._current.sent,
                "speed_bytes": self._current.speed,
                "eta_seconds": remaining / self._current.speed if self._current.speed else None,
            }
        return {
            "state": state,
            "message": message,
            "resume_at": _iso(resume_at),
            "current": current,
            "sent_24h_bytes": sum(sent for _, sent in self._repo.transfers_since(now - _DAY))
            + (self._current.sent if self._current and self._current.sending else 0),
            "limit_24h_bytes": settings.upload_daily_limit_gb * _GB or None,
            "drive_free_bytes": self._free_bytes,
            "totals": self._repo.totals(),
        }

    def list_files(self, state: UploadState, limit: int) -> list[dict]:
        """화면에 보여줄 파일 목록."""
        return [
            {
                "id": row["id"],
                "name": os.path.basename(row["path"]),
                "path": row["path"],
                "size_bytes": row["size"],
                "state": row["state"],
                "attempts": row["attempts"],
                "next_attempt_at": _iso(row["next_attempt_at"]),
                "last_error": row["last_error"],
                "verified_at": _iso(row["verified_at"]),
            }
            for row in self._repo.list_by_state(state, limit)
        ]

    # ── 작업 ────────────────────────────────────────────

    async def _run(self) -> None:
        # 멈추는 도중에 다른 오류가 나면 취소 신호가 그 오류에 묻히므로 직접 확인한다.
        while not asyncio.current_task().cancelling():
            try:
                delay = await self._step()
            except Exception as e:
                # 여기서 끝나면 앱을 다시 켤 때까지 아무것도 올라가지 않는다.
                logger.error(f"[업로드] 처리 중 오류: {e}", exc_info=True)
                delay = _PAUSE_AFTER_ERROR
            if delay > 0:
                self._wake.clear()
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), timeout=min(delay, _HOUR))

    async def _step(self) -> float:
        """할 일을 하나 하고, 다음 일까지 기다릴 시간(초)을 돌려준다."""
        if not get_settings().upload_enabled:
            self._daily_at = 0.0  # 다시 켜면 그동안 쌓인 파일부터 찾는다.
            return _HOUR

        now = time.time()
        if now >= self._daily_at:
            first = not self._daily_at
            self._daily_at = _next_daily_time(now)
            self._drive_files = None
            # 여기서는 보내는 파일이 없다. 전송 중으로 남은 것은 앱이 갑자기 꺼졌던 흔적이다.
            if interrupted := self._repo.recover(now):
                logger.info(f"[업로드] 끝맺지 못한 전송 {interrupted}개를 대기열에 되돌렸습니다.")
            await self.scan()
            if not first:
                self._send_summary(now)
            return 0

        if self._paused or self._blocked:
            return self._daily_at - now
        if now < self._hold_until:
            return min(self._hold_until, self._daily_at) - now

        row = self._repo.next_due(now)
        if row is None:
            next_attempt_at = self._repo.next_attempt_at()
            return min(next_attempt_at or self._daily_at, self._daily_at) - now
        await self._handle(row)
        return 0

    async def _handle(self, row: dict) -> None:
        """파일 하나를 처리하고 결과를 남긴다."""
        self._repo.mark_uploading(row["id"])
        self._current = _Current(id=row["id"], path=row["path"], size=row["size"])
        # 앱을 끝내지 않고 이 파일만 멈출 수 있도록 따로 띄운다.
        self._handling = asyncio.create_task(self._upload(row))
        try:
            await self._handling
        except asyncio.CancelledError:
            self._repo.put_back(row["id"])
            if asyncio.current_task().cancelling():
                raise
        except RcloneError as e:
            self._fail(row, e)
        except Exception:
            self._repo.put_back(row["id"], time.time() + _PAUSE_AFTER_ERROR)
            raise
        finally:
            self._handling = self._current = None

    async def _upload(self, row: dict) -> None:
        if not await self._still_same(row):
            return

        if self._client is None:
            async with self._connecting:
                self._client = await self._connect(get_settings().upload_remote)
        client = self._client
        remote = await self._find_copy(client, row)
        result = "이미 Drive에 있음"
        if remote is None:
            target = _drive_path(row["path"])
            if not await self._send(client, row, target):
                return
            remote = await client.find(target)
            if remote is None or remote.size != row["size"] or not remote.id or not remote.md5:
                raise RcloneError(FailureKind.NETWORK, "올린 파일을 Drive에서 확인하지 못했습니다.")
            result = "완료"

        # 읽는 동안 원본이 바뀌었으면 Drive의 파일은 지금 원본의 사본이 아니다.
        if not await self._still_same(row):
            return
        if self._repo.mark_done(row["id"], remote.id, remote.md5, time.time()):
            logger.info(f"[업로드] {result}: {os.path.basename(row['path'])} → {remote.path}")

    async def _still_same(self, row: dict) -> bool:
        """대기열에 넣을 때의 파일이 그대로 있는지 확인한다. 아니면 대기열을 고치고 False."""
        path = row["path"]
        try:
            info = await asyncio.to_thread(os.stat, path)
        except (FileNotFoundError, NotADirectoryError):
            if await asyncio.to_thread(_has_files, _folder_of(path)):
                self._repo.delete(row["id"])
                logger.info(f"[업로드] 파일이 없어져 대기열에서 뺐습니다: {os.path.basename(path)}")
                return False
            info = None
        except OSError as e:
            logger.warning(f"[업로드] 파일을 확인할 수 없습니다: {e}")
            info = None

        if info is None:
            # NAS가 빠지면 모든 파일이 없어진 것처럼 보인다. 대기열은 그대로 두고 기다린다.
            self._repo.put_back(row["id"], time.time() + _OFFLINE_RECHECK)
            return False
        if (info.st_size, info.st_mtime_ns) != (row["size"], row["mtime_ns"]):
            # 아직 쓰는 중일 수 있으므로 바뀌지 않을 때까지 기다렸다가 올린다.
            self._repo.add(
                [(path, info.st_size, info.st_mtime_ns)],
                next_attempt_at=info.st_mtime + _SETTLE_SECONDS,
            )
            return False
        return True

    async def _connect(self, remote: str) -> Rclone:
        """Drive에 연결한다. 쓸 수 있는 rclone이 없으면 내려받는다."""
        if not remote and not self.account.connected:
            raise RcloneError(
                FailureKind.BLOCKED,
                "Google 계정이 연결되어 있지 않습니다. 설정 → 업로드에서 로그인해 주세요."
                if can_log_in()
                else "올릴 Google Drive를 정하지 않았습니다. 설정 → 업로드에 rclone에 등록한 Drive 이름을 적어 주세요.",
            )
        try:
            return await self._checked_client(remote)
        except RcloneMissing:
            if get_settings().rclone_path:
                raise  # 사용자가 골라 둔 프로그램을 두고 다른 것을 쓰지 않는다.
        await install_rclone()
        return await self._checked_client(remote)

    async def _checked_client(self, remote: str) -> Rclone:
        try:
            client = self._make_client(remote)
        except FileNotFoundError as e:
            raise RcloneMissing(str(e)) from e
        await client.check()
        return client

    async def _find_copy(self, client: Rclone, row: dict) -> Optional[RemoteFile]:
        """Drive에 이미 있는 같은 파일을 찾는다. 사용자가 옮기거나 이름을 바꿨어도 찾는다."""
        if self._drive_files is None:
            self._drive_files = await client.list_files()
        same_size = [file for file in self._drive_files if file.size == row["size"] and file.md5]
        if not same_size:
            return None  # 대부분 여기서 끝난다. 수십 GB를 읽어 MD5를 계산할 필요가 없다.
        try:
            md5 = await _in_thread(lambda cancelled: _md5_of(row["path"], cancelled))
        except OSError as e:
            raise RcloneError(
                FailureKind.FILE, f"파일을 읽을 수 없습니다: {e.strerror or e}"
            ) from e
        return next((file for file in same_size if file.md5 == md5), None)

    async def _send(self, client: Rclone, row: dict, target: str) -> bool:
        """파일을 보낸다. 하루 한도 때문에 지금 보낼 수 없으면 대기열을 멈추고 False."""
        settings = get_settings()
        budget = None
        if limit := settings.upload_daily_limit_gb * _GB:
            if row["size"] > limit:
                raise RcloneError(FailureKind.FILE, "파일이 하루 업로드 한도보다 큽니다.")
            used, room_at = self._window(row["size"], limit)
            if room_at:
                self._hold(room_at, "하루 업로드 한도에 도달했습니다.")
                self._repo.put_back(row["id"])
                return False
            budget = limit - used
        await self._check_space(client)

        current = self._current
        transfer_id = self._repo.begin_transfer(time.time())

        def on_progress(sent: int, speed: float) -> None:
            current.sent, current.speed = sent, speed
            # 갑자기 꺼져도 보낸 만큼은 한도에 넣어야 한다.
            self._repo.update_transfer(transfer_id, sent)

        logger.info(f"[업로드] 시작: {os.path.basename(row['path'])} ({_size(row['size'])})")
        current.sending = True
        try:
            await client.upload(
                Path(row["path"]), target,
                on_progress=on_progress, max_bytes=budget, max_speed=settings.upload_max_speed,
            )
        finally:
            self._repo.update_transfer(transfer_id, current.sent, time.time())
            current.sending = False
        return True

    def _window(self, size: int, limit: int) -> tuple[int, Optional[float]]:
        """지난 24시간 동안 보낸 용량과, size만큼 더 보낼 수 있게 되는 시각(지금이면 None)."""
        transfers = self._repo.transfers_since(time.time() - _DAY)
        used = left = sum(sent for _, sent in transfers)
        room_at = None
        for ended_at, sent in transfers:
            if left + size <= limit:
                break
            left -= sent
            room_at = ended_at + _DAY
        return used, room_at

    async def _check_space(self, client: Rclone) -> None:
        """Drive에 남은 용량을 한 시간에 한 번 확인하고, 부족해지면 한 번 알린다."""
        if time.time() - self._space_checked_at < _HOUR:
            return
        self._free_bytes = await client.free_bytes()
        self._space_checked_at = time.time()
        low = self._free_bytes is not None and self._free_bytes < _LOW_SPACE_BYTES
        if low and not self._low_space:
            waiting = self._repo.totals()
            self._notify(
                NotificationKind.UPLOAD_FAILED,
                title="⚠️ Google Drive 여유 공간 부족",
                description=f"남은 공간이 **{_size(self._free_bytes)}**입니다. "
                "가득 차면 업로드가 멈춥니다.",
                color="yellow",
                fields={"올릴 파일": _describe(waiting["pending"], waiting["retry"])},
            )
        self._low_space = low

    # ── 실패 ────────────────────────────────────────────

    def _fail(self, row: dict, error: RcloneError) -> None:
        """실패의 종류에 맞춰 언제 다시 올릴지 정한다."""
        now = time.time()
        name = os.path.basename(row["path"])
        # 다 올라갔는데 확인만 못 했을 수 있다. 다시 올리기 전에 Drive의 목록부터 새로 본다.
        self._drive_files = None

        if error.kind is FailureKind.STOPPED:
            # systemd는 앱보다 rclone을 먼저 멈춘다. 곧바로 다시 띄우면 종료를 방해한다.
            self._repo.put_back(row["id"])
            self._hold(now + _PAUSE_AFTER_ERROR, str(error))
            return
        if error.kind is FailureKind.DAILY_LIMIT:
            # 언제 풀리는지 Google이 알려주지 않는다. 막혀 있으면 보내기 전에 거절되므로 자주 물어도 된다.
            self._repo.put_back(row["id"])
            self._hold(now + _HOUR, str(error))
            logger.warning(f"[업로드] {error}")
            return
        if error.kind is FailureKind.BLOCKED:
            self._repo.put_back(row["id"])
            self._blocked = str(error)
            logger.error(f"[업로드] 정지: {error}")
            waiting = self._repo.totals()
            self._notify(
                NotificationKind.UPLOAD_FAILED,
                title="⛔ Drive 업로드 정지",
                description=str(error),
                color="red",
                fields={"올릴 파일": _describe(waiting["pending"], waiting["retry"])},
            )
            return

        logger.warning(f"[업로드] 실패 ({row['attempts'] + 1}번째): {name}: {error}")
        if error.kind is FailureKind.NETWORK and row["attempts"] < len(_RETRY_DELAYS):
            # 연결 문제면 다음 파일도 실패한다. 이 파일이 될 때까지 함께 기다린다.
            retry_at = now + _RETRY_DELAYS[row["attempts"]]
            self._hold(retry_at, str(error))
        else:
            retry_at = now + _DAY
            self._notify_failure(name, str(error))
        self._repo.mark_failed(row["id"], str(error), retry_at)

    def _hold(self, until: float, reason: str) -> None:
        self._hold_until, self._hold_reason = until, reason

    # ── 알림 ────────────────────────────────────────────

    def _notify(self, kind: NotificationKind, **message) -> None:
        if self._notifier is not None:
            self._notifier.notify(kind, **message)

    def _notify_failure(self, name: str, reason: str) -> None:
        """파일 하나를 올리지 못했다고 알린다. 같은 이유로 줄줄이 실패할 수 있어 하루에 한 번만 한다."""
        now = time.time()
        if now - self._failure_noticed_at < _DAY:
            return
        self._failure_noticed_at = now
        self._notify(
            NotificationKind.UPLOAD_FAILED,
            title="⚠️ Drive 업로드 실패",
            description=f"파일: **{name}**\n하루 뒤에 다시 시도합니다.",
            color="yellow",
            fields={"이유": reason},
        )

    def _send_summary(self, now: float) -> None:
        """지난 하루의 결과를 알린다. 올린 것도 실패한 것도 없으면 보내지 않는다."""
        done = self._repo.count_verified(now - _DAY)
        totals = self._repo.totals()
        failed = totals["retry"]["count"]
        if not done and not failed:
            return
        sent = sum(size for _, size in self._repo.transfers_since(now - _DAY))
        self._notify(
            NotificationKind.UPLOAD_SUMMARY,
            title="☁️ Drive 업로드 요약",
            description=f"지난 하루 동안 **{done}개** 완료 (보낸 용량 {_size(sent)})",
            color="yellow" if failed else "blue",
            fields={
                "남은 파일": _describe(totals["pending"]),
                **({"실패한 파일": _describe(totals["retry"])} if failed else {}),
            },
        )


# ── 저장 폴더 ────────────────────────────────────────────


def _storage_folders() -> list[Path]:
    """설정된 저장 폴더들. 첫 번째는 언제나 기본 저장 폴더다."""
    settings = get_settings()
    names = [settings.download_dir]
    if settings.split_download_dirs:
        names += [settings.vod_chzzk_dir, settings.vod_external_dir]
    folders: list[Path] = []
    for name in filter(None, names):
        folder = Path(os.path.abspath(name))
        if not any(folder.is_relative_to(known) for known in folders):
            folders.append(folder)
    return folders


def _folder_of(path: str) -> Path:
    """이 파일이 들어 있는 저장 폴더."""
    file = Path(path)
    return next((f for f in _storage_folders() if file.is_relative_to(f)), file.parent)


def _drive_path(path: str) -> str:
    """Drive에서의 위치. 기본 저장 폴더 안의 구조를 그대로 따른다.

    다른 폴더에 저장한 파일은 그 폴더의 이름을 앞에 붙여 섞이지 않게 한다.
    """
    file, folder = Path(path), _folder_of(path)
    relative = file.relative_to(folder).as_posix()
    return relative if folder == _storage_folders()[0] or not folder.name else f"{folder.name}/{relative}"


def _has_files(folder: Path) -> bool:
    """폴더를 읽을 수 있고 비어 있지 않은지. NAS가 빠지면 빈 폴더만 남는다."""
    try:
        with os.scandir(folder) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def _is_junction(path: str) -> bool:
    """Windows의 정션인지. os.path.isjunction은 Python 3.12부터 있어 직접 확인한다."""
    try:
        tag = getattr(os.lstat(path), "st_reparse_tag", 0)
    except OSError:
        return False
    return bool(tag) and tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def _find_videos(
    folders: list[Path], busy: tuple[str, ...], written_before: float, cancelled: threading.Event
) -> list[tuple[str, int, int]]:
    """폴더들에서 다 쓴 동영상을 찾아 (경로, 크기, 수정 시각)으로 돌려준다."""
    found: list[tuple[str, int, int]] = []
    for folder in folders:
        if not _has_files(folder):
            logger.warning(f"[업로드] 저장 폴더가 비어 있거나 읽을 수 없어 건너뜁니다: {folder}")
            continue
        for parent, subfolders, names in os.walk(folder):
            if cancelled.is_set():
                return []
            subfolders[:] = [
                name for name in subfolders
                if name[0] != "." and name not in _SKIPPED_FOLDERS
                # 심볼릭 링크는 os.walk가 건너뛰지만 Windows의 정션은 따라간다.
                and not _is_junction(os.path.join(parent, name))
            ]
            for name in names:
                stem, suffix = os.path.splitext(name)
                if suffix.lower() not in VIDEO_SUFFIXES or name[0] == ".":
                    continue
                if ".part" in name or ".ytdl" in name or _INTERMEDIATE_NAME.search(stem):
                    continue
                path = os.path.join(parent, name)
                if path.startswith(busy):
                    continue
                try:
                    path.encode()  # UTF-8이 아닌 이름은 저장소에 넣을 수 없다.
                    info = os.lstat(path)
                except (OSError, UnicodeEncodeError) as e:
                    logger.warning(f"[업로드] 파일을 확인할 수 없어 건너뜁니다: {e!r}")
                    continue
                # 링크는 저장 폴더 밖의 파일을 가리킬 수 있어 따라가지 않는다.
                if stat.S_ISREG(info.st_mode) and info.st_size and info.st_mtime < written_before:
                    found.append((path, info.st_size, info.st_mtime_ns))
    return found


# ── 도우미 ───────────────────────────────────────────────


async def _in_thread(work: Callable[[threading.Event], _T]) -> _T:
    """오래 걸리는 파일 작업을 스레드에서 한다. 기다리다 취소되면 스레드에도 멈추라고 알린다.

    알리지 않으면 앱을 끝낼 때 파이썬이 그 스레드가 끝나기를 기다린다.
    """
    cancelled = threading.Event()
    try:
        return await asyncio.to_thread(work, cancelled)
    finally:
        cancelled.set()


def _md5_of(path: str, cancelled: threading.Event) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as file:
        while not cancelled.is_set() and (block := file.read(4 * 1024 * 1024)):
            digest.update(block)
    return digest.hexdigest()


def _next_daily_time(now: float) -> float:
    today = datetime.fromtimestamp(now).replace(hour=_DAILY_HOUR, minute=0, second=0, microsecond=0)
    return (today if today.timestamp() > now else today + timedelta(days=1)).timestamp()


def _iso(timestamp: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(timestamp).isoformat() if timestamp else None


def _size(size: int) -> str:
    if size >= 1000 * _GB:
        return f"{size / _GB / 1000:.2f} TB"
    return f"{size / _GB:.1f} GB" if size >= _GB else f"{size / 10**6:.0f} MB"


def _describe(*totals: dict[str, int]) -> str:
    return f"{sum(t['count'] for t in totals)}개 ({_size(sum(t['bytes'] for t in totals))})"
