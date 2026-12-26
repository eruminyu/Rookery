"""Google 로그인 테스트.

Google의 답만 흉내 내고, 로그인 정보는 실제 파일에 쓰고 읽는다.

지켜야 하는 것:
    - 토큰은 rclone 설정 파일에만 있다. 화면에 주는 상태와 로그에는 나오지 않는다.
    - 로그인이 끝나지 않았거나 거절되면 쓰던 계정은 그대로다.
    - 로그인 정보는 업로드를 멈춘 상태에서만 바뀐다.
"""

from __future__ import annotations

import asyncio
import configparser
import json
import os
import stat
from urllib.parse import parse_qs

import httpx
import pytest

from app.core.config import get_settings
from app.services import drive_account
from app.services.drive_account import DriveAccount, LoginError, account_config

SCOPE = "https://www.googleapis.com/auth/drive.file"
PENDING = {"error": "authorization_pending"}
TOKEN = {
    "access_token": "ACCESS-SECRET", "refresh_token": "REFRESH-SECRET",
    "expires_in": 3599, "scope": SCOPE, "token_type": "Bearer",
}
OFFLINE = httpx.ConnectError("연결 끊김")


class FakeGoogle:
    def __init__(self) -> None:
        self.code: dict | Exception = {
            "device_code": "device-1", "user_code": "ABCD-EFGH",
            "verification_url": "https://www.google.com/device", "expires_in": 1800, "interval": 5,
        }
        #: 로그인했는지 물을 때마다 하나씩 돌려줄 답. 마지막 것은 되풀이한다.
        self.answers: list[dict | int | Exception] = [PENDING]
        self.about: dict | int = {"user": {"emailAddress": "me@example.com"}}
        self.requests: list[tuple[str, dict[str, str]]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()}
        self.requests.append((str(request.url), form))
        if request.url.path == "/device/code":
            return self._reply(self.code)
        if request.url.path == "/token":
            return self._reply(self.answers.pop(0) if len(self.answers) > 1 else self.answers[0])
        assert request.headers["Authorization"] == "Bearer ACCESS-SECRET"
        return self._reply(self.about)

    @staticmethod
    def _reply(answer: dict | int | Exception) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, text="<html>오류</html>")
        return httpx.Response(428 if "error" in answer else 200, json=answer)


@pytest.fixture
def google(monkeypatch) -> FakeGoogle:
    google = FakeGoogle()
    client = httpx.AsyncClient(transport=httpx.MockTransport(google.handle))
    monkeypatch.setattr(drive_account, "get_http_client", lambda: client)
    settings = get_settings()
    settings.google_client_id, settings.google_client_secret = "app-id", "app-secret"
    return google


@pytest.fixture
def waits(monkeypatch) -> list[float]:
    """기다린 시간들. 실제로는 기다리지 않는다."""
    waits: list[float] = []
    sleep = asyncio.sleep

    async def skip(delay: float) -> None:
        waits.append(delay)
        await sleep(0)

    monkeypatch.setattr(drive_account.asyncio, "sleep", skip)
    return waits


class Uploads:
    """업로드를 멈추고 로그인 정보를 바꿔 주는 쪽."""

    def __init__(self) -> None:
        self.stopped = 0

    async def switch(self, apply) -> None:
        self.stopped += 1
        apply()


@pytest.fixture
def account(google, waits) -> DriveAccount:
    return DriveAccount(Uploads().switch)


async def log_in(account: DriveAccount) -> dict:
    """로그인을 시작하고 어떻게든 끝날 때까지 기다린다."""
    await account.start_login()
    await asyncio.wait_for(account._login.waiting, timeout=5)
    return account.get_status()


def saved() -> dict[str, str]:
    config = configparser.ConfigParser(interpolation=None)
    config.read(account_config(), encoding="utf-8")
    return dict(config["rookery"])


