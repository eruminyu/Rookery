"""
test_api_stats.py
통계 API의 채널별 집계 테스트
"""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.engine.base import Platform
from app.engine.conductor import Conductor
from app.services.recorder import RecorderService
from app.store.repositories import LiveHistoryRepository


@pytest.fixture
def conductor() -> Conductor:
    return Conductor()


@pytest.fixture
def client(conductor, monkeypatch) -> TestClient:
    import app.main as main_mod

    service = RecorderService(conductor)
    monkeypatch.setattr(main_mod, "get_recorder_service", lambda: service)
    return TestClient(main_mod.app)


def _by_channel(client: TestClient) -> list[dict]:
    resp = client.get("/api/stats")
    assert resp.status_code == 200
    return resp.json()["live"]["by_channel"]


def _session(**fields) -> None:
    LiveHistoryRepository().add_session({
        "composite_key": "chzzk:abc",
        "platform": "chzzk",
        "channel_id": "abc",
        "channel_name": "스트리머",
        "duration_seconds": 60,
        "file_size_bytes": 10,
        **fields,
    })


def _detect(composite_key: str, days: int) -> None:
    for ago in range(days):
        day = (datetime.now() - timedelta(days=ago)).strftime("%Y-%m-%d")
        LiveHistoryRepository().record_detection(composite_key, day)


def test_recorded_channel_is_one_row_with_its_detections(client):
    for _ in range(2):
        _session()
    _detect("chzzk:abc", days=3)

    assert _by_channel(client) == [{
        "composite_key": "chzzk:abc",
        "platform": "chzzk",
        "channel_id": "abc",
        "channel_name": "스트리머",
        "session_count": 2,
        "total_duration_seconds": 120,
        "total_size_bytes": 20,
        "live_detected_count": 3,
    }]


@pytest.mark.parametrize("old", [
    # v1.0.0의 live_history.json에는 channel_id만 있었고, 이관하면 나머지는 빈 문자열이 된다.
    {"composite_key": "", "platform": ""},
    {"composite_key": "abc", "platform": ""},
    {"composite_key": "abc", "platform": "chzzk"},
    {"composite_key": "chzzk:abc", "platform": "", "channel_id": ""},
    {"composite_key": "", "platform": "", "channel_id": "chzzk:abc"},
])
def test_old_records_join_the_same_channel(client, old):
    _session(**old)
    _session()
    _detect("chzzk:abc", days=1)

    [row] = _by_channel(client)

    assert (row["composite_key"], row["channel_id"]) == ("chzzk:abc", "abc")
    assert (row["session_count"], row["total_duration_seconds"]) == (2, 120)
    assert row["live_detected_count"] == 1


def test_renamed_platform_joins_the_same_channel(client):
    _session(composite_key="twitter_spaces:user", platform="twitter_spaces", channel_id="user")
    _session(composite_key="x_spaces:user", platform="x_spaces", channel_id="user")

    [row] = _by_channel(client)

    assert (row["platform"], row["channel_id"], row["session_count"]) == ("x_spaces", "user", 2)


def test_same_id_on_other_platform_stays_separate(client):
    _session(composite_key="x_spaces:abc", platform="x_spaces")
    _session(composite_key="", platform="twitcasting")
    _session()
    _detect("x_spaces:abc", days=2)
    _detect("twitcasting:abc", days=5)

    rows = {row["composite_key"]: row for row in _by_channel(client)}

    assert {key: row["live_detected_count"] for key, row in rows.items()} == {
        "chzzk:abc": 0, "x_spaces:abc": 2, "twitcasting:abc": 5,
    }
    assert all(row["session_count"] == 1 and row["channel_id"] == "abc" for row in rows.values())


@pytest.mark.parametrize("composite_key", ["twitcasting:g:123", ""])
def test_id_containing_a_colon_is_not_cut(client, composite_key):
    _session(composite_key=composite_key, platform="twitcasting", channel_id="g:123")
    _detect("twitcasting:g:123", days=2)

    [row] = _by_channel(client)

    assert (row["platform"], row["channel_id"]) == ("twitcasting", "g:123")
    assert row["live_detected_count"] == 2


def test_detected_but_never_recorded_channel(client, conductor):
    conductor.add_channel("abc", platform=Platform.CHZZK)
    conductor._channels["chzzk:abc"].channel_name = "스트리머"
    _detect("chzzk:abc", days=2)
    _detect("youtube:@gone", days=1)

    rows = {row["composite_key"]: row for row in _by_channel(client)}

    assert rows["chzzk:abc"]["channel_id"] == "abc"
    assert rows["chzzk:abc"]["channel_name"] == "스트리머"
    assert rows["chzzk:abc"]["live_detected_count"] == 2
    assert rows["chzzk:abc"]["session_count"] == 0
    # 감시 목록에서 지운 채널은 이름을 알 수 없어 ID를 보여 준다.
    assert rows["youtube:@gone"]["channel_name"] == "@gone"


@pytest.mark.parametrize(("names", "expected"), [
    ((None, "스트리머"), "스트리머"),
    # 이름을 받기 전에 끝난 녹화는 이름 자리에 ID가 들어 있다.
    (("abc", "스트리머"), "스트리머"),
    (("스트리머", "새 이름"), "스트리머"),
    ((None, None), "abc"),
])
def test_channel_name_comes_from_a_record_that_has_one(client, names, expected):
    for name in names:
        _session(channel_name=name)

    [row] = _by_channel(client)

    assert row["channel_name"] == expected


def test_channels_are_sorted_by_session_count_and_totals_are_kept(client):
    _session(channel_id="one", composite_key="chzzk:one")
    for _ in range(3):
        _session()
    _detect("chzzk:zero", days=1)

    live = client.get("/api/stats").json()["live"]

    assert [row["channel_id"] for row in live["by_channel"]] == ["abc", "one", "zero"]
    assert live["total_sessions"] == 4
    assert live["total_duration_seconds"] == 240
    assert live["total_size_bytes"] == 40
