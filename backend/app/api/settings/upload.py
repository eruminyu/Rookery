"""Google Drive 업로드 설정."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.rclone import RcloneError
from app.core.utils import update_env_file as _update_env_file

from app.api.settings._shared import (
    SETTINGS_PREFIX,
    SETTINGS_TAGS,
    env_write_errors,
    reject_unsavable_text,
)


router = APIRouter(prefix=SETTINGS_PREFIX, tags=SETTINGS_TAGS)


class UploadSettingsUpdateRequest(BaseModel):
    """Google Drive 업로드 설정 업데이트 요청."""

    model_config = ConfigDict(str_strip_whitespace=True)

    upload_enabled: Optional[bool] = Field(None, description="업로드 사용 여부")
    upload_remote: Optional[str] = Field(None, description="rclone에 등록한 Google Drive 이름 (예: gdrive:Rookery). 비우면 앱에서 로그인한 계정을 쓴다.")
    upload_daily_limit_gb: Optional[int] = Field(None, ge=0, le=100000, description="24시간 동안 보낼 최대 용량 (GB, 0=무제한)")
    upload_max_speed: Optional[int] = Field(None, ge=0, le=1000, description="최대 업로드 속도 (MB/s, 0=무제한)")


@router.put("/upload", summary="Google Drive 업로드 설정 업데이트")
async def update_upload_settings(req: UploadSettingsUpdateRequest):
    """업로드 설정을 업데이트합니다.

    업로드를 켜거나 저장소를 바꿀 때는 그 Drive에 로그인되는지 먼저 확인하고, 안 되면 아무것도 바꾸지 않습니다.
    """
    from app.main import get_upload_service

    reject_unsavable_text(req)
    settings = get_settings()
    changes = req.model_dump(exclude_none=True)

    remote = changes.get("upload_remote", settings.upload_remote)
    if changes.get("upload_enabled", settings.upload_enabled) and (
        not settings.upload_enabled or remote != settings.upload_remote
    ):
        try:
            await get_upload_service().check_remote(remote)
        except RcloneError as e:
            raise HTTPException(status_code=400, detail=str(e))

    for name, value in changes.items():
        setattr(settings, name, value)
    get_upload_service().settings_changed()

    with env_write_errors():
        _update_env_file({
            name.upper(): str(value).lower() if isinstance(value, bool) else str(value)
            for name, value in changes.items()
        })

    return {
        "message": "업로드 설정이 업데이트되었습니다.",
        "settings": {
            "upload_enabled": settings.upload_enabled,
            "upload_remote": settings.upload_remote,
            "upload_daily_limit_gb": settings.upload_daily_limit_gb,
            "upload_max_speed": settings.upload_max_speed,
        },
    }
