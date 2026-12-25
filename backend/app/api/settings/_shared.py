"""설정 라우터들이 함께 쓰는 헬퍼와 허용값."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Optional

from fastapi import HTTPException
from pydantic import BaseModel

from app.core.utils import ensure_env_safe

# 라우터 넷이 같은 prefix를 쓴다. 각 파일에 문자열을 박아두면 한쪽만 바뀌어 어긋난다.
SETTINGS_PREFIX = "/api/settings"
SETTINGS_TAGS = ["Settings"]


VALID_FORMATS = {"ts", "mp4", "mkv"}
VALID_QUALITIES = {"best", "1080p", "720p", "480p"}


def reject_unsavable_text(req: BaseModel) -> None:
    """.env에 적을 수 없는 값이 있으면 설정을 하나도 바꾸기 전에 400으로 거부한다."""
    for name, value in req:
        label = type(req).model_fields[name].description or name
        for text in value if isinstance(value, list) else [value]:
            if not isinstance(text, str):
                continue
            try:
                ensure_env_safe(label, text)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))


@contextmanager
def env_write_errors(applied: bool = True) -> Iterator[None]:
    """.env에 남기지 못했는데 성공으로 응답하지 않도록 HTTP 오류로 바꾼다.

    Args:
        applied: 실행 중인 설정에는 이미 반영했는지. 디스크가 가득 찼을 때 저장 경로를
            옮겨 녹화를 살릴 수 있어야 하므로 반영한 값은 되돌리지 않고 사실대로 알린다.
    """
    try:
        yield
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError:
        result = (
            "바뀐 설정은 지금 실행 중에만 유지되고 다시 시작하면 이전 값으로 돌아갑니다."
            if applied
            else "설정은 바뀌지 않았습니다."
        )
        raise HTTPException(
            status_code=500,
            detail=f".env 파일에 저장하지 못했습니다. {result} 디스크 공간과 파일 권한을 확인해 주세요.",
        )


def _csv_to_list(value: Optional[str]) -> list[str]:
    """CSV 설정값을 목록으로 변환한다. 'all'/'none'은 그대로 보존한다."""
    raw = (value or "").strip()
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _list_to_csv(values: Optional[list[str]]) -> str:
    """목록을 CSV 설정값으로 변환한다."""
    if values is None:
        return ""
    return ",".join(v.strip() for v in values if v.strip())
