"""
Rookery: Uploads API Router
Google Drive 업로드 현황 조회와 조작. 설정은 app/api/settings/upload.py에 있다.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core.config import get_settings
from app.services.uploads import UploadService
from app.store.repositories import UploadState

router = APIRouter(prefix="/api/uploads", tags=["Uploads"])


def _service() -> UploadService:
    from app.main import get_upload_service

    return get_upload_service()


@router.get("", summary="업로드 현황")
async def get_upload_status():
    """보내는 중인 파일, 24시간 사용량, 상태별 파일 수를 반환합니다."""
    return _service().get_status()


@router.get("/files", summary="업로드할 파일 목록")
async def list_upload_files(
    state: UploadState = Query(..., description="조회할 상태"),
    limit: int = Query(50, ge=1, le=1000, description="최대 개수"),
):
    """상태가 같은 파일들을 반환합니다. 끝난 것은 최근 순, 나머지는 올릴 순서입니다."""
    return _service().list_files(state, limit)


@router.post("/scan", summary="저장 폴더 다시 확인")
async def scan_storage():
    """저장 폴더에서 아직 올리지 않은 영상을 찾아 대기열에 넣습니다."""
    if not get_settings().upload_enabled:
        raise HTTPException(status_code=409, detail="업로드가 꺼져 있습니다.")
    return {"added": await _service().scan()}


@router.post("/pause", summary="업로드 일시정지")
async def pause_uploads():
    """보내던 파일을 멈춥니다. 앱을 다시 켜도 다시 시작할 때까지 멈춰 있습니다."""
    _service().pause()
    return _service().get_status()


@router.post("/resume", summary="업로드 다시 시작")
async def resume_uploads():
    """일시정지했거나 문제가 생겨 멈춘 업로드를 다시 시작합니다."""
    _service().resume()
    return _service().get_status()


@router.post("/{upload_id}/retry", summary="실패한 파일 다시 시도")
async def retry_upload(upload_id: int):
    """하루 뒤로 미뤄 둔 파일을 바로 다시 올립니다."""
    if not _service().retry(upload_id):
        raise HTTPException(status_code=404, detail="실패한 업로드를 찾을 수 없습니다.")
    return _service().get_status()
