"""
Rookery: 오류 문구 다듬기

예외 문구를 그대로 내보내면 쿠키나 토큰이 섞여 나갈 수 있다. httpx는 헤더에 쓸 수 없는
문자가 있으면 헤더 값 전체를 예외에 담는다. 호출부마다 조심하는 대신 화면·알림·로그로
나가기 직전에 여기서 한 번 거른다.
"""

from __future__ import annotations

import re
from typing import Optional

import httpx

_MASK = "***"
# 방송 주소 뒤에는 그 방송을 열 수 있는 인증 토큰이 붙는다.
_URL_QUERY = re.compile(r"(https?://[^\s?'\"]+)\?[^\s'\"]*")

# 플랫폼 로그인 쿠키. 설정에 저장된 값과 달라도(파일로 올린 쿠키 등) 이름으로 알아본다.
_COOKIE_VALUE = re.compile(
    r"\b(NID_AUT|NID_SES|auth_token|ct0|tc_ss|tc_id|LOGIN_INFO|SIDCC|SAPISID|APISID|HSID|SSID|SID"
    r"|__Secure-[\w-]+)=[^;\s'\"\\]+"
)


def _known_secrets() -> list[str]:
    """설정에 저장된 비밀값 목록."""
    from app.core.config import get_settings

    try:
        settings = get_settings()
    except Exception:
        # 로그를 찍을 때마다 부른다. 설정을 못 읽는 상황의 로그까지 사라지면 안 된다.
        return []
    values = (
        settings.nid_aut,
        settings.nid_ses,
        settings.discord_bot_token,
        settings.discord_webhook_url,
        settings.twitcasting_client_secret,
    )
    # 너무 짧은 값까지 바꾸면 관계없는 글자가 지워진다.
    return [value.strip() for value in values if value and len(value.strip()) >= 8]


def mask_secrets(text: str) -> str:
    """글에 섞인 쿠키와 토큰을 가린다."""
    for secret in _known_secrets():
        if secret in text:
            text = text.replace(secret, _MASK)
    return _COOKIE_VALUE.sub(rf"\1={_MASK}", text)


def _one_line(text: str, limit: int = 300) -> str:
    """비밀값과 주소의 토큰을 빼고 한 줄로 줄인다."""
    text = " ".join(_URL_QUERY.sub(r"\1", mask_secrets(text)).split())
    return text if len(text) <= limit else text[:limit] + "…"


def describe_output(output: str, marker: str = "") -> Optional[str]:
    """ffmpeg·yt-dlp 출력에서 보여줄 오류 한 줄을 고른다.

    두 프로그램 모두 자세한 과정을 먼저 쓰고 결론을 나중에 쓰므로 뒤에서부터 찾는다.
    marker를 주면 그 말로 시작하는 줄만 본다.
    """
    for line in reversed(output.splitlines()):
        line = line.strip()
        if line and line != "Conversion failed!" and line.startswith(marker):
            return _one_line(line.removeprefix(marker))
    return None


def describe_error(error: BaseException) -> str:
    """예외를 화면과 알림에 보여줄 한 줄로 바꾼다."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"서버가 HTTP {error.response.status_code} 오류로 응답했습니다."
    if isinstance(error, httpx.TimeoutException):
        return "서버가 제한 시간 안에 응답하지 않았습니다."
    if isinstance(error, httpx.ConnectError):
        return "서버에 연결하지 못했습니다."
    if isinstance(error, httpx.LocalProtocolError):
        return "요청에 쓸 수 없는 문자가 있습니다. 저장한 쿠키에 공백이나 줄바꿈이 섞였는지 확인해주세요."

    return _one_line(str(error)) or type(error).__name__
