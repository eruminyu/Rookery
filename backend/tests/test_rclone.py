"""rclone을 띄우고, 답을 읽고, 오류를 가려내는지 확인한다.

진짜 rclone은 Google 계정이 있어야 답을 하므로 가짜 프로그램을 띄운다. 출력과 종료 코드는
rclone 1.76.1에서 확인한 그대로이고, 프로세스를 다루는 과정은 실제와 같다.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from app.core import rclone as rclone_module
from app.core.rclone import FailureKind, Rclone, RcloneError, RcloneMissing, RemoteFile

FAKE_RCLONE = """
import json, sys, time
from pathlib import Path

here, args = Path(__file__).parent, sys.argv[1:]
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
with open(here / "calls.jsonl", "a", encoding="utf-8") as calls:
    calls.write(json.dumps(args) + "\\n")
command = args[2] if args[0] == "--config" else args[0]
answer = json.loads((here / "answers.json").read_text(encoding="utf-8")).get(command, {})
sys.stdout.write(answer.get("out", ""))
for line in answer.get("log", []):
    print(line, file=sys.stderr, flush=True)
while answer.get("hang"):
    (here / "alive").write_text(str(time.time()))
    time.sleep(0.02)
sys.exit(answer.get("code", 0))
"""


def log(message: str, level: str = "error", **extra) -> str:
    return json.dumps({"level": level, "msg": message, **extra})


def failure(command: str, reason: str) -> list[str]:
    """실패한 명령이 남기는 기록. 결론은 오류가 아니라 notice로 온다."""
    return [log("Attempt 1/1 failed with 1 errors"), log(f"Failed to {command}: {reason}", "notice")]


class FakeProgram:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._script = folder / "rclone.py"
        self._script.write_text(FAKE_RCLONE, encoding="utf-8")
        self.answer(
            version={"out": "rclone v1.76.1\n- os/version: ubuntu 24.04 (64 bit)\n"},
            listremotes={"out": '[{"name":"gdrive","type":"drive","source":"file"},'
                                '{"name":"nas","type":"sftp","source":"file"}]'},
        )

    def answer(self, **answers: dict) -> None:
        path = self._folder / "answers.json"
        known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        path.write_text(json.dumps({**known, **answers}), encoding="utf-8")

    def client(self, remote: str = "gdrive:", config: Path | None = None) -> Rclone:
        return Rclone([sys.executable, "-I", "-S", str(self._script)], remote, config)

    @property
    def calls(self) -> list[list[str]]:
        path = self._folder / "calls.jsonl"
        return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []

    async def started(self) -> None:
        while not (self._folder / "alive").exists():
            await asyncio.sleep(0.01)

    async def is_running(self) -> bool:
        alive = self._folder / "alive"
        before = alive.read_text()
        await asyncio.sleep(0.2)
        return alive.read_text() != before


@pytest.fixture
def program(tmp_path, monkeypatch) -> FakeProgram:
    monkeypatch.setattr(Rclone, "_scope", [])
    return FakeProgram(tmp_path)


async def upload(client: Rclone, **options) -> list[tuple[int, float]]:
    progress: list[tuple[int, float]] = []
    await client.upload(
        Path("a.ts"), "채널/a.ts", on_progress=lambda *sent: progress.append(sent), **options
    )
    return progress


async def error_of(work) -> RcloneError:
    with pytest.raises(RcloneError) as caught:
        await work
    return caught.value


@pytest.mark.asyncio
class TestCheck:
    async def test_accepts_a_registered_drive(self, program):
        await program.client().check()
        await program.client("gdrive:chzzk/").check()

    @pytest.mark.parametrize("version, shown", [("rclone v1.61.1", "v1.61.1"), ("?", "알 수 없는 버전")])
    async def test_rejects_an_old_version(self, program, version, shown):
        program.answer(version={"out": version})
        error = await error_of(program.client().check())
        assert isinstance(error, RcloneMissing)
        assert error.kind is FailureKind.BLOCKED
        assert shown in str(error)

    @pytest.mark.parametrize("remote, reason", [
        ("other:", "등록되지 않은 이름입니다: other. 등록된 Google Drive: gdrive"),
        ("nas:", "Google Drive가 아닙니다"),
    ])
    async def test_rejects_a_remote_it_cannot_use(self, program, remote, reason):
        error = await error_of(program.client(remote).check())
        assert error.kind is FailureKind.BLOCKED
        assert reason in str(error)

    async def test_never_passes_options_hidden_in_the_remote(self, program):
        """rclone은 저장소 이름에 옵션을 붙일 수 있고, 그중에는 프로그램을 실행하는 것도 있다."""
        client = program.client("gdrive,metadata_mapper='calc.exe':")
        assert (await error_of(client.check())).kind is FailureKind.BLOCKED
        assert not any("calc.exe" in arg for call in program.calls for arg in call)

    async def test_missing_program(self):
        error = await error_of(Rclone(["없는-프로그램"], "gdrive:").check())
        assert error.kind is FailureKind.BLOCKED
        assert "실행할 수 없습니다" in str(error)


@pytest.mark.asyncio
class TestQueries:
    async def test_find(self, program):
        program.answer(lsjson={"out": json.dumps({
            "Path": "a.ts", "Name": "a.ts", "Size": 10, "IsDir": False,
            "Hashes": {"md5": "abc"}, "ID": "id1",
        })})
        assert await program.client("gdrive:chzzk").find("채널/a.ts") == RemoteFile(
            "id1", "채널/a.ts", 10, "abc"
        )
        assert "gdrive:chzzk/채널/a.ts" in program.calls[-1]

    async def test_only_a_clear_answer_means_missing(self, program):
        program.answer(lsjson={"code": 3, "log": failure("lsjson", "error listing: directory not found")})
        assert await program.client().find("a.ts") is None

        # `--files-only`를 주면 연결이 끊겨도 오류 없이 null이라고 답한다.
        assert "--files-only" not in program.calls[-1]
        program.answer(lsjson={"code": 5, "log": failure("lsjson", 'Get "https://…": dial tcp: no such host')})
        assert (await error_of(program.client().find("a.ts"))).kind is FailureKind.NETWORK

    async def test_failed_listing_is_not_an_empty_drive(self, program):
        program.answer(lsjson={"out": '[{"Path":"채널/a.ts","Size":10,"ID":"id1","Hashes":{"md5":"abc"}},'
                                      '{"Path":"문서.docx","Size":-1,"ID":"id2"}]'})
        assert await program.client().list_files() == [
            RemoteFile("id1", "채널/a.ts", 10, "abc"), RemoteFile("id2", "문서.docx", -1, ""),
        ]
        program.answer(lsjson={"code": 1, "out": "[\n", "log": failure("lsjson", "googleapi: Error 500")})
        assert (await error_of(program.client().list_files())).kind is FailureKind.NETWORK

    async def test_folder_that_is_not_there_yet_is_empty(self, program):
        program.answer(lsjson={"code": 3, "log": failure("lsjson", "error in ListJSON: directory not found")})
        assert await program.client("gdrive:새 폴더").list_files() == []

    async def test_free_space(self, program):
        program.answer(about={"out": '{"total":100,"used":40,"free":60}'})
        assert await program.client("gdrive:chzzk").free_bytes() == 60
        assert "gdrive:" in program.calls[-1]
        program.answer(about={"out": '{"used":40}'})
        assert await program.client().free_bytes() is None

    async def test_gives_up_when_there_is_no_answer(self, program, monkeypatch):
        monkeypatch.setattr(rclone_module, "_QUERY_TIMEOUT", 0.5)
        program.answer(about={"hang": True})
        assert (await error_of(program.client().free_bytes())).kind is FailureKind.NETWORK
        assert not await program.is_running()


@pytest.mark.asyncio
class TestUpload:
    async def test_reports_progress(self, program):
        program.answer(copyto={"log": [
            log("Transferred", "notice", stats={"bytes": 0, "speed": 0}),
            log("Transferred", "notice", stats={"bytes": 700, "speed": 140.5}),
        ]})
        assert await upload(program.client("gdrive:chzzk")) == [(0, 0.0), (700, 140.5)]

        call = program.calls[-1]
        assert call[:3] == ["copyto", "a.ts", "gdrive:chzzk/채널/a.ts"]
        assert "--immutable" in call  # 없으면 Drive에 있는 다른 파일을 덮어쓴다.
        # 없으면 Windows에서 전각 콜론이 든 이름을 읽지 못해 녹화 파일을 하나도 올리지 못한다.
        assert call[call.index("--local-encoding") + 1] == "Slash,Ctl,Del,Dot"
        assert not {"--max-transfer", "--bwlimit"} & set(call)

    async def test_limits(self, program):
        await upload(program.client(), max_bytes=5000, max_speed=20)
        call = program.calls[-1]
        assert call[call.index("--max-transfer") + 1] == "5000B"
        assert call[call.index("--bwlimit") + 1] == "20M"

    @pytest.mark.parametrize("code, reason, kind, shown", [
        (6, "immutable file modified", FailureKind.FILE, "덮어쓰지 않았습니다"),
        (7, "googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded",
         FailureKind.BLOCKED, "용량이 부족합니다"),
        (7, "googleapi: Error 403: User rate limit exceeded., userRateLimitExceeded",
         FailureKind.DAILY_LIMIT, "하루 업로드 한도"),
        (1, "googleapi: Error 403: Quota exceeded for quota metric 'Queries', userRateLimitExceeded",
         FailureKind.NETWORK, "rclone 오류"),
        (1, 'couldn\'t fetch token: invalid_grant: maybe token expired? - try refreshing with '
            '"rclone config reconnect gdrive:"', FailureKind.BLOCKED, "만료되었습니다"),
        (1, 'couldn\'t fetch token: deleted_client: maybe token expired? - try refreshing with '
            '"rclone config reconnect gdrive:"', FailureKind.BLOCKED, "클라이언트 ID를 받지 않습니다"),
        (1, 'failed to create oauth client: empty token found - please run '
            '"rclone config reconnect gdrive:"', FailureKind.BLOCKED, "끝나지 않았습니다"),
        (1, "googleapi: Error 401: Invalid Credentials, authError", FailureKind.BLOCKED, "다시 로그인"),
        (1, "googleapi: Error 403: Google Drive API has not been used in project 1 before or it is "
            "disabled., accessNotConfigured", FailureKind.BLOCKED, "API가 꺼져 있습니다"),
        (5, 'Post "https://www.googleapis.com/…": dial tcp: lookup www.googleapis.com: no such host',
         FailureKind.NETWORK, "연결하지 못했습니다"),
        (1, "open a.ts: permission denied", FailureKind.FILE, "파일을 읽을 수 없습니다"),
        (8, "max transfer limit reached as set by --max-transfer", FailureKind.NETWORK, "max transfer"),
    ])
    async def test_tells_failures_apart(self, program, code, reason, kind, shown):
        program.answer(copyto={"code": code, "log": failure("copyto", reason)})
        error = await error_of(upload(program.client()))
        assert error.kind is kind
        assert shown in str(error)

    @pytest.mark.parametrize("code, kind", [(143, FailureKind.STOPPED), (137, FailureKind.NETWORK)])
    async def test_ended_from_outside(self, program, code, kind):
        program.answer(copyto={"code": code})
        assert (await error_of(upload(program.client()))).kind is kind

    async def test_shows_output_that_is_not_json(self, program):
        program.answer(copyto={"code": 1, "log": ["Failed to start transient scope unit: Access denied"]})
        assert "Access denied" in str(await error_of(upload(program.client())))

    async def test_cancelling_ends_the_program(self, program):
        program.answer(copyto={"hang": True})
        work = asyncio.create_task(upload(program.client()))
        await asyncio.wait_for(program.started(), timeout=10)

        started = time.monotonic()
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        assert time.monotonic() - started < 3
        assert not await program.is_running()


@pytest.mark.asyncio
class TestAccount:
    """앱에서 로그인한 계정은 앱이 만든 설정 파일로 연결한다."""

    async def test_uses_only_its_own_settings(self, program, tmp_path):
        """사용자가 rclone에 등록해 둔 다른 저장소를 읽거나 고치면 안 된다."""
        program.answer(about={"out": '{"free": 5}'}, lsjson={"out": "[]"})
        client = program.client("rookery:Rookery", tmp_path / "rclone.conf")
        await client.check()
        await client.free_bytes()
        await client.list_files()
        await upload(client)
        assert [call[:3] for call in program.calls] == [
            ["--config", str(tmp_path / "rclone.conf"), command]
            for command in ("version", "about", "lsjson", "copyto")
        ]
        assert "rookery:Rookery/채널/a.ts" in program.calls[-1]

    @pytest.mark.parametrize("reason, shown", [
        ("couldn't fetch token: invalid_grant", "만료되었습니다. 설정 → 업로드에서 다시 로그인"),
        ("couldn't fetch token: invalid_client", "업데이트"),
        ("googleapi: Error 403: disabled., accessNotConfigured", "업데이트"),
        ('didn\'t find section in config file ("rookery")', "설정 → 업로드에서 다시 로그인"),
        ("storageQuotaExceeded", "용량이 부족합니다"),
    ])
    async def test_never_sends_the_user_to_a_terminal(self, program, tmp_path, reason, shown):
        program.answer(copyto={"code": 1, "log": failure("copyto", reason)})
        error = await error_of(upload(program.client("rookery:Rookery", tmp_path / "rclone.conf")))
        assert error.kind is FailureKind.BLOCKED
        assert shown in str(error)
        assert "rclone" not in str(error)


@pytest.mark.asyncio
class TestScope:
    """rclone이 메모리 부족으로 죽어도 systemd가 앱을 멈추지 않도록 따로 떼어 실행한다."""

    @pytest.fixture
    def service(self, monkeypatch):
        monkeypatch.setattr(Rclone, "_scope", None)
        monkeypatch.setattr(rclone_module, "_own_service", lambda: "rookery.service")

    @pytest.mark.parametrize("code, chunk", [(0, "256M"), (1, "32M")])
    async def test_uses_less_memory_when_it_shares_the_service(
        self, program, service, monkeypatch, code, chunk
    ):
        tried = []

        async def try_run(*cmd, timeout):
            tried.append(cmd)
            return code, "", "Failed to start transient scope unit"

        monkeypatch.setattr(rclone_module, "run_captured", try_run)
        prefix = await Rclone._scope_prefix()
        assert bool(prefix) is (code == 0)
        assert await Rclone._scope_prefix() == prefix
        assert len(tried) == 1

        # 여기에는 systemd가 없으므로, 떼어 실행하는 부분을 빼고 나머지 명령을 본다.
        monkeypatch.setattr(Rclone, "_scope", [sys.executable, "-I", "-S"] if prefix else [])
        client = program.client()
        if prefix:
            client._command = client._command[3:]
        await upload(client)
        call = program.calls[-1]
        assert call[call.index("--drive-chunk-size") + 1] == chunk

    @pytest.mark.parametrize("cgroup, unit", [
        ("0::/system.slice/rookery.service\n", "rookery.service"),
        ("0::/user.slice/user-1000.slice/session-3.scope\n", None),
        ("12:pids:/system.slice/rookery.service\n0::/\n", "rookery.service"),
    ])
    async def test_finds_its_own_service(self, monkeypatch, cgroup, unit):
        monkeypatch.setattr(rclone_module.sys, "platform", "linux")
        monkeypatch.setattr(rclone_module.os, "geteuid", lambda: 0, raising=False)
        monkeypatch.setattr(rclone_module.shutil, "which", lambda name: "/usr/bin/" + name)
        monkeypatch.setattr(Path, "read_text", lambda self: cgroup)
        assert rclone_module._own_service() == unit

        monkeypatch.setattr(rclone_module.os, "geteuid", lambda: 1000, raising=False)
        assert rclone_module._own_service() is None
