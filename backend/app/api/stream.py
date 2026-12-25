"""
Rookery: Stream API Router
라이브 채널 관리 및 녹화 제어 엔드포인트.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.utils import extract_channel_id
from app.engine.base import Platform
from app.engine.conductor import Conductor

router = APIRouter(prefix="/api/stream", tags=["Stream"])


def _to_composite_key(raw: str, strict: bool = False) -> str:
    """URL 경로에서 받은 channel_id를 composite_key로 변환한다.

    - 이미 'platform:channel_id' 형식이면 그대로 반환 (멀티플랫폼 키)
    - ':' 없는 레거시 순수 ID면 chzzk composite_key로 감싼다
    - chzzk URL 형식도 extract_channel_id로 ID만 추출 후 chzzk 키로 변환
    - 채널 주소가 아니면 받은 값을 그대로 감싸 '없는 채널'로 처리되게 한다.
      strict면 ValueError를 낸다.
    """
    # 새 플랫폼이 추가돼도 접두사 누락으로 chzzk 키가 덧붙지 않도록 Platform enum 전체를 검사한다.
    for platform in Platform:
        if raw.startswith(f"{platform.value}:"):
            return raw
    # 레거시: 순수 chzzk ID 또는 chzzk URL
    try:
        channel_id = extract_channel_id(raw)
    except ValueError:
        if strict:
            raise
        channel_id = raw
    return Conductor.make_composite_key(Platform.CHZZK, channel_id)


def _registered_channel_id(service, raw: str) -> str:
    """삭제·토글 요청이 가리키는 치지직 채널 ID를 찾는다.

    주소를 잘못 해석하던 버전이 남긴 채널(`videos`, 주소 전체 등)도 지울 수 있어야 하므로
    받은 값이 그대로 등록돼 있으면 해석하지 않는다.
    """
    raw_key = Conductor.make_composite_key(Platform.CHZZK, raw)
    if any(channel["composite_key"] == raw_key for channel in service.get_channels()):
        return raw
    try:
        return extract_channel_id(raw)
    except ValueError:
        return raw


# ── 요청 스키마 ──────────────────────────────────────────

class AddChannelRequest(BaseModel):
    """채널 추가 요청."""

    channel_id: str = Field(..., description="치지직 채널 ID")
    auto_record: bool = Field(True, description="방송 시작 시 자동 녹화 여부")


# ── 채널 관리 ────────────────────────────────────────────

@router.post("/channels", summary="감시 채널 추가")
async def add_channel(req: AddChannelRequest):
    """감시할 채널을 등록합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()

    try:
        channel_id = extract_channel_id(req.channel_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return service.add_channel(channel_id, req.auto_record)


@router.delete("/channels/{channel_id:path}", summary="채널 제거")
async def remove_channel(channel_id: str):
    """채널을 감시 목록에서 제거합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()

    channel_id = _registered_channel_id(service, channel_id)
    return await service.remove_channel(channel_id)


@router.get("/channels", summary="채널 목록 조회")
async def list_channels():
    """등록된 모든 채널과 상태를 조회합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()
    return service.get_channels()


@router.patch("/channels/{channel_id:path}/auto-record", summary="자동 녹화 토글")
async def toggle_auto_record(channel_id: str):
    """채널의 자동 녹화 설정을 ON/OFF 토글합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()

    channel_id = _registered_channel_id(service, channel_id)
    # 레거시 라우터는 순수 ID로 오므로 chzzk composite key로 변환
    composite_key = Conductor.make_composite_key(Platform.CHZZK, channel_id)

    try:
        return await service.toggle_auto_record(composite_key)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── 녹화 제어 ────────────────────────────────────────────

@router.post("/record/{channel_id:path}/start", summary="수동 녹화 시작")
async def start_recording(channel_id: str):
    """특정 채널의 녹화를 수동으로 시작합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()

    # composite_key 형식(platform:id)이면 그대로 사용, 레거시 순수 ID면 chzzk으로 처리
    try:
        # 등록되지 않은 채널도 녹화를 시도하므로 채널이 아닌 주소는 여기서 거부한다.
        composite_key = _to_composite_key(channel_id, strict=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        return await service.start_recording(composite_key)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/record/{channel_id:path}/stop", summary="녹화 중지")
async def stop_recording(channel_id: str):
    """특정 채널의 녹화를 중지합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()

    # composite_key 형식(platform:id)이면 그대로 사용, 레거시 순수 ID면 chzzk으로 처리
    composite_key = _to_composite_key(channel_id)

    try:
        return await service.stop_recording(composite_key)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/record/stop-all", summary="모든 녹화 중지")
async def stop_all_recordings():
    """현재 진행 중인 모든 채널의 녹화를 중지합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()
    try:
        return await service.stop_all_recordings()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Conductor 제어 ───────────────────────────────────────

@router.post("/monitor/start", summary="전체 감시 시작")
async def start_monitoring():
    """등록된 모든 채널의 감시를 시작합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()
    return await service.start_monitoring()


@router.post("/monitor/stop", summary="전체 감시 중지")
async def stop_monitoring():
    """모든 감시 및 녹화를 중지합니다."""
    from app.main import get_recorder_service

    service = get_recorder_service()
    return await service.stop_monitoring()
