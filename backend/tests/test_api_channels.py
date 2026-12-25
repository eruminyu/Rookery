"""
test_api_channels.py
채널 등록·삭제·토글 API의 주소 해석 테스트
"""

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.engine.base import Platform
from app.engine.conductor import Conductor
from app.services.recorder import RecorderService

CHZZK_ID = "0123456789abcdef0123456789abcdef"
CHANNEL_URL = f"https://chzzk.naver.com/{CHZZK_ID}/videos"


@pytest.fixture
def conductor() -> Conductor:
    return Conductor()


@pytest.fixture
def client(conductor, monkeypatch) -> TestClient:
    import app.main as main_mod

    service = RecorderService(conductor)
    monkeypatch.setattr(main_mod, "get_recorder_service", lambda: service)
    return TestClient(main_mod.app)


def _registered(conductor: Conductor) -> list[str]:
    return list(conductor._channels)


def _path(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


# ── 등록 ─────────────────────────────────────────────────


@pytest.mark.parametrize(("path", "body"), [
    ("/api/stream/channels", {"channel_id": CHANNEL_URL}),
    ("/api/platforms/channels", {"platform": "chzzk", "channel_id": CHANNEL_URL}),
])
def test_channel_url_registers_the_channel(client, conductor, path, body):
    resp = client.post(path, json=body)

    assert resp.status_code == 200
    assert resp.json()["channel_id"] == CHZZK_ID
    assert _registered(conductor) == [f"chzzk:{CHZZK_ID}"]


@pytest.mark.parametrize(("path", "body"), [
    ("/api/stream/channels", {"channel_id": "https://chzzk.naver.com/video/1234567"}),
    ("/api/stream/channels", {"channel_id": "  "}),
    ("/api/platforms/channels", {"platform": "chzzk", "channel_id": "https://chzzk.naver.com/lives"}),
    ("/api/platforms/channels", {"platform": "x_spaces", "channel_id": "https://x.com/i/spaces/1abcDEF"}),
    ("/api/platforms/channels", {"platform": "twitcasting", "channel_id": "https://twitcasting.tv/"}),
])
def test_address_that_is_not_a_channel_is_rejected(client, conductor, monkeypatch, path, body):
    monkeypatch.setattr(get_settings(), "twitcasting_client_id", "id")
    monkeypatch.setattr(get_settings(), "twitcasting_client_secret", "secret")

    resp = client.post(path, json=body)

    assert resp.status_code == 400
    assert "입력해 주세요" in resp.json()["detail"]
    assert _registered(conductor) == []


# ── 이미 잘못 등록된 채널 ─────────────────────────────────


@pytest.mark.parametrize("wrong_id", ["videos", "", CHANNEL_URL, "https://chzzk.naver.com/lives"])
@pytest.mark.parametrize("route", ["/api/stream/channels/{id}", "/api/platforms/channels/chzzk/{id}"])
def test_wrongly_registered_channel_can_be_removed(client, conductor, route, wrong_id):
    """주소를 잘못 해석하던 버전이 남긴 채널. 같은 주소의 올바른 채널은 건드리지 않는다."""
    conductor.add_channel(wrong_id, platform=Platform.CHZZK)
    conductor.add_channel(CHZZK_ID, platform=Platform.CHZZK)

    resp = client.delete(route.format(id=_path(wrong_id)))

    assert resp.status_code == 200
    assert _registered(conductor) == [f"chzzk:{CHZZK_ID}"]


@pytest.mark.parametrize("wrong_id", ["videos", CHANNEL_URL])
def test_wrongly_registered_channel_can_be_toggled(client, conductor, wrong_id):
    conductor.add_channel(wrong_id, auto_record=True, platform=Platform.CHZZK)

    resp = client.patch(f"/api/stream/channels/{_path(wrong_id)}/auto-record")

    assert resp.status_code == 200
    assert conductor._channels[f"chzzk:{wrong_id}"].auto_record is False


def test_url_still_selects_the_registered_channel(client, conductor):
    conductor.add_channel(CHZZK_ID, auto_record=True, platform=Platform.CHZZK)

    assert client.patch(f"/api/stream/channels/{_path(CHANNEL_URL)}/auto-record").json()["auto_record"] is False
    assert client.delete(f"/api/stream/channels/{_path(CHANNEL_URL)}").status_code == 200
    assert _registered(conductor) == []


# ── 녹화 제어와 태그 ──────────────────────────────────────


@pytest.mark.parametrize(("target", "expected"), [
    (CHZZK_ID, f"chzzk:{CHZZK_ID}"),
    (f"chzzk:{CHZZK_ID}", f"chzzk:{CHZZK_ID}"),
    (CHANNEL_URL, f"chzzk:{CHZZK_ID}"),
    ("twitcasting:g:123", "twitcasting:g:123"),
])
def test_record_start_and_stop_resolve_the_channel(client, conductor, monkeypatch, target, expected):
    start, stop = AsyncMock(return_value={}), AsyncMock(return_value={})
    monkeypatch.setattr(conductor, "start_manual_recording", start)
    monkeypatch.setattr(conductor, "stop_manual_recording", stop)

    assert client.post(f"/api/stream/record/{_path(target)}/start").status_code == 200
    assert client.post(f"/api/stream/record/{_path(target)}/stop").status_code == 200
    start.assert_awaited_once_with(expected)
    stop.assert_awaited_once_with(expected)


def test_record_start_rejects_address_that_is_not_a_channel(client, conductor, monkeypatch):
    """미등록 키로도 녹화를 시작하므로, 해석하지 못한 주소를 그대로 넘기면 엉뚱한 채널이 생긴다."""
    start = AsyncMock(return_value={})
    monkeypatch.setattr(conductor, "start_manual_recording", start)

    resp = client.post(f"/api/stream/record/{_path('https://chzzk.naver.com/video/1234567')}/start")

    assert resp.status_code == 400
    start.assert_not_awaited()


def test_tags_api_reports_unknown_channel_for_unusable_address(client):
    resp = client.patch(f"/api/tags/channel/{_path('https://chzzk.naver.com/lives')}", json={"tags": ["a"]})
    assert resp.status_code == 404
