"""
Rookery: Stats API Router
라이브 녹화 및 VOD 다운로드 통계를 집계하여 반환하고, 녹화 이력을 지운다.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.engine.base import Platform
from app.store.repositories import LiveHistoryRepository, VodRepository

router = APIRouter(prefix="/api/stats", tags=["Stats"])

#: 이름이 바뀌기 전의 플랫폼 값. 그때 저장한 기록에는 이 값이 남아 있다.
_RENAMED_PLATFORMS = {"twitter_spaces": Platform.X_SPACES.value}
_PLATFORM_PREFIXES = {p.value for p in Platform} | set(_RENAMED_PLATFORMS)


def _split_key(key: str) -> tuple[str, str]:
    """'플랫폼:ID'를 나눈다.

    TwitCasting ID(`g:123`)에도 ':'가 들어가므로 앞부분이 플랫폼 이름일 때만 떼어 낸다.
    """
    prefix, _, rest = key.partition(":")
    return (prefix, rest) if prefix in _PLATFORM_PREFIXES and rest else ("", key)


def _channel_of(entry: dict) -> tuple[str, str]:
    """기록이 가리키는 채널을 (플랫폼, ID)로 통일한다.

    멀티 플랫폼을 지원하기 전의 기록에는 치지직 ID만 있어서, 저장된 값을 그대로
    비교하면 같은 채널이 여러 줄로 나뉜다.
    """
    key_platform, key_id = _split_key(entry.get("composite_key") or "")
    id_platform, channel_id = _split_key(entry.get("channel_id") or key_id or "unknown")
    platform = key_platform or id_platform or entry.get("platform") or Platform.CHZZK.value
    return _RENAMED_PLATFORMS.get(platform, platform), channel_id


def _recent_first(sessions: list[dict]) -> list[dict]:
    return sorted(sessions, key=lambda session: session.get("ended_at") or "", reverse=True)


class DeleteSessionsRequest(BaseModel):
    """녹화 이력 삭제 요청."""

    ids: list[int] = Field(..., min_length=1, description="지울 녹화 이력의 id")


@router.get("/sessions", summary="녹화 이력 조회")
async def list_recorded_sessions(limit: int = Query(50, ge=1, description="최대 개수")):
    """녹화 이력을 최근 것부터 반환합니다."""
    sessions = _recent_first(LiveHistoryRepository().list_sessions())
    return {"sessions": sessions[:limit], "total": len(sessions)}


@router.post("/sessions/delete", summary="녹화 이력 삭제")
async def delete_recorded_sessions(req: DeleteSessionsRequest):
    """선택한 녹화 이력을 지웁니다. 녹화 파일은 그대로 두며, 합계에서는 빠집니다."""
    return {"deleted": LiveHistoryRepository().delete_sessions(req.ids)}


@router.delete("/channels/{composite_key:path}", summary="채널 기록 삭제")
async def delete_channel_records(composite_key: str):
    """채널 하나의 녹화 이력과 라이브 감지 기록을 모두 지웁니다. 녹화 파일은 그대로 둡니다."""
    repository = LiveHistoryRepository()

    def belongs(entry: dict) -> bool:
        return ":".join(_channel_of(entry)) == composite_key

    deleted = repository.delete_sessions(
        [session["id"] for session in repository.list_sessions() if belongs(session)]
    )
    repository.delete_detections(
        [key for key in repository.detected_keys() if belongs({"composite_key": key})]
    )
    return {"deleted": deleted}


@router.get("", summary="통계 대시보드 데이터 조회")
@router.get("/", include_in_schema=False)
async def get_stats():
    """라이브 녹화 이력, VOD 다운로드 이력, 저장소 사용량을 집계하여 반환합니다."""
    from app.main import get_recorder_service

    settings = get_settings()

    # ── RecorderService에서 Conductor/VodEngine 접근 ──
    try:
        service = get_recorder_service()
        conductor = service._conductor
        vod_engine = service._vod_engine
    except RuntimeError:
        conductor = None
        vod_engine = None

    # ── 라이브 이력 집계 ──────────────────────────────

    live_history: list[dict] = []
    if conductor is not None:
        live_history = conductor.get_live_history()
    else:
        # 서버 미초기화 상태에서도 저장소에서 직접 읽는다.
        try:
            live_history = LiveHistoryRepository().list_sessions()
        except Exception:
            live_history = []

    # 채널별 집계
    channel_live: dict[tuple[str, str], dict] = {}

    def row_of(entry: dict) -> dict:
        platform, channel_id = _channel_of(entry)
        return channel_live.setdefault((platform, channel_id), {
            "composite_key": f"{platform}:{channel_id}",
            "platform": platform,
            "channel_id": channel_id,
            "channel_name": channel_id,
            "session_count": 0,
            "total_duration_seconds": 0,
            "total_size_bytes": 0,
            "live_detected_count": 0,
        })

    for entry in live_history:
        row = row_of(entry)
        row["session_count"] += 1
        row["total_duration_seconds"] += entry.get("duration_seconds", 0)
        row["total_size_bytes"] += entry.get("file_size_bytes", 0)
        # 이름을 받기 전에 끝난 녹화는 이름 대신 ID가 저장돼 있다.
        if row["channel_name"] == row["channel_id"]:
            row["channel_name"] = entry.get("channel_name") or row["channel_id"]

    if conductor is not None:
        # 라이브 감지 횟수 (최근 30일, 하루 1회). 녹화한 적이 없는 채널도 포함한다.
        for composite_key, count in conductor.get_live_detections().items():
            row_of({"composite_key": composite_key})["live_detected_count"] += count

        for channel in conductor.get_all_status():
            row = channel_live.get(_channel_of(channel))
            if row and row["channel_name"] == row["channel_id"]:
                row["channel_name"] = channel["channel_name"] or row["channel_id"]

    # 세션 수 기준 내림차순 정렬
    by_channel = sorted(
        channel_live.values(),
        key=lambda x: x["session_count"],
        reverse=True,
    )

    live_total_duration = sum(e.get("duration_seconds", 0) for e in live_history)
    live_total_size = sum(e.get("file_size_bytes", 0) for e in live_history)

    recent_sessions = _recent_first(live_history)[:10]

    # ── VOD 이력 집계 ─────────────────────────────────

    try:
        vod_history: list[dict] = VodRepository().list_all()
    except Exception:
        vod_history = []

    completed_vod = [v for v in vod_history if v.get("state") == "completed"]
    vod_total_size = 0  # VOD 이력에는 file_size 없음

    # URL로 chzzk/external 분류
    chzzk_count = sum(1 for v in completed_vod if "chzzk.naver.com" in v.get("url", ""))
    external_count = len(completed_vod) - chzzk_count

    # ── 저장소 사용량 ─────────────────────────────────

    storage: dict = {
        "download_dir": settings.download_dir,
        "used_bytes": 0,
        "total_bytes": 0,
        "free_bytes": 0,
    }

    download_path = Path(settings.download_dir)
    if download_path.exists():
        try:
            usage = shutil.disk_usage(str(download_path))
            storage["used_bytes"] = usage.used
            storage["total_bytes"] = usage.total
            storage["free_bytes"] = usage.free
        except Exception:
            pass

    return {
        "live": {
            "total_duration_seconds": live_total_duration,
            "total_size_bytes": live_total_size,
            "total_sessions": len(live_history),
            "by_channel": by_channel,
        },
        "vod": {
            "total_completed": len(completed_vod),
            "total_size_bytes": vod_total_size,
            "by_type": {
                "chzzk": chzzk_count,
                "external": external_count,
            },
        },
        "storage": storage,
        "recent_sessions": recent_sessions,
    }
