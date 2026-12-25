"""
Rookery: 다른 웹사이트가 보낸 요청 막기

로그인이 없는 앱이라, 사용자가 연 아무 웹사이트나 이 앱의 주소로 요청을 보내 채널을 지우거나
저장 경로를 바꿀 수 있다. 브라우저가 붙이는 출처 정보로 그런 요청만 가려낸다.
"""

from __future__ import annotations

from typing import Iterable
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.logger import logger

#: 아무것도 바꾸지 않는 요청. 응답은 브라우저가 다른 사이트에 보여주지 않으므로 그대로 둔다.
_READ_ONLY = {"GET", "HEAD", "OPTIONS"}

_REJECTED = (
    "다른 웹사이트에서 보낸 요청으로 보여 처리하지 않았습니다. 리버스 프록시로 접속했다면 프록시가 "
    "Host 헤더를 그대로 넘기게 하거나, .env의 ALLOWED_ORIGINS에 접속 주소를 적고 다시 시작해 주세요."
)


def _host_name(value: str) -> str:
    """주소나 Host 헤더에서 포트를 뺀 호스트 이름을 꺼낸다."""
    try:
        return urlsplit(value if "://" in value else f"//{value}").hostname or ""
    except ValueError:
        return ""


class OriginGuard:
    """상태를 바꾸는 요청 중 다른 웹사이트에서 온 것을 403으로 거부한다."""

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str] = ()) -> None:
        self._app = app
        self._allowed = {origin.lower() for origin in allowed_origins}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in _READ_ONLY:
            headers = Headers(scope=scope)
            if not self._is_trusted(headers):
                logger.warning(
                    f"다른 웹사이트의 요청을 거부했습니다: {scope['method']} {scope['path']} "
                    f"(출처: {headers.get('origin', '알 수 없음')})"
                )
                await JSONResponse({"detail": _REJECTED}, status_code=403)(scope, receive, send)
                return
        await self._app(scope, receive, send)

    def _is_trusted(self, headers: Headers) -> bool:
        origin = headers.get("origin", "")
        if origin.lower() in self._allowed:
            return True

        # 브라우저가 직접 판정한 값이라 가장 정확하다. 프록시가 Host를 바꿔도 달라지지 않는다.
        fetch_site = headers.get("sec-fetch-site")
        if fetch_site:
            return fetch_site in ("same-origin", "none")

        # https나 localhost가 아니면 브라우저가 위 헤더를 보내지 않는다. 공유기 안의 다른 기기에서
        # 접속할 때가 그렇다. 프록시가 포트를 빼고 넘기기도 하므로 호스트 이름만 비교한다.
        if not origin:
            return True  # 브라우저는 항상 Origin을 붙인다. 스크립트나 curl이다.
        own_hosts = [headers.get("host", ""), *headers.get("x-forwarded-host", "").split(",")]
        return _host_name(origin) in {_host_name(host.strip()) for host in own_hosts} - {""}


def install_origin_guard(app: FastAPI, allowed_origins: str) -> None:
    """앱에 출처 검사를 단다. allowed_origins는 허용할 주소를 쉼표로 이은 설정값이다."""
    allowed = [
        origin.strip().rstrip("/") for origin in allowed_origins.split(",") if origin.strip()
    ]
    app.add_middleware(OriginGuard, allowed_origins=allowed)
    if allowed:
        # 적어 둔 사이트는 응답도 읽을 수 있어야 한다. 나중에 단 것이 먼저 실행되므로
        # 브라우저의 사전 요청에도 여기서 답한다.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
