"""
test_api_vod.py
VOD API 엔드포인트 통합 테스트 (FastAPI TestClient)
"""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import yt_dlp

from app.core.config import Settings


@pytest.fixture
def unsupported_site(monkeypatch):
    """어떤 주소든 yt-dlp가 지원하지 않는 사이트로 답한다. 실제로 접속하지 않기 위해서다."""

    def refuse(self, url, *args, **kwargs):
        raise yt_dlp.utils.DownloadError(f"Unsupported URL: {url}")

    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", refuse)


class TestVodAPI:
    """VOD API 엔드포인트 테스트"""

    def test_get_vod_status(self, client):
        """VOD 전체 상태 조회"""
        response = client.get("/api/vod/status")

        assert response.status_code == 200
        assert response.json() == {
            "tasks": [], "active_count": 0, "queued_count": 0, "total_count": 0,
        }

    def test_get_vod_task_status_nonexistent(self, client):
        """존재하지 않는 task_id 조회"""
        assert client.get("/api/vod/status/nonexistent_task_id").status_code == 404

    def test_cancel_vod_nonexistent(self, client):
        """존재하지 않는 VOD 다운로드 취소"""
        assert client.post("/api/vod/nonexistent_task_id/cancel").status_code == 404

    def test_pause_vod_nonexistent(self, client):
        """존재하지 않는 VOD 다운로드 일시정지"""
        assert client.post("/api/vod/nonexistent_task_id/pause").status_code == 404

    def test_resume_vod_nonexistent(self, client):
        """존재하지 않는 VOD 다운로드 재개"""
        assert client.post("/api/vod/nonexistent_task_id/resume").status_code == 404

    def test_retry_vod_nonexistent(self, client):
        """존재하지 않는 VOD 다운로드 재시도"""
        response = client.post("/api/vod/nonexistent_task_id/retry")

        assert response.status_code == 400
        assert response.json()["detail"] == "작업을 찾을 수 없습니다."

    def test_reorder_vod_tasks_empty(self, client):
        """빈 작업 목록 재정렬"""
        response = client.post("/api/vod/reorder", json={"task_ids": []})

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["count"] == 0

    def test_clear_completed_vod_tasks(self, client):
        """완료된 VOD 작업 일괄 삭제"""
        response = client.post("/api/vod/clear-completed")

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["deleted_count"] == 0
        assert data["remaining_count"] == 0

    def test_open_vod_file_location_nonexistent(self, client):
        """존재하지 않는 VOD 파일 위치 열기"""
        assert client.post("/api/vod/nonexistent_task_id/open-location").status_code == 404

    def test_vod_info_invalid_url(self, client, unsupported_site):
        """잘못된 URL로 VOD 정보 조회"""
        response = client.post("/api/vod/info", json={"url": "https://invalid-url.com"})

        assert response.status_code == 400
        assert "Unsupported URL" in response.json()["detail"]

    def test_download_vod_invalid_url(self, client, unsupported_site, monkeypatch):
        """잘못된 URL은 목록에 추가된 뒤 이유와 함께 실패로 표시된다."""
        # 재시도 사이의 대기(3초, 6초)를 없앤다. 앱이 함께 돌고 있어 asyncio.sleep 자체는 바꾸지 않는다.
        no_wait = SimpleNamespace(**{**vars(asyncio), "sleep": AsyncMock()})
        monkeypatch.setattr("app.engine.vod.asyncio", no_wait)
        # ffmpeg가 없는 PC에서는 사이트에 물어보기도 전에 다른 이유로 실패한다.
        monkeypatch.setattr(Settings, "resolve_ffmpeg_path", lambda self: "ffmpeg")
        payload = {"url": "https://invalid-url.com", "quality": "best"}

        response = client.post("/api/vod/download", json=payload)

        assert response.status_code == 200
        task_id = response.json()["task_id"]
        deadline = time.monotonic() + 20
        while (task := client.get(f"/api/vod/status/{task_id}").json())["state"] != "error":
            assert time.monotonic() < deadline, f"실패로 바뀌지 않았습니다: {task['state']}"
            time.sleep(0.05)
        assert "Unsupported URL" in task["error_message"]
