"""
test_api_stream.py
스트림 API 엔드포인트 통합 테스트 (FastAPI TestClient)
"""

from unittest.mock import AsyncMock

from app.engine.conductor import Conductor
from app.engine.pipeline import YtdlpLivePipeline


def _channels(client) -> dict[str, dict]:
    return {c["composite_key"]: c for c in client.get("/api/stream/channels").json()}


class TestStreamAPI:
    """Stream API 엔드포인트 테스트"""

    def test_get_channels_empty(self, client):
        """빈 채널 목록 조회"""
        response = client.get("/api/stream/channels")

        assert response.status_code == 200
        assert response.json() == []

    def test_add_channel(self, client):
        """채널 등록"""
        payload = {
            "channel_id": "test_channel_api",
            "auto_record": False,
        }

        response = client.post("/api/stream/channels", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["channel_id"] == "test_channel_api"
        assert data["auto_record"] is False
        assert "message" in data
        assert _channels(client)["chzzk:test_channel_api"]["auto_record"] is False

    def test_add_channel_without_auto_record(self, client):
        """auto_record 기본값 테스트"""
        response = client.post("/api/stream/channels", json={"channel_id": "test_channel_api_2"})

        assert response.status_code == 200
        data = response.json()
        assert data["channel_id"] == "test_channel_api_2"
        # 기본값은 True
        assert data["auto_record"] is True

    def test_remove_channel(self, client):
        """채널 제거"""
        # 먼저 채널 등록
        client.post("/api/stream/channels", json={"channel_id": "test_channel_remove"})

        # 제거
        response = client.delete("/api/stream/channels/test_channel_remove")

        assert response.status_code == 200
        data = response.json()
        assert data["composite_key"] == "chzzk:test_channel_remove"
        assert "message" in data
        assert _channels(client) == {}

    def test_toggle_auto_record(self, client):
        """자동 녹화 토글"""
        # 먼저 채널 등록
        client.post("/api/stream/channels", json={"channel_id": "test_channel_toggle", "auto_record": True})

        # 토글 (True → False)
        response = client.patch("/api/stream/channels/test_channel_toggle/auto-record")

        assert response.status_code == 200
        data = response.json()
        assert data["composite_key"] == "chzzk:test_channel_toggle"
        assert data["auto_record"] is False
        assert "message" in data

        # 다시 토글 (False → True)
        response = client.patch("/api/stream/channels/test_channel_toggle/auto-record")

        assert response.status_code == 200
        data = response.json()
        assert data["auto_record"] is True

    def test_start_recording_nonexistent_channel(self, client, monkeypatch):
        """녹화를 시작하지 못해도 200으로 답하고 이유를 error에 담는다."""
        refuse = AsyncMock(side_effect=RuntimeError("방송 중이 아닙니다."))
        monkeypatch.setattr(YtdlpLivePipeline, "start_recording", refuse)
        monkeypatch.setattr(Conductor, "_CDN_READY_DELAY", 0)

        response = client.post("/api/stream/record/nonexistent_channel/start")

        assert response.status_code == 200
        assert "방송 중이 아닙니다." in response.json()["error"]

    def test_stop_recording_nonexistent_channel(self, client):
        """존재하지 않는 채널 녹화 중지"""
        response = client.post("/api/stream/record/nonexistent_channel/stop")

        assert response.status_code == 200
        assert response.json() == {"error": "녹화 중인 채널이 아닙니다."}

    def test_start_monitor(self, client):
        """Conductor 시작 (앱이 켜지면서 이미 시작돼 있다)"""
        response = client.post("/api/stream/monitor/start")

        assert response.status_code == 200
        assert response.json()["channels"] == 0

    def test_stop_monitor(self, client):
        """Conductor 중지"""
        response = client.post("/api/stream/monitor/stop")

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
