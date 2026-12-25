"""
test_api_archive.py
캡처한 X Spaces 주소 초기화 API 테스트
"""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.engine.base import Platform
from app.engine.conductor import Conductor
from app.services.recorder import RecorderService

KEY = "x_spaces:user"


@pytest.fixture
def conductor() -> Conductor:
    conductor = Conductor()
    conductor.add_channel("user", platform=Platform.X_SPACES)
    task = conductor._channels[KEY]
    task.captured_m3u8_url = "https://example.com/dynamic.m3u8"
    task.captured_m3u8_at = "2026-01-01T00:00:00"
    task.master_url = "https://example.com/master.m3u8"
    conductor._save_capture_state(KEY)
    return conductor


@pytest.fixture
def client(conductor, monkeypatch) -> TestClient:
    import app.main as main_mod

    service = RecorderService(conductor)
    monkeypatch.setattr(main_mod, "get_recorder_service", lambda: service)
    return TestClient(main_mod.app, raise_server_exceptions=False)


def test_cleared_url_does_not_come_back_after_restart(client, conductor, monkeypatch):
    broadcast = MagicMock()
    monkeypatch.setattr(conductor, "_broadcast_status", broadcast)
    assert client.get("/api/archive/spaces/captured").json()["total"] == 1

    resp = client.delete(f"/api/archive/spaces/captured/{KEY}")

    assert resp.status_code == 200
    assert resp.json() == {"message": f"'{KEY}' m3u8 URL 초기화 완료."}
    assert client.get("/api/archive/spaces/captured").json() == {"spaces": [], "total": 0}
    broadcast.assert_called_once()

    restarted = Conductor()._channels[KEY]
    assert restarted.captured_m3u8_url is None
    assert restarted.captured_m3u8_at is None
    # 종료 후에도 쓸 수 있는 주소는 초기화 대상이 아니다.
    assert restarted.master_url == "https://example.com/master.m3u8"


def test_clearing_an_unknown_channel_is_not_found(client):
    assert client.delete("/api/archive/spaces/captured/x_spaces:none").status_code == 404
