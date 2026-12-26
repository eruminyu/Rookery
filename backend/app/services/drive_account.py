"""
Rookery: 업로드에 쓰는 Google 계정

사용자가 자기 Google 계정으로 로그인하면, 받은 로그인 정보를 업로드 전용 rclone 설정 파일에 적는다.
토큰은 그 파일에만 두고 로그, 화면, .env, DB에는 남기지 않는다.

앱이 보여 주는 코드를 아무 기기의 브라우저에서나 입력하는 방식(OAuth 2.0 device flow)이다. 앱이
도는 컴퓨터에서 브라우저를 열 필요가 없어 화면 없는 서버에서도 똑같이 로그인할 수 있다.
"""

from __future__ import annotations

import asyncio
import configparser
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import httpx

from app.core.config import get_settings, resolve_data_dir
from app.core.errors import describe_error
from app.core.google_client import GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
from app.core.http import get_http_client
from app.core.logger import logger

_DEVICE_CODE_URL = "https://oauth2.googleapis.com/device/code"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_ABOUT_URL = "https://www.googleapis.com/drive/v3/about"

#: 앱이 만든 파일만 볼 수 있는 권한. 이 방식의 로그인에서 Google이 허용하는 Drive 권한이기도 하다.
_SCOPE = "drive.file"
_SCOPE_URL = f"https://www.googleapis.com/auth/{_SCOPE}"

_SECTION = "rookery"
#: rclone에 넘기는 저장소. 내 드라이브의 Rookery 폴더에 올린다.
ACCOUNT_REMOTE = f"{_SECTION}:Rookery"

_REFUSALS = {
    "access_denied": "Google 페이지에서 허용하지 않아 로그인을 마치지 못했습니다.",
    "expired_token": "코드가 만료되었습니다. 다시 로그인해 주세요.",
    "admin_policy_enforced": "이 계정의 관리자가 외부 앱을 막아 두었습니다. 다른 계정으로 로그인해 주세요.",
    "rate_limit_exceeded": "지금은 로그인 요청이 많습니다. 잠시 뒤 다시 시도해 주세요.",
}


class LoginError(Exception):
    """로그인하지 못한 이유. 문구는 화면에 그대로 보인다."""


@dataclass
class _Login:
    """사용자가 코드를 입력하기를 기다리는 로그인 하나."""

    code: str
    url: str
    expires_at: float
    waiting: Optional[asyncio.Task[None]] = field(default=None, repr=False)


def account_config() -> Path:
    """로그인 정보를 적은 rclone 설정 파일. 사용자가 따로 쓰는 rclone 설정과 섞지 않는다."""
    return resolve_data_dir() / "rclone.conf"


def can_log_in() -> bool:
    """이 버전에서 Google에 로그인할 수 있는지. Google에 등록한 앱이 있어야 한다."""
    return all(_registered_app())


class DriveAccount:
    """업로드에 쓰는 Google 계정. 한 번에 하나만 연결한다."""

    def __init__(self, switch: Callable[[Callable[[], None]], Awaitable[None]]) -> None:
        """
        Args:
            switch: 업로드를 멈춘 상태에서 로그인 정보를 바꾸는 함수를 실행해 주는 함수.
        """
        self._switch = switch
        self._email = _read_email()
        self._login: Optional[_Login] = None
        self._error: Optional[str] = None

    @property
    def connected(self) -> bool:
        return self._email is not None

    def get_status(self) -> dict:
        """화면에 보여줄 상태. 토큰은 넣지 않는다."""
        login = self._login
        return {
            "available": can_log_in(),
            "connected": self.connected,
            "email": self._email,
            "login": login and {
                "code": login.code,
                "url": login.url,
                # 시각으로 보내면 서버와 시간대가 다른 브라우저에서 이미 지난 것으로 보인다.
                "expires_in_seconds": max(0, round(login.expires_at - time.time())),
            },
            "error": self._error,
        }

    async def start_login(self) -> None:
        """로그인 코드를 받고, 사용자가 입력할 때까지 뒤에서 기다린다. 기다리던 것은 새 코드로 바꾼다."""
        client_id, client_secret = _registered_app()
        if not client_id or not client_secret:
            raise LoginError("이 버전에는 Google 로그인이 들어 있지 않습니다.")
        try:
            answer = await _ask(_DEVICE_CODE_URL, client_id=client_id, scope=_SCOPE_URL)
        except httpx.HTTPError as e:
            raise LoginError(f"Google에 연결하지 못했습니다. {describe_error(e)}") from e
        if not {"device_code", "user_code", "verification_url", "expires_in"} <= answer.keys():
            raise _refusal(answer)

        self.cancel_login()
        self._error = None
        self._login = login = _Login(
            code=answer["user_code"],
            url=answer["verification_url"],
            expires_at=time.time() + answer["expires_in"],
        )
        login.waiting = asyncio.create_task(
            self._finish(login, answer["device_code"], answer.get("interval", 5))
        )

    def cancel_login(self) -> None:
        """로그인을 그만 기다린다. 이미 연결한 계정은 그대로 둔다."""
        if self._login is not None:
            self._login.waiting.cancel()
            self._login = None

    async def disconnect(self) -> None:
        """이 기기의 로그인 정보를 지운다.

        Google에 권한 취소를 요청하면 같은 계정으로 로그인한 다른 기기까지 끊기므로 하지 않는다.
        """
        self.cancel_login()
        await self._switch(lambda: account_config().unlink(missing_ok=True))
        self._email = self._error = None
        logger.info("[업로드] Google 계정 연결을 해제했습니다.")

    async def _finish(self, login: _Login, device_code: str, interval: float) -> None:
        try:
            token = await _wait_for_token(login, device_code, interval)
            email = await _fetch_email(token["access_token"])
            await self._switch(lambda: _save(token, email))
            self._email, error = email, None
            logger.info("[업로드] Google 계정을 연결했습니다.")
        except LoginError as e:
            error = str(e)
        except OSError as e:
            error = f"로그인 정보를 저장하지 못했습니다: {e.strerror or e}"
        except Exception as e:
            logger.error(f"[업로드] Google 로그인 처리 중 오류: {describe_error(e)}")
            error = "로그인하지 못했습니다. 다시 시도해 주세요."
        # 취소된 로그인은 여기까지 오지 않는다. 그사이 새로 시작한 로그인을 지우지 않는다.
        self._login, self._error = None, error