@pytest.mark.asyncio
class TestLogin:
    async def test_connects_once_the_user_enters_the_code(self, account, google, waits, caplog):
        google.answers = [PENDING, OFFLINE, 503, {"error": "slow_down"}, TOKEN]
        await account.start_login()
        assert account.get_status() == {
            "available": True, "connected": False, "email": None, "error": None,
            "login": {
                "code": "ABCD-EFGH", "url": "https://www.google.com/device",
                "expires_in_seconds": pytest.approx(1800, abs=5),
            },
        }

        await asyncio.wait_for(account._login.waiting, timeout=5)
        status = account.get_status()
        assert (status["connected"], status["email"]) == (True, "me@example.com")
        assert (status["login"], status["error"]) == (None, None)
        # 너무 자주 묻는다고 하면 간격을 늘려야 한다. 어기면 Google이 로그인을 막는다.
        assert waits == [5, 5, 5, 5, 10]
        assert google.requests[0][1] == {"client_id": "app-id", "scope": SCOPE}

        config = saved()
        token = json.loads(config.pop("token"))
        assert config == {
            "type": "drive", "client_id": "app-id", "client_secret": "app-secret",
            "scope": "drive.file", "description": "me@example.com",
        }
        assert (token["access_token"], token["refresh_token"]) == ("ACCESS-SECRET", "REFRESH-SECRET")
        assert account._switch.__self__.stopped == 1

        shown = json.dumps(status) + caplog.text
        assert "SECRET" not in shown and "app-secret" not in shown and "me@example.com" not in caplog.text

    @pytest.mark.parametrize("answer, reason", [
        ({"error": "access_denied"}, "허용하지 않아"),
        ({"error": "admin_policy_enforced"}, "관리자"),
        ({"error": "expired_token"}, "만료"),
        ({"error": "invalid_client"}, "invalid_client"),
        ({**TOKEN, "scope": "openid"}, "허용해야"),
        (404, "알 수 없는 응답"),
    ])
    async def test_refusal_keeps_the_current_account(self, account, google, answer, reason):
        google.answers = [TOKEN]
        await log_in(account)
        before = account_config().read_bytes()

        google.answers = [PENDING, answer]
        status = await log_in(account)
        assert reason in status["error"]
        assert status["login"] is None
        assert status["email"] == "me@example.com"
        assert account_config().read_bytes() == before

    async def test_login_that_cannot_reach_drive(self, account, google):
        google.answers, google.about = [TOKEN], 403
        status = await log_in(account)
        assert "Drive에 접속하지 못했습니다" in status["error"]
        assert not status["connected"]
        assert not account_config().exists()

    async def test_code_nobody_entered(self, account, google):
        google.code["expires_in"] = 0
        assert "만료" in (await log_in(account))["error"]

    @pytest.mark.parametrize("code, reason", [
        (OFFLINE, "연결하지 못했습니다"),
        ({"error_code": "rate_limit_exceeded"}, "요청이 많습니다"),
        ({"error": "invalid_client"}, "invalid_client"),
        (503, "HTTP 503"),
    ])
    async def test_login_that_cannot_start(self, account, google, code, reason):
        google.code = code
        with pytest.raises(LoginError, match=reason):
            await account.start_login()
        assert account.get_status()["login"] is None

    async def test_build_without_a_registered_app(self, account, google, monkeypatch):
        monkeypatch.setattr(drive_account, "GOOGLE_CLIENT_ID", "")
        get_settings().google_client_id = ""
        assert account.get_status()["available"] is False
        with pytest.raises(LoginError):
            await account.start_login()
        assert google.requests == []

    async def test_empty_env_lines_keep_the_built_in_app(self, account, google, monkeypatch):
        """.env.example을 그대로 복사하면 빈 줄이 생긴다. 그래도 로그인할 수 있어야 한다."""
        monkeypatch.setattr(drive_account, "GOOGLE_CLIENT_ID", "built-in")
        monkeypatch.setattr(drive_account, "GOOGLE_CLIENT_SECRET", "built-in-secret")
        get_settings().google_client_id = get_settings().google_client_secret = ""
        google.answers = [TOKEN]
        assert (await log_in(account))["connected"]
        assert (saved()["client_id"], saved()["client_secret"]) == ("built-in", "built-in-secret")

    async def test_starting_again_replaces_the_code(self, account, google):
        await account.start_login()
        first = account._login.waiting
        google.code = {**google.code, "device_code": "device-2", "user_code": "WXYZ-2345"}
        await account.start_login()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert account.get_status()["login"]["code"] == "WXYZ-2345"

        google.answers = [TOKEN]
        await asyncio.wait_for(account._login.waiting, timeout=5)
        assert google.requests[-2][1]["device_code"] == "device-2"
        assert account.connected

    async def test_cancel(self, account, google):
        await account.start_login()
        waiting = account._login.waiting
        account.cancel_login()
        account.cancel_login()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert account.get_status()["login"] is None
        assert account.get_status()["error"] is None

    async def test_cannot_save(self, account, google):
        google.answers = [TOKEN]
        account_config().mkdir()
        status = await log_in(account)
        assert "저장하지 못했습니다" in status["error"]
        assert not status["connected"]
        assert "SECRET" not in status["error"]


@pytest.mark.asyncio
class TestSavedLogin:
    async def test_survives_a_restart(self, account, google):
        google.answers = [TOKEN]
        await log_in(account)
        assert DriveAccount(Uploads().switch).get_status()["email"] == "me@example.com"
        assert [path.name for path in account_config().parent.glob("rclone*")] == ["rclone.conf"]
        if os.name != "nt":
            assert stat.S_IMODE(account_config().stat().st_mode) == 0o600

    async def test_account_without_an_address(self, account, google):
        """주소를 알려 주지 않는 계정도 연결된 것이다."""
        google.answers, google.about = [TOKEN], {"user": {}}
        assert (await log_in(account))["connected"]
        assert DriveAccount(Uploads().switch).connected

    async def test_disconnecting_only_forgets_this_device(self, account, google):
        """Google에 취소를 요청하면 같은 계정으로 로그인한 다른 기기까지 끊긴다."""
        google.answers = [TOKEN]
        await log_in(account)
        asked = len(google.requests)
        await account.disconnect()
        assert not account.connected
        assert not account_config().exists()
        assert len(google.requests) == asked
        assert not DriveAccount(Uploads().switch).connected
        await account.disconnect()

    @pytest.mark.parametrize("content", [b"", b"[other]\ntype = drive\n", b"?\n", b"\xff\xfe\x00"])
    async def test_damaged_file(self, content):
        account_config().write_bytes(content)
        assert not DriveAccount(Uploads().switch).connected
