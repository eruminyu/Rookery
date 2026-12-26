"""
공용 pytest 픽스처.

앱은 실행한 PC의 설정과 파일을 그대로 쓴다. 격리하지 않으면 테스트를 한 번 돌리는 것만으로
사용자의 봇 토큰으로 Discord에 로그인하고, 실제 로그와 데이터에 기록이 남는다.

네 가지를 격리한다:
  1. .env — 읽지도 쓰지도 않는다.
  2. 저장소 — 전역 SQLite 싱글턴을 임시 DB로 교체한다.
  3. data/ — 앱 시작 과정이 옛 JSON 파일을 옮기므로 임시 폴더를 쓴다.
  4. logs/service.log — 파일을 열지 않는다.
"""

import logging
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.core import config

# 설정, 로그 파일, data/ 위치는 앱 모듈을 가져오는 순간 정해지므로 아래 import보다 먼저 바꾼다.
config.Settings.model_config["env_file"] = None

# 핸들러가 이미 있으면 앱이 로그 파일을 열지 않는다.
_logger = logging.getLogger("chzzk")
_logger.addHandler(logging.NullHandler())
_logger.setLevel(logging.INFO)

_data_dir = Path()
config.resolve_data_dir = lambda: _data_dir

import app.core.utils as core_utils  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.store.db import Database, set_database  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_database(tmp_path_factory):
    """테스트마다 빈 임시 DB를 전역 저장소로 주입하고, data/도 그 폴더로 돌린다."""
    global _data_dir
    _data_dir = tmp_path_factory.mktemp("store")
    database = Database(_data_dir / "test.db")
    database.connect()
    set_database(database)

    yield database

    database.close()
    set_database(None)


@pytest.fixture(autouse=True)
def isolated_env_file(tmp_path, monkeypatch):
    """.env 쓰기를 임시 파일로 돌린다.

    설정 API는 변경을 .env에 영속화하는데, 격리하지 않으면 테스트를 한 번
    돌리는 것만으로 사용자의 실제 설정(토큰, 경로 등)이 덮어써진다.
    """
    monkeypatch.setattr(core_utils, "_get_env_path", lambda: tmp_path / ".env")
    yield


@pytest.fixture(autouse=True)
def restore_settings():
    """테스트가 바꾼 Settings 싱글턴 값을 원래대로 되돌린다.

    get_settings()는 lru_cache라 프로세스 전역에서 같은 인스턴스를 공유하므로,
    한 테스트의 변경이 다음 테스트로 새어나간다.
    """
    settings = get_settings()
    snapshot = settings.model_dump()

    yield

    # 인증 저장 API는 get_settings 캐시를 비운다. 그 뒤에 만들어진 인스턴스도 되돌려야 한다.
    for target in (settings, get_settings()):
        for key, value in snapshot.items():
            try:
                setattr(target, key, value)
            except (AttributeError, ValueError):
                # 계산된 속성 등 되돌릴 수 없는 항목은 건너뛴다.
                pass


@pytest.fixture(autouse=True)
def no_rclone_download(monkeypatch):
    """업로드는 rclone이 없으면 실제 bin/ 폴더에 30MB를 내려받는다. 테스트가 그러지 않게 막는다."""
    monkeypatch.setattr(
        "app.services.uploads.install_rclone",
        AsyncMock(side_effect=AssertionError("테스트가 rclone을 내려받으려 했습니다.")),
    )


class _OfflinePlatform:
    """모든 채널이 방송 중이 아니라고 답하는 플랫폼."""

    async def check_live_status(self, channel_id: str) -> dict:
        return {"is_live": False, "channel_name": None, "title": None}

    def get_stream_url(self, channel_id: str) -> str:
        return f"https://example.com/{channel_id}"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """앱을 실제로 시작한 클라이언트. 방송 플랫폼과 GitHub에는 접속하지 않는다."""
    from app.engine.conductor import Conductor
    from app.engine.updater import UpdaterService
    from app.main import app

    monkeypatch.setattr(Conductor, "_get_engine", lambda self, platform: _OfflinePlatform())
    monkeypatch.setattr(UpdaterService, "start", AsyncMock())
    get_settings().download_dir = str(tmp_path / "recordings")
    with TestClient(app) as running:
        yield running