# ── Google ───────────────────────────────────────────────


def _registered_app() -> tuple[str, str]:
    """Google에 등록한 앱의 ID와 비밀번호. 이 버전에 없으면 빈 값이다."""
    settings = get_settings()
    if settings.google_client_id:
        return settings.google_client_id, settings.google_client_secret
    return GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET


async def _ask(url: str, **data: str) -> dict[str, Any]:
    """Google에 묻고 답을 돌려준다. 거절도 답이다. 연결이 안 되거나 Google이 고장 났으면 HTTPError."""
    response = await get_http_client().post(url, data=data)
    if response.status_code >= 500:
        response.raise_for_status()
    try:
        answer = response.json()
    except ValueError:
        answer = None
    return answer if isinstance(answer, dict) else {}


def _refusal(answer: dict[str, Any]) -> LoginError:
    reason = str(answer.get("error") or answer.get("error_code") or "알 수 없는 응답")
    return LoginError(_REFUSALS.get(reason) or f"Google이 로그인 요청을 거절했습니다 ({reason}).")


async def _wait_for_token(login: _Login, device_code: str, interval: float) -> dict[str, Any]:
    """사용자가 허용할 때까지 Google에 되묻고, 받은 토큰을 돌려준다."""
    client_id, client_secret = _registered_app()
    while time.time() < login.expires_at:
        await asyncio.sleep(interval)
        try:
            answer = await _ask(
                _TOKEN_URL,
                client_id=client_id,
                client_secret=client_secret,
                device_code=device_code,
                grant_type="urn:ietf:params:oauth:grant-type:device_code",
            )
        except httpx.HTTPError:
            continue  # 잠깐 끊긴 것이면 다음 차례에 이어진다.
        if "access_token" in answer and "refresh_token" in answer:
            if _SCOPE_URL not in answer.get("scope", "").split():
                raise LoginError("Google Drive 사용을 허용해야 연결할 수 있습니다. 다시 로그인해 주세요.")
            return answer
        match answer.get("error"):
            case "authorization_pending":
                pass
            case "slow_down":
                interval += 5
            case _:
                raise _refusal(answer)
    raise _refusal({"error": "expired_token"})


async def _fetch_email(access_token: str) -> str:
    """로그인한 계정의 주소. Drive에 정말 접속되는지도 여기서 확인된다."""
    try:
        response = await get_http_client().get(
            _ABOUT_URL,
            params={"fields": "user(emailAddress)"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
        response.raise_for_status()
        return response.json()["user"].get("emailAddress") or ""
    except httpx.HTTPError as e:
        raise LoginError(f"로그인했지만 Google Drive에 접속하지 못했습니다. {describe_error(e)}") from e


# ── 설정 파일 ────────────────────────────────────────────


def _save(token: dict[str, Any], email: str) -> None:
    client_id, client_secret = _registered_app()
    expiry = datetime.now(timezone.utc) + timedelta(seconds=token.get("expires_in", 0))
    values = {
        "type": "drive",
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": _SCOPE,
        "token": json.dumps({
            "access_token": token["access_token"],
            "token_type": "Bearer",
            "refresh_token": token["refresh_token"],
            "expiry": expiry.isoformat(),
        }),
        "description": email,
    }
    text = "\n".join([f"[{_SECTION}]", *(f"{key} = {value}" for key, value in values.items()), ""])

    path = account_config()
    part = path.with_name(f"{path.name}.part")
    try:
        # 처음부터 소유자만 읽을 수 있게 만든다. rclone도 토큰을 새로 적을 때 이 권한을 유지한다.
        part.unlink(missing_ok=True)
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with open(fd, "wb") as f:
            f.write(text.encode())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def _read_email() -> Optional[str]:
    """저장된 로그인의 계정 주소. 로그인하지 않았으면 None."""
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read(account_config(), encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError) as e:
        logger.warning(f"[업로드] 저장된 Google 로그인을 읽을 수 없습니다: {type(e).__name__}")
        return None
    return config.get(_SECTION, "description", fallback="") if config.has_section(_SECTION) else None
