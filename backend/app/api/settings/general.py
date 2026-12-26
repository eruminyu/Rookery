"""일반 설정 — 저장 경로, 감시 주기, 녹화 형식, 그리고 전체 설정 조회."""

from __future__ import annotations

from pathlib import Path
from typing import Optional
import os
import platform
import string

from fastapi import APIRouter, HTTPException, Query

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.utils import update_env_file as _update_env_file

from app.services.drive_account import account_config, can_log_in
from app.services.notifications import KIND_LABELS

from app.api.settings._shared import (
    SETTINGS_PREFIX,
    SETTINGS_TAGS,
    VALID_FORMATS,
    VALID_QUALITIES,
    _csv_to_list,
    env_write_errors,
    reject_unsavable_text,
)


# ── 요청 스키마 ──────────────────────────────────────────

router = APIRouter(prefix=SETTINGS_PREFIX, tags=SETTINGS_TAGS)


class GeneralSettingsUpdateRequest(BaseModel):
    """일반 설정 업데이트 요청."""

    # Windows는 폴더를 만들 때만 끝 공백을 지우므로, 공백이 남은 경로 안에는 파일을 만들지 못한다.
    model_config = ConfigDict(str_strip_whitespace=True)

    download_dir: Optional[str] = Field(None, description="녹화 저장 경로")
    monitor_interval: Optional[int] = Field(None, ge=5, le=300, description="감시 주기 (초)")
    live_format: Optional[str] = Field(None, description="라이브 녹화 포맷 (ts, mkv, mp4)")
    recording_quality: Optional[str] = Field(None, description="녹화 품질 (best, 1080p, 720p, 480p)")
    split_download_dirs: Optional[bool] = Field(None, description="분할 저장 경로 사용 여부")
    vod_chzzk_dir: Optional[str] = Field(None, description="치지직 VOD/클립 저장 경로 (빈 문자열=기본 경로 사용)")
    vod_external_dir: Optional[str] = Field(None, description="외부 URL 저장 경로 (빈 문자열=기본 경로 사용)")


@router.get("", summary="현재 설정 조회")
@router.get("/", include_in_schema=False)
async def get_current_settings():
    """현재 애플리케이션 설정을 조회합니다 (민감정보 마스킹)."""
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "download_dir": settings.download_dir,
        "ffmpeg_path": settings.ffmpeg_path,
        "monitor_interval": settings.monitor_interval,
        "host": settings.host,
        "port": settings.port,
        "authenticated": bool(settings.nid_aut and settings.nid_ses),
        "discord_bot_configured": bool(settings.discord_bot_token),
        "keep_download_parts": settings.keep_download_parts,
        "max_record_retries": settings.max_record_retries,
        "live_format": settings.live_format,
        "vod_format": settings.vod_format,
        "recording_quality": settings.recording_quality,
        # VOD 설정
        "vod_max_concurrent": settings.vod_max_concurrent,
        "vod_default_quality": settings.vod_default_quality,
        "vod_max_speed": settings.vod_max_speed,
        # 채팅 설정
        "chat_archive_enabled": settings.chat_archive_enabled,
        # Discord 설정
        "discord_notification_channel_id": settings.discord_notification_channel_id,
        "discord_command_user_ids": settings.discord_command_user_ids,
        "discord_command_channel_id": settings.discord_command_channel_id,
        # 알림 설정 (Webhook URL은 토큰과 동등한 비밀값이므로 설정 여부만 노출)
        "discord_webhook_configured": bool(settings.discord_webhook_url),
        "discord_notify_events": _csv_to_list(settings.discord_notify_events) or ["all"],
        "discord_mention_events": _csv_to_list(settings.discord_mention_events),
        "discord_mention_target": settings.discord_mention_target,
        "discord_notify_ttl": settings.discord_notify_ttl,
        "notification_kinds": [
            {"value": kind.value, "label": label}
            for kind, label in KIND_LABELS.items()
        ],
        # 분할 저장 경로
        "split_download_dirs": settings.split_download_dirs,
        "vod_chzzk_dir": settings.vod_chzzk_dir,
        "vod_external_dir": settings.vod_external_dir,
        # Google Drive 업로드
        "upload_enabled": settings.upload_enabled,
        "upload_remote": settings.upload_remote,
        "upload_daily_limit_gb": settings.upload_daily_limit_gb,
        "upload_max_speed": settings.upload_max_speed,
        # 로그인할 수 없는 버전이면 화면은 rclone에 등록한 이름만 묻는다. 이미 연결한 계정은 해제할 수 있게 보여 준다.
        "upload_login_available": can_log_in() or account_config().exists(),
        # TwitCasting 인증 (설정 여부만 — 실제 값은 노출 안 함)
        "twitcasting_client_id": "***" if settings.twitcasting_client_id else None,
        "twitcasting_client_secret": None,
        # X Spaces 인증
        "x_cookie_file": settings.x_cookie_file,
        # YouTube 인증
        "youtube_cookie_file": settings.youtube_cookie_file,
    }


