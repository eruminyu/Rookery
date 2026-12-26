"""
Rookery: rclone 실행

파일 하나를 Google Drive에 올리고, 올라가 있는 파일을 조회한다. rclone의 옵션과 출력 형식,
오류 문구를 아는 곳은 여기뿐이다.

로그인 정보는 rclone의 설정 파일에만 있다. 앱에서 로그인했으면 앱이 적은 파일을, 사용자가
`rclone config`로 직접 등록했으면 그 계정의 파일을 쓴다. 내용을 출력하는 명령(`config show`,
`config dump`)은 로그에 토큰이 남을 수 있어 쓰지 않는다.
"""

from __future__ import annotations

import asyncio
import asyncio.subprocess
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, ClassVar, NamedTuple, Optional

from app.core.errors import describe_output
from app.core.logger import logger
from app.core.process import CONSOLE_CLOSED, SPAWN_OPTIONS, kill_tree, run_captured

#: 동작을 확인한 버전. 더 오래된 rclone은 `--immutable`을 줘도 Drive의 파일을 덮어쓸 수 있다.
MIN_VERSION = (1, 76)

#: 조회 명령 하나를 기다리는 시간(초). 파일이 많으면 목록을 여러 번 나눠 받는다.
_QUERY_TIMEOUT = 180.0

#: 정상 종료를 요청받고 끝났을 때의 종료 코드 (SIGHUP, SIGINT, SIGTERM).
_STOPPED_CODES = {-1, -2, -15, 129, 130, 143, CONSOLE_CLOSED}
#: 강제로 끝났을 때의 종료 코드 (SIGKILL).
_KILLED_CODES = {-9, 137}
#: `lsjson`에서 찾는 파일이나 폴더가 없다는 종료 코드.
_NOT_FOUND = 3

#: 원본 파일의 이름을 적힌 그대로 읽게 하는 `--local-encoding` 값. rclone의 표준 규칙과 같아 아무것도
#: 바꾸지 않는다. 기본값이면 Windows에서 전각 문자를 다른 글자로 읽는데, 녹화 파일의 이름에는 늘 전각
#: 콜론이 있다. None과 Raw는 전각 슬래시를 폴더 구분으로 읽는다.
_NAMES_AS_IS = "Slash,Ctl,Del,Dot"


class FailureKind(str, Enum):
    """실패의 종류. 다음에 할 일이 달라지는 기준으로 나눈다."""

    NETWORK = "network"          # 잠시 뒤 다시 하면 될 수 있다. 원인을 모르는 오류도 여기에 둔다.
    FILE = "file"                # 이 파일만의 문제다. 다른 파일은 올릴 수 있다.
    DAILY_LIMIT = "daily_limit"  # Google이 하루 업로드 한도를 넘었다고 답했다.
    BLOCKED = "blocked"          # 사람이 고칠 때까지 아무 파일도 올릴 수 없다.
    STOPPED = "stopped"          # 앱이나 systemd가 끝냈다. 실패가 아니다.


