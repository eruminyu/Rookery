"""
test_api_settings.py
설정 API 엔드포인트 통합 테스트 (FastAPI TestClient)
"""


class TestSettingsAPI:
    """Settings API 엔드포인트 테스트"""

    def test_get_settings(self, client):
        """설정 조회"""
        response = client.get("/api/settings")

        assert response.status_code == 200
        # 화면과 이미 배포된 exe가 읽는 필드
        assert {
            "app_name", "download_dir", "ffmpeg_path", "monitor_interval", "host", "port",
            "authenticated", "discord_bot_configured", "keep_download_parts",
            "max_record_retries", "live_format", "vod_format", "recording_quality",
            "vod_max_concurrent", "vod_default_quality", "vod_max_speed",
            "chat_archive_enabled", "discord_notification_channel_id",
        } <= set(response.json())

    def test_update_cookies(self, client):
        """쿠키 업데이트"""
        payload = {
            "nid_aut": "test_aut_value",
            "nid_ses": "test_ses_value",
        }

        response = client.put("/api/settings/cookies", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["authenticated"] is True

    def test_update_download_settings(self, client):
        """다운로드 설정 업데이트"""
        payload = {
            "keep_download_parts": True,
            "max_record_retries": 5,
        }

        response = client.put("/api/settings/download", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["settings"]["keep_download_parts"] is True
        assert data["settings"]["max_record_retries"] == 5

    def test_update_general_settings(self, client, tmp_path):
        """일반 설정 업데이트"""
        payload = {
            "download_dir": str(tmp_path / "test_recordings"),
            "monitor_interval": 60,
            "live_format": "mp4",
            "recording_quality": "1080p",
        }

        response = client.put("/api/settings/general", json=payload)

        assert response.status_code == 200
        assert "message" in response.json()
        saved = client.get("/api/settings").json()
        assert {key: saved[key] for key in payload} == payload

    def test_update_vod_settings(self, client):
        """VOD 설정 업데이트"""
        payload = {
            "vod_max_concurrent": 5,
            "vod_default_quality": "720p",
            "vod_max_speed": 10,
        }

        response = client.put("/api/settings/vod", json=payload)

        assert response.status_code == 200
        assert "message" in response.json()
        saved = client.get("/api/settings").json()
        assert {key: saved[key] for key in payload} == payload

    def test_update_chat_settings(self, client):
        """채팅 설정 업데이트"""
        response = client.put("/api/settings/chat", json={"chat_archive_enabled": False})

        assert response.status_code == 200
        assert "message" in response.json()
        assert client.get("/api/settings").json()["chat_archive_enabled"] is False

    def test_update_discord_settings(self, client):
        """Discord 설정 업데이트"""
        payload = {
            "discord_bot_token": "test_bot_token",
            "discord_notification_channel_id": "123456789",
        }

        response = client.put("/api/settings/discord", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["settings"]["discord_notification_channel_id"] == "123456789"
        assert "test_bot_token" not in response.text

    def test_test_cookies_without_cookies(self, client):
        """쿠키 테스트 (쿠키 미설정 시)"""
        response = client.post("/api/settings/cookies/test")

        assert response.status_code == 400
        assert "쿠키" in response.json()["detail"]

    def test_update_cookies_empty_values(self, client):
        """빈 값으로 쿠키 업데이트 (인증 해제)"""
        client.put("/api/settings/cookies", json={"nid_aut": "a", "nid_ses": "b"})

        response = client.put("/api/settings/cookies", json={"nid_aut": "", "nid_ses": ""})

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["authenticated"] is False
