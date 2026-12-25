"""다른 웹사이트가 보낸 요청을 막는지 확인한다.

막아야 할 것만큼 막지 말아야 할 것도 중요하다. 다른 기기나 리버스 프록시로 접속한 화면이
막히면 녹화를 시작하거나 멈출 수 없다.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main as main_module
from app.core.origin_guard import install_origin_guard

EVIL = "https://evil.example"


def _client(allowed: str = "") -> TestClient:
    app = FastAPI()
    install_origin_guard(app, allowed)

    @app.get("/data")
    @app.post("/data")
    @app.delete("/data")
    async def data():
        return {"ok": True}

    return TestClient(app)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"sec-fetch-site": "same-origin", "origin": "http://localhost:8000"},
        {"sec-fetch-site": "none"},
        # 프록시가 Host를 내부 주소로 바꿔 넘긴 경우
        {
            "sec-fetch-site": "same-origin",
            "origin": "https://rookery.example.com",
            "host": "127.0.0.1:8000",
        },
        # http로 접속한 다른 기기에서는 sec-fetch-site가 오지 않는다.
        {"origin": "http://192.168.0.5:8000", "host": "192.168.0.5:8000"},
        {"origin": "http://[fd7a::1]:8000", "host": "[fd7a::1]:8000"},
        {"origin": "http://NAS:8000", "host": "nas:8000"},
        # 프록시가 포트를 빼고 넘긴 경우
        {"origin": "http://rookery.lan:8080", "host": "rookery.lan"},
        {
            "origin": "http://rookery.lan",
            "host": "127.0.0.1:8000",
            "x-forwarded-host": "rookery.lan, 10.0.0.1",
        },
    ],
    ids=[
        "script", "own-page", "address-bar", "https-proxy", "lan", "ipv6", "name-case",
        "proxy-without-port", "forwarded-host",
    ],
)
def test_own_screens_and_scripts_are_accepted(headers):
    client = _client()
    assert client.post("/data", headers=headers).status_code == 200
    assert client.delete("/data", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"sec-fetch-site": "cross-site", "origin": EVIL},
        {"sec-fetch-site": "cross-site"},
        # 같은 PC에서 도는 다른 웹 프로그램
        {"sec-fetch-site": "same-site", "origin": "http://localhost:3000", "host": "localhost:8000"},
        {"origin": EVIL, "host": "192.168.0.5:8000"},
        {"origin": "null", "host": "192.168.0.5:8000"},
        {"origin": "http://[broken", "host": "192.168.0.5:8000"},
        {"origin": f"{EVIL}/192.168.0.5", "host": "192.168.0.5:8000"},
        {"origin": "null", "host": ""},
    ],
    ids=["https", "no-origin", "other-port", "lan", "sandboxed", "broken", "lookalike", "no-host"],
)
def test_other_sites_cannot_change_anything(headers):
    response = _client().post("/data", headers=headers)
    assert response.status_code == 403
    assert "ALLOWED_ORIGINS" in response.json()["detail"]


def test_other_sites_cannot_read_responses():
    """응답은 보내지만, 허락 헤더가 없으면 브라우저가 그 사이트에 넘기지 않는다."""
    client = _client()
    response = client.get("/data", headers={"origin": EVIL, "sec-fetch-site": "cross-site"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers

    preflight = client.options(
        "/data", headers={"origin": EVIL, "access-control-request-method": "DELETE"}
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_listed_sites_are_allowed_to_call_and_read():
    listed = "https://dash.example.com"
    client = _client(f" {listed}/ , https://other.example.com")
    headers = {"origin": listed, "sec-fetch-site": "cross-site"}

    preflight = client.options("/data", headers={**headers, "access-control-request-method": "DELETE"})
    assert preflight.headers["access-control-allow-origin"] == listed
    response = client.delete("/data", headers=headers)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == listed

    assert client.post("/data", headers={**headers, "origin": EVIL}).status_code == 403


def test_the_app_is_guarded():
    client = TestClient(main_module.app)
    headers = {"origin": EVIL, "sec-fetch-site": "cross-site"}
    assert client.post("/api/stream/record/stop-all", headers=headers).status_code == 403
    assert "access-control-allow-origin" not in client.get("/health", headers=headers).headers
