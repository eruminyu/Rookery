"""Google Drive 업로드 대기열 테스트.

Drive와 시계만 가짜로 바꾸고 파일, 저장소, 설정은 실제 것을 쓴다.

지켜야 하는 것:
    - 업로드에 무슨 일이 생겨도 녹화는 그대로 끝난다.
    - 올라간 것을 확인하지 못한 파일을 완료로 치지 않는다.
    - 24시간 동안 보낸 용량이 한도를 넘지 않는다.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.config import get_settings
from app.core.rclone import FailureKind, RcloneError, RcloneMissing, RemoteFile
from app.services import uploads
from app.services.drive_account import LoginError, account_config
from app.services.notifications import NotificationKind
from app.services.uploads import UploadService
from app.store.repositories import UploadRepository, UploadState

MINUTE, HOUR, DAY = 60, 3600, 86400


class FakeDrive:
    """rclone을 거쳐 보이는 Google Drive."""

    def __init__(self) -> None:
        self.files: dict[str, RemoteFile] = {}
        self.uploads: list[str] = []
        self.budgets: list[int | None] = []
        #: 다음 업로드들이 낼 오류. (보낸 바이트, 오류)
        self.errors: list[tuple[int, Exception]] = []
        self.check_error: Exception | None = None
        self.list_error: Exception | None = None
        self.free = 10**13
        #: 걸어 두면 절반을 보낸 뒤 여기서 기다린다.
        self.gate: asyncio.Event | None = None
        self.sending = asyncio.Event()
        self.at_once = self.most_at_once = 0
        #: 연결한 저장소의 이름.
        self.connected: list[str] = []

    def make_client(self, remote: str) -> "FakeDrive":
        self.connected.append(remote)
        return self

    def put(self, path: str, content: bytes) -> RemoteFile:
        md5 = hashlib.md5(content).hexdigest()
        self.files[path] = RemoteFile(f"id-{len(self.files) + 1}", path, len(content), md5)
        return self.files[path]

    async def check(self) -> None:
        if self.check_error:
            raise self.check_error

    async def free_bytes(self) -> int:
        return self.free

    async def list_files(self) -> list[RemoteFile]:
        if self.list_error:
            raise self.list_error
        return list(self.files.values())

    async def find(self, path: str) -> RemoteFile | None:
        return self.files.get(path)

    async def upload(self, source: Path, path: str, *, on_progress, max_bytes, max_speed) -> None:
        self.budgets.append(max_bytes)
        self.at_once += 1
        self.most_at_once = max(self.most_at_once, self.at_once)
        try:
            content = source.read_bytes()
            if self.errors:
                sent, error = self.errors.pop(0)
                on_progress(sent, 1.0)
                raise error
            on_progress(len(content) // 2, 10.0)
            self.sending.set()
            if self.gate:
                await self.gate.wait()
            await asyncio.sleep(0)
            on_progress(len(content), 10.0)
            if path in self.files:
                raise RcloneError(FailureKind.FILE, "내용이 다른 파일이 있어 덮어쓰지 않았습니다.")
            self.put(path, content)
            self.uploads.append(path)
        finally:
            self.at_once -= 1


class Clock:
    """직접 움직이는 시계. 테스트가 만든 파일을 다 쓴 것으로 보도록 한 시간 뒤에서 시작한다."""

    def __init__(self) -> None:
        self.now = time.time() + HOUR

    def time(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(uploads, "time", clock)
    return clock


@pytest.fixture
def drive() -> FakeDrive:
    return FakeDrive()


def register_app(monkeypatch, registered: bool) -> None:
    """Google에 등록해 앱에서 로그인할 수 있는 버전인지 정한다."""
    value = "test" if registered else ""
    monkeypatch.setattr("app.services.drive_account._registered_app", lambda: (value, value))


@pytest.fixture
def folder(tmp_path) -> Path:
    """업로드를 켠 저장 폴더. 비어 있으면 NAS가 빠진 것으로 보므로 다른 파일을 하나 둔다."""
    settings = get_settings()
    folder = tmp_path / "녹화"
    folder.mkdir()
    (folder / "채팅.jsonl").write_text("{}")
    settings.download_dir = str(folder)
    settings.split_download_dirs = False
    settings.upload_enabled = True
    settings.upload_remote = "gdrive:"
    settings.upload_daily_limit_gb = 700
    settings.upload_max_speed = 0
    return folder


@pytest.fixture
def service(folder, drive, clock) -> UploadService:
    return UploadService(notifier=Mock(), make_client=drive.make_client)


def write(path: Path, content: bytes = b"video", age: float = 0) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if age:
        written = time.time() - age
        os.utime(path, (written, written))
    return str(path)


async def work(service: UploadService) -> float:
    """지금 할 수 있는 일을 모두 하고, 다음 일까지 남은 시간(초)을 돌려준다."""
    for _ in range(100):
        if delay := await service._step():
            return delay
    raise AssertionError("쉬지 않고 같은 일을 되풀이합니다.")


def rows(state: UploadState | None = None) -> list[dict]:
    states = [state] if state else list(UploadState)
    return [row for s in states for row in UploadRepository().list_by_state(s, 1000)]


def names(state: UploadState) -> list[str]:
    return [os.path.basename(row["path"]) for row in rows(state)]


def notices(service: UploadService, kind=NotificationKind.UPLOAD_FAILED) -> list[dict]:
    calls = service._notifier.notify.call_args_list
    return [call.kwargs for call in calls if call.args[0] is kind]


def network_error() -> RcloneError:
    return RcloneError(FailureKind.NETWORK, "Google Drive에 연결하지 못했습니다.")


@pytest.mark.asyncio
class TestQueue:
    async def test_does_nothing_while_off(self, service, folder, drive):
        get_settings().upload_enabled = False
        service.enqueue(write(folder / "a.ts"))
        await work(service)
        assert rows() == []
        assert drive.connected == []
        assert service.get_status()["state"] == "off"

    async def test_uploads_a_finished_file(self, service, folder, drive):
        service.enqueue(write(folder / "채널" / "a.ts", b"hello"))
        await work(service)

        [row] = rows(UploadState.DONE)
        remote = drive.files["채널/a.ts"]
        assert (row["drive_id"], row["md5"]) == (remote.id, hashlib.md5(b"hello").hexdigest())
        assert row["verified_at"]

    async def test_takes_only_videos_that_exist(self, service, folder):
        service.enqueue(write(folder / "chat.jsonl"))
        service.enqueue(write(folder / "space.m4a"))
        service.enqueue(write(folder / "empty.ts", b""))
        service.enqueue(str(folder / "없음.ts"))
        assert rows() == []

    async def test_oldest_first_and_never_two_at_once(self, service, folder, drive):
        for name, age in (("b", 200), ("a", 300), ("c", 100)):
            service.enqueue(write(folder / f"{name}.mp4", name.encode(), age))
        service.start(list)
        await asyncio.wait_for(_until(lambda: len(drive.uploads) == 3), timeout=5)
        await service.shutdown()
        assert drive.uploads == ["a.mp4", "b.mp4", "c.mp4"]
        assert drive.most_at_once == 1

    async def test_keeps_other_folders_apart(self, service, folder, drive, tmp_path):
        settings = get_settings()
        settings.split_download_dirs = True
        settings.vod_chzzk_dir = str(folder / "vods")
        settings.vod_external_dir = str(tmp_path / "youtube")
        write(folder / "vods" / "a.mp4", b"1", DAY)
        write(tmp_path / "youtube" / "채널" / "b.mp4", b"22", HOUR)
        await work(service)
        assert drive.uploads == ["vods/a.mp4", "youtube/채널/b.mp4"]


@pytest.mark.asyncio
class TestScan:
    async def test_finds_only_finished_videos(self, service, folder, clock):
        for name in ("a.ts", "b.MP4", "c.mkv", "제목 [Youtube-id].mp4", "ver.f1.mp4"):
            write(folder / name)
        for name in (
            "chat.jsonl", ".hidden.mp4", ".trash/x.mp4", "$RECYCLE.BIN/x.mp4", "@eaDir/x.mp4",
            "x.mp4.part", "x.part.mp4", "x.mp4.ytdl", "x.temp.mp4",
            "제목 [Youtube-id].f137.mp4", "제목 [Youtube-id].f140-drc.mp4", "제목 [x].fhls-720p.mp4",
            "채널/live.ts", "채널/live.f137.mp4",
        ):
            write(folder / name)
        write(folder / "empty.ts", b"")
        recent = write(folder / "recent.ts")
        os.utime(recent, (clock.now - 10 * MINUTE,) * 2)

        service._active_files = lambda: [str(folder / "채널" / "live.mp4")]
        assert await service.scan() == 5
        assert sorted(names(UploadState.PENDING)) == sorted(
            ["a.ts", "b.MP4", "c.mkv", "제목 [Youtube-id].mp4", "ver.f1.mp4"]
        )
        assert await service.scan() == 0

    async def test_does_not_follow_links(self, service, folder, tmp_path):
        secret = write(tmp_path / "밖" / "secret.mp4")
        if sys.platform == "win32":  # 심볼릭 링크와 달리 정션은 관리자 권한 없이 만들 수 있다.
            import _winapi

            _winapi.CreateJunction(str(tmp_path / "밖"), str(folder / "links"))
        else:
            os.symlink(secret, folder / "link.mp4")
            os.symlink(tmp_path / "밖", folder / "links")
        assert await service.scan() == 0

    async def test_repeats_every_morning(self, service, folder, drive, clock):
        write(folder / "a.ts", b"1", DAY)
        delay = await work(service)
        assert datetime.fromtimestamp(clock.now + delay).strftime("%H:%M") == "09:00"

        write(folder / "b.ts", b"22", DAY)
        assert await work(service) == delay
        clock.now += delay
        await work(service)
        assert drive.uploads == ["a.ts", "b.ts"]

    async def test_missing_storage_does_not_empty_the_queue(self, service, folder, drive, clock):
        """NAS가 빠지면 모든 파일이 지워진 것처럼 보인다."""
        service.enqueue(write(folder / "a.ts"))
        folder.rename(folder.parent / "빠진 NAS")
        assert await work(service) == pytest.approx(10 * MINUTE)
        assert names(UploadState.PENDING) == ["a.ts"]

        folder.mkdir()  # 연결할 자리만 남아 있어도 마찬가지다.
        clock.now += 10 * MINUTE
        assert await work(service) == pytest.approx(10 * MINUTE)
        assert names(UploadState.PENDING) == ["a.ts"]

        folder.rmdir()
        (folder.parent / "빠진 NAS").rename(folder)
        clock.now += 10 * MINUTE
        await work(service)
        assert drive.uploads == ["a.ts"]

    async def test_forgets_a_file_the_user_deleted(self, service, folder, drive):
        path = write(folder / "채널" / "a.ts")
        service.enqueue(path)
        os.remove(path)
        await work(service)
        assert rows() == []
        assert drive.connected == []


@pytest.mark.asyncio
class TestNoFalseCompletion:
    async def test_waits_until_a_changed_file_settles(self, service, folder, drive, clock):
        path = folder / "a.ts"
        service.enqueue(write(path, b"half"))
        write(path, b"whole file")
        os.utime(path, (clock.now, clock.now))

        assert await work(service) == pytest.approx(15 * MINUTE, abs=1)
        assert drive.uploads == []
        clock.now += 15 * MINUTE + 1
        await work(service)
        assert drive.files["a.ts"].size == len(b"whole file")

    async def test_file_that_changed_while_it_was_sent(self, service, folder, drive, clock):
        path = folder / "a.ts"
        service.enqueue(write(path, b"before"))
        drive.gate = asyncio.Event()
        step = asyncio.create_task(work(service))
        await drive.sending.wait()
        write(path, b"changed")
        os.utime(path, (clock.now, clock.now))
        drive.gate.set()
        await step
        assert rows(UploadState.DONE) == []

        # 먼저 올라간 것은 지우지도 덮어쓰지도 않고, 사용자에게 알린다.
        clock.now += 15 * MINUTE + 1
        await work(service)
        assert names(UploadState.RETRY) == ["a.ts"]
        assert drive.files["a.ts"].size == len(b"before")
        assert len(notices(service)) == 1

    async def test_upload_that_cannot_be_confirmed(self, service, folder, drive, clock, monkeypatch):
        service.enqueue(write(folder / "a.ts"))

        async def nothing(path):
            return None

        monkeypatch.setattr(drive, "find", nothing)
        await work(service)
        assert rows(UploadState.DONE) == []

        # 실제로는 올라가 있었으므로 다시 보내지 않고 목록에서 찾아낸다.
        clock.now += MINUTE
        await work(service)
        assert names(UploadState.DONE) == ["a.ts"]
        assert drive.uploads == ["a.ts"]

    async def test_same_size_is_not_enough(self, service, folder, drive):
        drive.put("다른 영상.ts", b"video")
        service.enqueue(write(folder / "a.ts", b"VIDEO"))
        await work(service)
        assert drive.uploads == ["a.ts"]

    async def test_finds_a_file_the_user_moved_on_drive(self, service, folder, drive, clock):
        moved = drive.put("정리함/2026/새 이름.ts", b"video")
        service.enqueue(write(folder / "a.ts", b"video"))
        await work(service)
        assert drive.uploads == []
        assert rows(UploadState.DONE)[0]["drive_id"] == moved.id

        # 올린 뒤에 옮겨도, 심지어 Drive에서 지워도 다시 올리지 않는다.
        drive.files.clear()
        clock.now += DAY
        await work(service)
        assert drive.uploads == []

    async def test_failed_listing_is_not_an_empty_drive(self, service, folder, drive):
        drive.put("정리함/a.ts", b"video")
        drive.list_error = network_error()
        service.enqueue(write(folder / "a.ts", b"video"))
        await work(service)
        assert drive.uploads == []
        assert rows(UploadState.RETRY)[0]["attempts"] == 1

    async def test_sudden_power_loss(self, service, folder, drive, clock):
        """전송 중에 앱이 죽으면 '전송 중' 기록만 남는다."""
        path = write(folder / "a.ts", b"video")
        service.enqueue(path)
        repo = UploadRepository()
        repo.mark_uploading(rows()[0]["id"])
        transfer = repo.begin_transfer(clock.now - HOUR)
        repo.update_transfer(transfer, 300)

        restarted = UploadService(notifier=Mock(), make_client=drive.make_client)
        await work(restarted)
        assert names(UploadState.DONE) == ["a.ts"]
        assert drive.uploads == ["a.ts"]
        assert restarted.get_status()["sent_24h_bytes"] == 300 + len(b"video")


@pytest.mark.asyncio
class TestDailyLimit:
    @pytest.fixture(autouse=True)
    def small_limit(self, folder, monkeypatch):
        monkeypatch.setattr(uploads, "_GB", 1)
        get_settings().upload_daily_limit_gb = 100

    async def test_never_goes_over_in_any_24_hours(self, service, folder, drive, clock):
        for i in range(8):
            write(folder / f"{i}.ts", bytes([i]) * 40, DAY - i)

        start = clock.now
        sent: list[float] = []
        while len(drive.uploads) < 8:
            delay = await work(service)
            sent += [clock.now] * (len(drive.uploads) - len(sent))
            assert sum(40 for at in sent if at > clock.now - DAY) <= 100
            clock.now += min(delay, HOUR)
        # 하루에 두 개(80)씩만 보낼 수 있으므로 여덟 개는 사흘이 지나야 끝난다.
        assert clock.now - start == pytest.approx(3 * DAY, abs=2 * HOUR)

    async def test_failed_transfers_count(self, service, folder, drive, clock):
        drive.errors = [(70, network_error())]
        service.enqueue(write(folder / "a.ts", b"x" * 40))
        await work(service)
        clock.now += MINUTE
        assert await work(service) == pytest.approx(min(DAY - MINUTE, service._daily_at - clock.now))
        assert drive.uploads == []
        status = service.get_status()
        assert status["state"] == "waiting"
        assert status["sent_24h_bytes"] == 70

    async def test_rclone_gets_only_what_is_left(self, service, folder, drive):
        """rclone은 연결이 끊기면 파일을 처음부터 다시 보내기도 해서 직접 막아야 한다."""
        for name in ("a", "b"):
            service.enqueue(write(folder / f"{name}.ts", name.encode() * 40))
        await work(service)
        assert drive.budgets == [100, 60]

    async def test_no_limit(self, service, folder, drive):
        get_settings().upload_daily_limit_gb = 0
        for name in ("a", "b", "c"):
            service.enqueue(write(folder / f"{name}.ts", name.encode() * 90))
        await work(service)
        assert drive.budgets == [None] * 3

    async def test_file_larger_than_the_limit_does_not_block_the_rest(self, service, folder, drive):
        service.enqueue(write(folder / "huge.ts", b"x" * 101, HOUR))
        service.enqueue(write(folder / "a.ts", b"x" * 10))
        await work(service)
        assert drive.uploads == ["a.ts"]
        assert "한도보다 큽니다" in rows(UploadState.RETRY)[0]["last_error"]

    async def test_google_says_stop(self, service, folder, drive, clock):
        drive.errors = [(0, RcloneError(FailureKind.DAILY_LIMIT, "Google의 하루 업로드 한도"))]
        service.enqueue(write(folder / "a.ts", b"x"))
        assert await work(service) == pytest.approx(HOUR)
        assert rows(UploadState.PENDING)[0]["attempts"] == 0
        clock.now += HOUR
        await work(service)
        assert drive.uploads == ["a.ts"]


@pytest.mark.asyncio
class TestFailures:
    async def test_network_trouble_holds_the_queue_then_moves_on(self, service, folder, drive, clock):
        drive.errors = [(0, network_error())] * 6
        service.enqueue(write(folder / "a.ts", b"1", HOUR))
        service.enqueue(write(folder / "b.ts", b"2"))

        for minutes in (1, 5, 30, 30):
            assert await work(service) == pytest.approx(minutes * MINUTE)
            assert service.get_status()["state"] == "waiting"
            clock.now += minutes * MINUTE
        assert notices(service) == []

        # 다섯 번째부터는 이 파일을 하루 뒤로 미루고 다음 파일로 넘어간다.
        assert await work(service) == pytest.approx(MINUTE)
        failed = {os.path.basename(row["path"]): row for row in rows(UploadState.RETRY)}
        assert failed["a.ts"]["next_attempt_at"] == pytest.approx(clock.now + DAY)
        assert failed["b.ts"]["attempts"] == 1
        assert len(notices(service)) == 1

        clock.now += MINUTE
        await work(service)
        assert drive.uploads == ["b.ts"]
        clock.now += DAY
        await work(service)
        assert drive.uploads == ["b.ts", "a.ts"]

    async def test_one_bad_file_does_not_hold_the_queue(self, service, folder, drive, clock):
        drive.errors = [(0, RcloneError(FailureKind.FILE, "덮어쓰지 않았습니다."))] * 2
        for name, age in (("a", 300), ("b", 200), ("c", 100)):
            service.enqueue(write(folder / f"{name}.ts", name.encode(), age))
        await work(service)
        assert drive.uploads == ["c.ts"]
        assert names(UploadState.RETRY) == ["a.ts", "b.ts"]
        assert len(notices(service)) == 1  # 줄줄이 실패해도 알림은 하루에 한 번이다.

        assert service.retry(rows(UploadState.RETRY)[0]["id"])
        await work(service)
        assert drive.uploads == ["c.ts", "a.ts"]
        assert not service.retry(rows(UploadState.DONE)[0]["id"])

    async def test_stops_until_someone_fixes_it(self, service, folder, drive, clock):
        drive.check_error = RcloneError(FailureKind.BLOCKED, "Google 로그인이 만료되었습니다.")
        service.enqueue(write(folder / "a.ts"))
        await work(service)
        clock.now += DAY
        await work(service)

        status = service.get_status()
        assert (status["state"], status["message"]) == ("blocked", "Google 로그인이 만료되었습니다.")
        assert len(notices(service)) == 1
        assert rows(UploadState.PENDING)[0]["attempts"] == 0

        drive.check_error = None
        service.resume()
        await work(service)
        assert drive.uploads == ["a.ts"]


    async def test_ended_by_systemd_is_not_a_failure(self, service, folder, drive):
        drive.errors = [(0, RcloneError(FailureKind.STOPPED, "업로드가 중단되었습니다."))]
        service.enqueue(write(folder / "a.ts"))
        assert await work(service) == pytest.approx(MINUTE)
        assert rows(UploadState.PENDING)[0]["attempts"] == 0

    async def test_warns_once_before_drive_is_full(self, service, folder, drive, clock):
        drive.free = 150 * 10**9
        for name in ("a", "b"):
            service.enqueue(write(folder / f"{name}.ts", name.encode()))
            await work(service)
            clock.now += HOUR
        [notice] = notices(service)
        assert "150.0 GB" in notice["description"]
        assert len(drive.uploads) == 2

    async def test_survives_an_unexpected_error(self, folder, drive, monkeypatch):
        monkeypatch.setattr(uploads, "_PAUSE_AFTER_ERROR", 0.01)
        service = UploadService(make_client=drive.make_client)
        drive.errors = [(0, RuntimeError("예상하지 못한 오류"))]
        service.enqueue(write(folder / "a.ts"))
        service.start(list)
        await asyncio.wait_for(_until(lambda: drive.uploads), timeout=5)
        await service.shutdown()


@pytest.mark.asyncio
class TestControls:
    async def test_pause_stops_the_file_and_outlives_a_restart(self, service, folder, drive):
        service.enqueue(write(folder / "a.ts"))
        drive.gate = asyncio.Event()
        service.start(list)
        await drive.sending.wait()
        assert service.get_status()["state"] == "uploading"

        service.pause()
        await _until(lambda: drive.at_once == 0)
        await _until(lambda: names(UploadState.PENDING) == ["a.ts"])
        assert service.get_status()["state"] == "paused"
        await service.shutdown()

        restarted = UploadService(make_client=drive.make_client)
        restarted.start(list)
        await asyncio.sleep(0.05)
        assert restarted.get_status()["state"] == "paused"
        assert drive.uploads == []

        drive.gate.set()
        restarted.resume()
        await asyncio.wait_for(_until(lambda: drive.uploads), timeout=5)
        await restarted.shutdown()

    async def test_turning_off_stops_the_file(self, service, folder, drive):
        service.enqueue(write(folder / "a.ts"))
        drive.gate = asyncio.Event()
        service.start(list)
        await drive.sending.wait()

        get_settings().upload_enabled = False
        service.settings_changed()
        await _until(lambda: drive.at_once == 0)

        # 다시 켜면 꺼져 있던 동안 끝난 녹화까지 찾아서 올린다.
        write(folder / "b.ts", b"22", HOUR)
        service.enqueue(str(folder / "b.ts"))
        drive.gate.set()
        get_settings().upload_enabled = True
        service.settings_changed()
        await asyncio.wait_for(_until(lambda: len(drive.uploads) == 2), timeout=5)
        await service.shutdown()

    async def test_changed_drive_is_used_from_the_next_file(self, service, folder, drive):
        service.enqueue(write(folder / "a.ts", b"1"))
        await work(service)
        get_settings().upload_remote = "work:"
        service.settings_changed()
        service.enqueue(write(folder / "b.ts", b"22"))
        await work(service)
        assert drive.connected == ["gdrive:", "work:"]

    async def test_shutdown_puts_the_file_back(self, service, folder, drive):
        service.enqueue(write(folder / "a.ts"))
        drive.gate = asyncio.Event()
        service.start(list)
        await drive.sending.wait()

        await asyncio.wait_for(service.shutdown(), timeout=1)
        assert drive.at_once == 0
        assert names(UploadState.PENDING) == ["a.ts"]
        await service.shutdown()

        # 종료하는 동안 끝난 녹화도 다음에 올릴 수 있도록 받아 둔다.
        service.enqueue(write(folder / "b.ts"))
        assert names(UploadState.PENDING) == ["a.ts", "b.ts"]

    async def test_shutdown_does_not_wait_for_a_stuck_transfer(self, service, folder, drive, monkeypatch):
        monkeypatch.setattr(uploads, "_STOP_TIMEOUT", 0.1)

        async def stuck(*args, **kwargs):
            try:
                drive.sending.set()
                await asyncio.sleep(60)
            finally:
                await asyncio.sleep(0.5)

        monkeypatch.setattr(drive, "upload", stuck)
        service.enqueue(write(folder / "a.ts"))
        service.start(list)
        await drive.sending.wait()
        started = time.monotonic()
        await service.shutdown()
        assert time.monotonic() - started < 0.4
        await asyncio.wait({service._worker})

    async def test_shutdown_without_a_start(self, service):
        await service.shutdown()

    async def test_stopping_ends_file_work_too(self):
        """스레드가 남으면 수십 GB를 다 읽을 때까지 앱이 끝나지 않는다."""
        started, ended = threading.Event(), threading.Event()

        def read_forever(cancelled: threading.Event) -> None:
            started.set()
            cancelled.wait(10)
            ended.set()

        reading = asyncio.create_task(uploads._in_thread(read_forever))
        await asyncio.to_thread(started.wait, 5)
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading
        assert await asyncio.to_thread(ended.wait, 1)


@pytest.mark.asyncio
class TestAccount:
    """앱에서 로그인한 Google 계정으로 올린다. 직접 등록한 이름을 적지 않았을 때다."""

    @pytest.fixture(autouse=True)
    def no_remote(self, folder):
        get_settings().upload_remote = ""

    @staticmethod
    async def log_in(service: UploadService, email: str = "me@example.com") -> None:
        await service._switch_account(lambda: setattr(service.account, "_email", email))

    @pytest.mark.parametrize("registered, advice", [(True, "로그인해"), (False, "rclone에 등록한")])
    async def test_waits_for_a_login(self, service, folder, drive, monkeypatch, registered, advice):
        register_app(monkeypatch, registered)
        service.enqueue(write(folder / "a.ts"))
        await work(service)
        status = service.get_status()
        assert status["state"] == "blocked"
        assert advice in status["message"]
        assert drive.connected == []

        await self.log_in(service)
        await work(service)
        assert drive.uploads == ["a.ts"]
        assert drive.connected == [""]

    async def test_stops_the_transfer_before_changing_the_account(self, service, folder, drive):
        """도는 rclone은 앞 계정의 토큰을 설정 파일에 다시 적을 수 있다."""
        await self.log_in(service)
        service.enqueue(write(folder / "a.ts"))
        service.start(list)
        drive.gate = asyncio.Event()
        await asyncio.wait_for(drive.sending.wait(), timeout=5)
        running = []

        def change() -> None:
            running.append(drive.at_once)
            drive.gate = None

        await asyncio.wait_for(service._switch_account(change), timeout=5)
        await asyncio.wait_for(_until(lambda: rows(UploadState.DONE)), timeout=5)
        await service.shutdown()
        assert running == [0]
        assert drive.uploads == ["a.ts"]
        assert drive.connected == ["", ""]  # 바꾼 계정으로 다시 연결했다.

    async def test_shutdown_ends_a_waiting_login(self, service):
        service.account.cancel_login = Mock()
        await service.shutdown()
        service.account.cancel_login.assert_called_once()


@pytest.mark.asyncio
class TestProgram:
    """rclone이 없거나 오래됐으면 내려받아 쓴다."""

    @pytest.mark.parametrize("problem", [FileNotFoundError("없음"), RcloneMissing("오래되었습니다")])
    async def test_downloads_what_is_missing(self, service, folder, drive, monkeypatch, problem):
        connect, ready = drive.make_client, []

        def make_client(remote: str) -> FakeDrive:
            if not ready:
                raise problem
            return connect(remote)

        service._make_client = make_client
        install = AsyncMock(side_effect=lambda: ready.append(True))
        monkeypatch.setattr(uploads, "install_rclone", install)
        service.enqueue(write(folder / "a.ts"))
        service.enqueue(write(folder / "b.ts", b"2"))
        await work(service)
        assert len(drive.uploads) == 2
        install.assert_awaited_once()

    async def test_failed_download_is_tried_again_later(self, service, folder, monkeypatch):
        service._make_client = Mock(side_effect=FileNotFoundError("없음"))
        error = RcloneError(FailureKind.NETWORK, "rclone을 내려받지 못했습니다.")
        monkeypatch.setattr(uploads, "install_rclone", AsyncMock(side_effect=error))
        service.enqueue(write(folder / "a.ts"))
        assert await work(service) == pytest.approx(MINUTE)
        assert service.get_status()["message"] == "rclone을 내려받지 못했습니다."

    async def test_does_not_replace_the_one_the_user_chose(self, service, folder, drive, monkeypatch):
        get_settings().rclone_path = "C:/tools/rclone.exe"
        drive.check_error = RcloneMissing("rclone이 오래되었습니다(v1.61.1).")
        service.enqueue(write(folder / "a.ts"))
        await work(service)
        uploads.install_rclone.assert_not_awaited()
        assert "v1.61.1" in service.get_status()["message"]


@pytest.mark.asyncio
class TestReports:
    async def test_daily_summary_only_when_something_happened(self, service, folder, drive, clock):
        kind = NotificationKind.UPLOAD_SUMMARY
        clock.now += await work(service)
        clock.now += await work(service)
        assert notices(service, kind) == []

        clock.now += MINUTE
        service.enqueue(write(folder / "a.ts", b"x" * 2_000_000))
        clock.now += await work(service)
        await work(service)
        [summary] = notices(service, kind)
        assert "**1개** 완료 (보낸 용량 2 MB)" in summary["description"]
        assert summary["fields"] == {"남은 파일": "0개 (0 MB)"}

    async def test_status_while_sending(self, service, folder, drive):
        service.enqueue(write(folder / "a.ts", b"x" * 100))
        service.enqueue(write(folder / "b.ts", b"y" * 50))
        drive.gate = asyncio.Event()
        step = asyncio.create_task(work(service))
        await drive.sending.wait()

        status = service.get_status()
        assert status["state"] == "uploading"
        assert status["current"]["name"] == "a.ts"
        assert (status["current"]["sent_bytes"], status["current"]["eta_seconds"]) == (50, 5.0)
        assert status["sent_24h_bytes"] == 50
        assert status["limit_24h_bytes"] == 700 * 10**9
        assert status["totals"]["pending"] == {"count": 1, "bytes": 50}

        drive.gate.set()
        await step
        status = service.get_status()
        assert (status["state"], status["current"]) == ("idle", None)
        assert status["sent_24h_bytes"] == 150
        assert [f["name"] for f in service.list_files(UploadState.DONE, 10)] == ["b.ts", "a.ts"]


class TestApi:
    @pytest.fixture
    def api(self, client, drive, tmp_path):
        """업로드를 끈 채로 시작한 앱. 저장 폴더에 영상이 하나 있다."""
        import app.main as main_module

        main_module.get_upload_service()._make_client = drive.make_client
        write(tmp_path / "recordings" / "a.ts", age=HOUR)
        return client

    @staticmethod
    def _wait_for(api, state: str) -> dict:
        deadline = time.monotonic() + 5
        while (status := api.get("/api/uploads").json())["state"] != state:
            assert time.monotonic() < deadline, status
            time.sleep(0.01)
        return status

    def test_turning_it_on_uploads_what_is_already_there(self, api, drive, tmp_path):
        assert api.get("/api/uploads").json()["state"] == "off"
        assert api.post("/api/uploads/scan").status_code == 409

        response = api.put("/api/settings/upload", json={
            "upload_enabled": True, "upload_remote": " gdrive: ", "upload_daily_limit_gb": 500,
        })
        assert response.status_code == 200
        deadline = time.monotonic() + 5
        while not (done := api.get("/api/uploads/files", params={"state": "done"}).json()):
            assert time.monotonic() < deadline
            time.sleep(0.01)

        assert [file["name"] for file in done] == ["a.ts"]
        assert drive.uploads == ["a.ts"]
        assert self._wait_for(api, "idle")["limit_24h_bytes"] == 500 * 10**9
        settings = api.get("/api/settings").json()
        assert (settings["upload_enabled"], settings["upload_remote"]) == (True, "gdrive:")
        saved = (tmp_path / ".env").read_text("utf-8")
        assert "UPLOAD_ENABLED=true" in saved and "UPLOAD_DAILY_LIMIT_GB=500" in saved

    def test_drive_that_cannot_be_used_is_refused(self, api, drive, tmp_path):
        drive.check_error = RcloneError(FailureKind.BLOCKED, "등록되지 않은 이름입니다: gdrive.")
        response = api.put(
            "/api/settings/upload", json={"upload_enabled": True, "upload_remote": "gdrive:"}
        )
        assert response.status_code == 400
        assert "등록되지 않은 이름" in response.json()["detail"]
        assert api.get("/api/settings").json()["upload_enabled"] is False
        assert not (tmp_path / ".env").exists()

    def test_other_settings_do_not_need_the_drive(self, api, drive):
        assert api.put("/api/settings/upload", json={"upload_max_speed": 20}).status_code == 200
        assert drive.connected == []
        # 줄바꿈이 들어간 값은 .env에 다른 설정을 끼워 넣을 수 있다.
        response = api.put("/api/settings/upload", json={"upload_remote": "a:\nRCLONE_PATH=x"})
        assert response.status_code == 400

    @pytest.mark.parametrize("registered, advice", [(True, "로그인해"), (False, "rclone에 등록한")])
    def test_needs_a_drive_first(self, api, drive, monkeypatch, registered, advice):
        register_app(monkeypatch, registered)
        response = api.put("/api/settings/upload", json={"upload_enabled": True})
        assert response.status_code == 400
        assert advice in response.json()["detail"]
        assert api.get("/api/settings").json()["upload_enabled"] is False
        assert drive.connected == []

    def test_screen_offers_a_login_only_when_it_works(self, api, monkeypatch):
        """등록하지 않은 버전에서 로그인을 보여 주면 누를 때마다 실패한다."""
        def offered() -> bool:
            return api.get("/api/settings").json()["upload_login_available"]

        register_app(monkeypatch, True)
        assert offered() is True
        register_app(monkeypatch, False)
        assert offered() is False
        # 로그인한 뒤에 등록 정보가 빠져도, 연결을 보고 해제할 수는 있어야 한다.
        account_config().write_text("[rookery]\n")
        assert offered() is True

    def test_disconnecting_turns_the_upload_off(self, api, drive, tmp_path):
        """켜 둔 채로 남으면 올릴 곳이 없어 멈췄다는 알림이 간다."""
        import app.main as main_module

        service = main_module.get_upload_service()
        service.account._email = "me@example.com"
        assert api.get("/api/uploads/account").json()["email"] == "me@example.com"
        assert api.put("/api/settings/upload", json={"upload_enabled": True}).status_code == 200
        self._wait_for(api, "idle")

        assert api.delete("/api/uploads/account").json()["connected"] is False
        assert api.get("/api/settings").json()["upload_enabled"] is False
        assert "UPLOAD_ENABLED=false" in (tmp_path / ".env").read_text("utf-8")
        assert self._wait_for(api, "off")["message"] is None

    def test_disconnect_that_cannot_be_saved(self, api, drive, monkeypatch):
        """실패하면 화면에 보이는 것과 실제 상태가 같아야 한다."""
        import app.main as main_module

        account = main_module.get_upload_service().account
        account._email = "me@example.com"
        api.put("/api/settings/upload", json={"upload_enabled": True})

        with monkeypatch.context() as patched:
            patched.setattr("app.api.uploads._update_env_file", Mock(side_effect=OSError(28, "공간 없음")))
            assert api.delete("/api/uploads/account").status_code == 500
            assert api.get("/api/settings").json()["upload_enabled"] is True
            assert account.connected

        monkeypatch.setattr("app.services.drive_account.account_config", Mock(side_effect=OSError(13, "사용 중")))
        response = api.delete("/api/uploads/account")
        assert (response.status_code, response.json()["detail"]) == (500, "저장된 로그인 정보를 지우지 못했습니다: 사용 중")
        assert api.get("/api/settings").json()["upload_enabled"] is False
        assert account.connected

    def test_login_with_a_registered_drive_in_use(self, api, drive):
        """직접 등록한 Drive로 올리는 중이면 앱의 로그인을 지워도 계속 올린다."""
        api.put("/api/settings/upload", json={"upload_enabled": True, "upload_remote": "gdrive:"})
        assert api.delete("/api/uploads/account").status_code == 200
        assert api.get("/api/settings").json()["upload_enabled"] is True

    def test_login_that_cannot_start(self, api, monkeypatch):
        import app.main as main_module

        account = main_module.get_upload_service().account
        monkeypatch.setattr(account, "start_login", AsyncMock(side_effect=LoginError("연결하지 못했습니다.")))
        response = api.post("/api/uploads/account/login")
        assert (response.status_code, response.json()["detail"]) == (502, "연결하지 못했습니다.")
        assert api.delete("/api/uploads/account/login").json()["login"] is None

    def test_pause_resume_and_retry(self, api, drive):
        drive.errors = [(0, RcloneError(FailureKind.FILE, "덮어쓰지 않았습니다."))]
        assert api.post("/api/uploads/pause").json()["state"] == "off"
        api.put("/api/settings/upload", json={"upload_enabled": True, "upload_remote": "gdrive:"})
        self._wait_for(api, "paused")
        assert drive.uploads == []

        api.post("/api/uploads/resume")
        while not (failed := api.get("/api/uploads/files", params={"state": "retry"}).json()):
            time.sleep(0.01)
        assert failed[0]["last_error"] == "덮어쓰지 않았습니다."
        assert api.post("/api/uploads/9999/retry").status_code == 404
        assert api.post(f"/api/uploads/{failed[0]['id']}/retry").status_code == 200
        while not drive.uploads:
            time.sleep(0.01)


class TestRecordingComesFirst:
    """녹화를 마무리하는 쪽에서 부르는 enqueue()는 어떤 경우에도 예외를 던지면 안 된다."""

    def test_broken_store(self, folder, monkeypatch):
        service = UploadService()
        monkeypatch.setattr(service._repo, "add", Mock(side_effect=RuntimeError("저장소 고장")))
        service.enqueue(write(folder / "a.ts"))

    @pytest.mark.parametrize("path", ["", "\0", None])
    def test_broken_path(self, folder, path):
        UploadService().enqueue(path)


async def _until(condition) -> None:
    while not condition():
        await asyncio.sleep(0.005)