@router.put("/general", summary="일반 설정 업데이트")
async def update_general_settings(req: GeneralSettingsUpdateRequest):
    """일반 설정(저장 경로, 감시 주기, 포맷, 품질)을 업데이트합니다."""
    reject_unsavable_text(req)
    settings = get_settings()
    env_updates: dict[str, str] = {}

    # ── download_dir ──
    if req.download_dir is not None:
        dir_path = Path(req.download_dir)
        try:
            dir_path.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise HTTPException(
                status_code=400,
                detail=f"저장 경로를 생성할 수 없습니다: {e}",
            )
        settings.download_dir = req.download_dir
        env_updates["DOWNLOAD_DIR"] = req.download_dir

    # ── monitor_interval ──
    if req.monitor_interval is not None:
        settings.monitor_interval = req.monitor_interval
        env_updates["MONITOR_INTERVAL"] = str(req.monitor_interval)

    # ── live_format ──
    if req.live_format is not None:
        fmt = req.live_format.lower()
        if fmt not in VALID_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"지원하지 않는 포맷입니다. 사용 가능: {', '.join(VALID_FORMATS)}",
            )
        settings.live_format = fmt
        env_updates["LIVE_FORMAT"] = fmt

    # ── recording_quality ──
    if req.recording_quality is not None:
        quality = req.recording_quality.lower()
        if quality not in VALID_QUALITIES:
            raise HTTPException(
                status_code=400,
                detail=f"지원하지 않는 품질입니다. 사용 가능: {', '.join(VALID_QUALITIES)}",
            )
        settings.recording_quality = quality
        env_updates["RECORDING_QUALITY"] = quality

    # ── split_download_dirs ──
    if req.split_download_dirs is not None:
        settings.split_download_dirs = req.split_download_dirs
        env_updates["SPLIT_DOWNLOAD_DIRS"] = str(req.split_download_dirs).lower()

    # ── vod_chzzk_dir ──
    if req.vod_chzzk_dir is not None:
        if req.vod_chzzk_dir:
            try:
                Path(req.vod_chzzk_dir).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise HTTPException(
                    status_code=400,
                    detail=f"치지직 VOD 저장 경로를 생성할 수 없습니다: {e}",
                )
        settings.vod_chzzk_dir = req.vod_chzzk_dir
        env_updates["VOD_CHZZK_DIR"] = req.vod_chzzk_dir

    # ── vod_external_dir ──
    if req.vod_external_dir is not None:
        if req.vod_external_dir:
            try:
                Path(req.vod_external_dir).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise HTTPException(
                    status_code=400,
                    detail=f"외부 다운로드 저장 경로를 생성할 수 없습니다: {e}",
                )
        settings.vod_external_dir = req.vod_external_dir
        env_updates["VOD_EXTERNAL_DIR"] = req.vod_external_dir

    # .env 영구 저장
    if env_updates:
        with env_write_errors():
            _update_env_file(env_updates)

    return {
        "message": "설정이 업데이트되었습니다.",
        "settings": {
            "download_dir": settings.download_dir,
            "monitor_interval": settings.monitor_interval,
            "live_format": settings.live_format,
            "recording_quality": settings.recording_quality,
            "split_download_dirs": settings.split_download_dirs,
            "vod_chzzk_dir": settings.vod_chzzk_dir,
            "vod_external_dir": settings.vod_external_dir,
        },
    }


@router.get("/browse-dirs", summary="디렉토리 탐색")
async def browse_dirs(
    path: str = Query("", description="탐색할 디렉토리 경로. 비어있으면 드라이브 루트 목록 반환"),
):
    """서버 파일시스템의 디렉토리 목록을 반환합니다.

    - path가 비어있으면: Windows 드라이브 루트 목록 반환 (C:\\, D:\\ 등)
    - path가 주어지면: 해당 경로의 하위 폴더 목록 반환
    """
    if not path:
        if platform.system() == "Windows":
            drives = [
                f"{c}:\\"
                for c in string.ascii_uppercase
                if os.path.exists(f"{c}:\\")
            ]
            return {
                "current": "",
                "parent": None,
                "dirs": [{"name": d, "path": d} for d in drives],
            }
        else:
            # Linux/Docker: 가상 파일시스템 제외하고 실제 디렉토리만 탐색
            SKIP_DIRS = {"/proc", "/sys", "/dev", "/run", "/snap"}
            root = Path("/")
            dirs = []
            try:
                for entry in sorted(root.iterdir()):
                    if not entry.is_dir() or str(entry) in SKIP_DIRS:
                        continue
                    dirs.append({"name": entry.name, "path": str(entry)})
            except OSError:
                pass
            return {"current": "/", "parent": None, "dirs": dirs}

    target = Path(path).resolve()
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"디렉토리를 찾을 수 없습니다: {path}")

    # 상위 경로 계산:
    # Windows 드라이브 루트(C:\): parent가 자기 자신 → None 처리
    if target.parent == target:
        # 이미 드라이브 루트
        parent_path = None
    else:
        parent_path = str(target.parent)

    # 하위 폴더 목록 (접근 불가 폴더 스킵)
    sub_dirs = []
    try:
        for entry in sorted(target.iterdir()):
            if not entry.is_dir():
                continue
            sub_dirs.append({"name": entry.name, "path": str(entry)})
    except OSError:
        pass

    return {
        "current": str(target),
        "parent": parent_path,
        "dirs": sub_dirs,
    }