class RcloneError(Exception):
    """rclone이 하지 못한 일. 문구는 화면과 알림에 그대로 보인다."""

    def __init__(self, kind: FailureKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class RcloneMissing(RcloneError):
    """쓸 수 있는 rclone이 없다. 새로 내려받으면 해결된다."""

    def __init__(self, message: str) -> None:
        super().__init__(FailureKind.BLOCKED, message)


@dataclass(frozen=True)
class RemoteFile:
    """Drive에 있는 파일."""

    id: str
    path: str
    size: int
    md5: str


class _Known(NamedTuple):
    """이유를 아는 실패."""

    pattern: str
    kind: FailureKind
    message: str
    #: 앱에서 로그인한 사용자에게 보일 문구. 이들은 rclone 설정을 만진 적이 없어 고치는 곳이 다르다.
    in_app: Optional[str] = None


_LOG_IN_AGAIN = "설정 → 업로드에서 다시 로그인해 주세요."
_REJECTED_APP = "Google이 이 버전의 로그인을 받지 않습니다. 새 버전으로 업데이트한 뒤 다시 로그인해 주세요."
#: rclone이 앱의 bin/에만 있을 수 있어 실행할 명령이 사람마다 다르다. 명령은 안내서에만 적는다.
_SEE_GUIDE = "설정 → 업로드의 '준비 방법'을 보고"

#: 오류 문구로 종류를 가린다. 하루 한도와 용량 부족은 종료 코드가 7로 같고, rclone이 앞에
#: 붙이는 말("Received upload limit error")도 같아서 Google이 준 이유까지 봐야 한다.
_KNOWN_FAILURES = tuple(_Known(*known) for known in (
    (
        r"(storageQ|\bq)uotaExceeded",
        FailureKind.BLOCKED,
        "Google Drive 용량이 부족합니다. 공간을 확보한 뒤 업로드를 다시 시작해 주세요.",
    ),
    (
        # 요청이 잦을 때의 오류도 이유가 userRateLimitExceeded다. 하루 한도만 문장이 이렇게 온다.
        r"User rate limit exceeded\.",
        FailureKind.DAILY_LIMIT,
        "Google의 하루 업로드 한도에 도달했습니다.",
    ),
    (
        # 아래의 만료와 달리 다시 로그인해도 풀리지 않는다. 오래 쓰지 않은 ID는 Google이 지운다.
        r"(invalid|unauthorized|deleted|disabled)_client|invalid_scope",
        FailureKind.BLOCKED,
        f"Google이 클라이언트 ID를 받지 않습니다. {_SEE_GUIDE} 다시 등록해 주세요.",
        _REJECTED_APP,
    ),
    (
        # 등록하는 명령이 실패해도 이름은 남는다. 비밀번호가 틀렸을 때는 브라우저에 성공했다고까지 나온다.
        r"empty token found",
        FailureKind.BLOCKED,
        f"Google 로그인이 끝나지 않았습니다. {_SEE_GUIDE} 다시 등록해 주세요.",
    ),
    (
        r"config reconnect|invalid_grant|authError|Error 401",
        FailureKind.BLOCKED,
        f"Google 로그인이 만료되었습니다. {_SEE_GUIDE} 다시 로그인한 뒤 업로드를 다시 시작해 주세요.",
        f"Google 로그인이 만료되었습니다. {_LOG_IN_AGAIN}",
    ),
    (
        r"accessNotConfigured|has not been used in project",
        FailureKind.BLOCKED,
        "Google Cloud 프로젝트에서 Google Drive API가 꺼져 있습니다. 켠 뒤 업로드를 다시 시작해 주세요.",
        _REJECTED_APP,
    ),
    (
        r"insufficient\w*Permissions|insufficientScopes",
        FailureKind.BLOCKED,
        "이 로그인에는 Google Drive에 파일을 올릴 권한이 없습니다. rclone 설정을 확인해 주세요.",
        f"이 로그인에는 Google Drive에 파일을 올릴 권한이 없습니다. {_LOG_IN_AGAIN}",
    ),
    (
        r"[Ff]ailed to load config file|find section in config file|decrypt configuration",
        FailureKind.BLOCKED,
        "rclone 설정을 읽을 수 없습니다. 앱을 실행하는 계정의 rclone.conf를 확인해 주세요.",
        f"저장된 로그인 정보를 읽을 수 없습니다. {_LOG_IN_AGAIN}",
    ),
    (
        r"immutable file modified",
        FailureKind.FILE,
        "Drive의 같은 위치에 내용이 다른 파일이 있어 덮어쓰지 않았습니다.",
    ),
    (
        r"permission denied|Access is denied|being used by another process|input/output error",
        FailureKind.FILE,
        "파일을 읽을 수 없습니다. 권한과 디스크 상태를 확인해 주세요.",
    ),
    (
        r"dial tcp|no such host|i/o timeout|TLS handshake|connection re(fused|set)|\bEOF$",
        FailureKind.NETWORK,
        "Google Drive에 연결하지 못했습니다.",
    ),
))


def _log_entries(output: bytes | str) -> list[dict[str, Any]]:
    """`--use-json-log`로 받은 출력을 나눈다. JSON이 아닌 줄은 오류로 본다.

    systemd-run이나 rclone 자체가 죽으면서 남기는 말은 JSON이 아니다.
    """
    entries: list[dict[str, Any]] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            entry = None
        if not isinstance(entry, dict):
            text = line if isinstance(line, str) else line.decode(errors="replace")
            entry = {"level": "error", "msg": text}
        entries.append(entry)
    return entries


def _problem(entry: dict[str, Any]) -> Optional[str]:
    """실패한 이유를 말하는 줄이면 그 내용을 돌려준다.

    결론은 마지막 "Failed to …" 줄에 있는데, 이 줄의 레벨은 오류가 아니라 notice다.
    """
    message = str(entry.get("msg") or "").strip()
    if message.startswith("Failed to ") or entry.get("level") in ("error", "critical"):
        return re.sub(r"^Failed to \w+: ", "", message)
    return None


class Rclone:
    """리모트 하나를 다루는 rclone."""

    #: 앱과 떼어 실행하는 명령의 앞부분. 할 수 있는지는 한 번만 확인한다.
    _scope: ClassVar[Optional[list[str]]] = None

    def __init__(self, command: list[str], remote: str, config: Optional[Path] = None) -> None:
        """
        Args:
            config: 앱에서 로그인할 때 만든 설정 파일. 없으면 사용자가 등록해 둔 저장소를 쓴다.
        """
        self._command = [*command, "--config", str(config)] if config else command
        self._in_app = config is not None
        name, _, folder = remote.strip().partition(":")
        self._name = name
        self._root = f"{name}:{folder.strip('/')}"

    def _at(self, path: str) -> str:
        return self._root + ("" if self._root.endswith(":") else "/") + path

    # ── 조회 ────────────────────────────────────────────

    async def check(self) -> None:
        """이 rclone과 리모트를 쓸 수 있는지 확인한다. 쓸 수 없으면 BLOCKED로 실패한다."""
        version = re.search(r"v(\d+)\.(\d+)\S*", await self._query("version"))
        if version is None or (int(version[1]), int(version[2])) < MIN_VERSION:
            found = version[0] if version else "알 수 없는 버전"
            raise RcloneMissing(
                f"rclone이 오래되었습니다({found}). {MIN_VERSION[0]}.{MIN_VERSION[1]} 이상을 "
                "프로그램 옆 bin/ 폴더에 넣어 주세요."
            )
        if self._in_app:
            return

        # 목록에 있는 이름만 받는다. rclone은 주소에 옵션을 붙일 수 있고(`이름,옵션=값:`) 그중에는
        # 다른 프로그램을 실행하는 것도 있어, 설정 화면에 적은 값을 그대로 넘기면 안 된다.
        remotes = {item["name"]: item["type"] for item in await self._query_json("listremotes", "--json")}
        if self._name not in remotes:
            drives = ", ".join(name for name, type_ in remotes.items() if type_ == "drive")
            raise RcloneError(
                FailureKind.BLOCKED,
                f"rclone에 등록되지 않은 이름입니다: {self._name}. " + (
                    f"등록된 Google Drive: {drives}" if drives
                    else f"{_SEE_GUIDE} 앱을 실행하는 계정으로 등록해 주세요."
                ),
            )
        if remotes[self._name] != "drive":
            raise RcloneError(
                FailureKind.BLOCKED,
                f"'{self._name}'은 Google Drive가 아닙니다({remotes[self._name]}).",
            )

    async def find(self, path: str) -> Optional[RemoteFile]:
        """Drive에서 이 위치의 파일을 찾는다. 없으면 None, 확인하지 못했으면 실패한다."""
        # `--files-only`를 함께 주면 연결이 끊겨도 "없음"이라고 답한다.
        item = await self._query_json(
            "lsjson", "--stat", "--hash", "--hash-type", "md5", self._at(path), missing_ok=True
        )
        # `--stat`은 폴더를 뺀 이름만 돌려준다.
        return None if item is None or item["IsDir"] else self._to_file({**item, "Path": path})

    async def list_files(self) -> list[RemoteFile]:
        """Drive에 있는 파일을 모두 돌려준다."""
        items = await self._query_json(
            "lsjson", "--recursive", "--files-only", "--no-modtime", "--no-mimetype",
            "--hash", "--hash-type", "md5", self._root,
            missing_ok=True,  # 올릴 폴더는 첫 파일을 올릴 때 만들어진다.
        )
        return [self._to_file(item) for item in items or ()]

    async def free_bytes(self) -> Optional[int]:
        """Drive에 남은 용량. 한도가 없는 계정이면 None."""
        return (await self._query_json("about", "--json", f"{self._name}:")).get("free")

    @staticmethod
    def _to_file(item: dict[str, Any]) -> RemoteFile:
        return RemoteFile(
            id=item.get("ID") or "",
            path=item["Path"],
            size=item["Size"],
            md5=(item.get("Hashes") or {}).get("md5") or "",
        )

    async def _query_json(self, *args: str, missing_ok: bool = False) -> Any:
        output = await self._query(*args, missing_ok=missing_ok)
        if output is None:
            return None
        try:
            return json.loads(output)
        except ValueError as e:
            raise RcloneError(
                FailureKind.NETWORK, "rclone의 응답을 읽을 수 없습니다."
            ) from e

    async def _query(self, *args: str, missing_ok: bool = False) -> Any:
        """조회 명령을 실행하고 출력을 돌려준다. missing_ok면 찾는 것이 없을 때 None이다."""
        try:
            code, output, log = await run_captured(
                *self._command, *args,
                "--use-json-log", "--ask-password=false",
                # 기본값(10번)이면 인터넷이 끊겼을 때 2분 가까이 붙잡혀 있는다.
                "--low-level-retries", "3",
                timeout=_QUERY_TIMEOUT,
            )
        except asyncio.TimeoutError as e:
            raise RcloneError(FailureKind.NETWORK, "Google Drive가 응답하지 않습니다.") from e
        except OSError as e:
            raise self._cannot_run(e) from e
        if code == _NOT_FOUND and missing_ok:
            return None
        if code != 0:
            raise self._failure(code, _log_entries(log))
        return output

    # ── 업로드 ──────────────────────────────────────────

    async def upload(
        self,
        source: Path,
        path: str,
        *,
        on_progress: Callable[[int, float], None],
        max_bytes: Optional[int] = None,
        max_speed: int = 0,
    ) -> None:
        """파일 하나를 Drive의 path에 올린다. 끝나면 rclone이 MD5까지 비교한 상태다.

        기다리는 도중 취소되면 rclone을 끝낸다. 올리다 만 파일은 Drive에 보이지 않는다.

        Args:
            on_progress: 지금까지 보낸 바이트와 속도(초당 바이트)를 받는 함수.
            max_bytes: 보낼 수 있는 최대 용량. 연결이 자주 끊기면 rclone이 파일을 처음부터 다시
                보내기도 해서, 파일이 작아도 이만큼 넘게 보낼 수 있다.
            max_speed: 최대 속도(MB/s). 0이면 제한하지 않는다.
        """
        scope = await self._scope_prefix()
        # 청크를 크게 잡으면 응답을 기다리는 횟수가 줄어 빨라지지만 그만큼 메모리를 쓴다.
        # 버퍼는 녹화 때문에 디스크가 잠깐 느려지는 동안만 버티면 되므로 크게 잡지 않는다.
        chunk, buffer = ("256M", "64M") if scope else ("32M", "16M")
        cmd = [
            *scope, *self._command, "copyto", str(source), self._at(path),
            "--local-encoding", _NAMES_AS_IS,
            "--drive-chunk-size", chunk, "--buffer-size", buffer,
            "--drive-stop-on-upload-limit", "--immutable", "--retries", "1",
            "--use-json-log", "--stats", "5s", "--stats-log-level", "NOTICE",
            "--ask-password=false",
        ]
        if max_bytes is not None:
            cmd += ["--max-transfer", f"{max_bytes}B"]
        if max_speed > 0:
            cmd += ["--bwlimit", f"{max_speed}M"]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                **SPAWN_OPTIONS,
            )
        except OSError as e:
            raise self._cannot_run(e) from e

        problems: list[dict[str, Any]] = []
        try:
            rest = b""
            while chunk_read := await proc.stderr.read(65536):
                *lines, rest = (rest + chunk_read).split(b"\n")
                for entry in _log_entries(b"\n".join(lines)):
                    if stats := entry.get("stats"):
                        on_progress(int(stats.get("bytes") or 0), float(stats.get("speed") or 0))
                    else:
                        problems = [*problems[-19:], entry]
            problems += _log_entries(rest)
            code = await proc.wait()
        except BaseException:
            await kill_tree(proc)
            raise
        if code != 0:
            raise self._failure(code, problems)

    # ── 실행 환경 ───────────────────────────────────────

    @classmethod
    async def _scope_prefix(cls) -> list[str]:
        """rclone을 앱과 다른 systemd 단위로 실행하는 명령의 앞부분. 그럴 수 없으면 빈 목록.

        같은 서비스에 두면 rclone이 메모리 부족으로 죽을 때 systemd가 앱까지 멈춰(OOMPolicy)
        녹화가 끊긴다.
        """
        if cls._scope is None:
            cls._scope = []
            if unit := _own_service():
                prefix = [
                    "systemd-run", "--scope", "--quiet", "--collect", "--nice=10",
                    "-p", "MemoryMax=1G", "-p", "MemorySwapMax=0",
                    # 앱이 멈추면 함께 멈춘다. 빨리 끝나지 않으면 녹화를 마무리할 시간을 빼앗는다.
                    "-p", f"BindsTo={unit}", "-p", f"After={unit}", "-p", "TimeoutStopSec=5",
                    "--",
                ]
                try:
                    code, _, log = await run_captured(*prefix, "true", timeout=10.0)
                    reason = describe_output(log) or f"종료 코드 {code}"
                except (OSError, asyncio.TimeoutError) as e:
                    code, reason = 1, type(e).__name__
                if code == 0:
                    cls._scope = prefix
                else:
                    logger.warning(f"[업로드] 앱과 떼어 실행할 수 없어 메모리를 줄여 올립니다: {reason}")
        return cls._scope

    # ── 오류 ────────────────────────────────────────────

    @staticmethod
    def _cannot_run(error: OSError) -> RcloneError:
        return RcloneError(FailureKind.BLOCKED, f"rclone을 실행할 수 없습니다: {error.strerror or error}")

    def _failure(self, code: int, entries: list[dict[str, Any]]) -> RcloneError:
        """종료 코드와 마지막 오류로 무엇이 잘못됐는지 정한다."""
        if code in _STOPPED_CODES:
            return RcloneError(FailureKind.STOPPED, "업로드가 중단되었습니다.")
        if code in _KILLED_CODES:
            return RcloneError(
                FailureKind.NETWORK, "rclone이 강제로 종료되었습니다. 메모리가 부족했을 수 있습니다."
            )
        reasons = [text for entry in entries if (text := _problem(entry))]
        reason = reasons[-1] if reasons else ""
        for known in _KNOWN_FAILURES:
            if re.search(known.pattern, reason):
                return RcloneError(
                    known.kind, known.in_app if self._in_app and known.in_app else known.message
                )
        return RcloneError(
            FailureKind.NETWORK, f"rclone 오류: {describe_output(reason) or f'종료 코드 {code}'}"
        )


def _own_service() -> Optional[str]:
    """이 앱을 실행한 systemd 서비스의 이름. 새 단위를 만들 수 없는 환경이면 None."""
    if sys.platform != "linux" or os.geteuid() != 0 or not shutil.which("systemd-run"):
        return None
    try:
        cgroup = Path("/proc/self/cgroup").read_text()
    except OSError:
        return None
    match = re.search(r"/([^/\n]+\.service)$", cgroup, re.MULTILINE)
    return match[1] if match else None
