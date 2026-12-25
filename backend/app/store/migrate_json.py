"""
Rookery: 기존 JSON 파일 → SQLite 일회성 이관

v1.2.0 이전 버전은 상태를 data/*.json 여러 개에 나눠 저장했다.
업그레이드한 사용자가 채널 목록이나 이력을 잃지 않도록 첫 실행 때 한 번만 옮긴다.

원칙:
    - 이미 이관했으면 다시 하지 않는다 (meta 테이블에 기록).
    - 대상 테이블에 데이터가 있으면 건너뛴다 (덮어쓰기 금지).
    - 원본 JSON은 삭제하지 않고 .migrated 접미사로 보관한다.
      한 파일이 실패해도 나머지는 계속 진행한다.
    - 실패한 종류는 다음 실행 때 다시 시도한다. 그 사이에 쌓인 데이터는 두고 없는 것만 더한다.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, NamedTuple

from app.core.logger import logger
from app.store.db import Database
from app.store.repositories import (
    ChannelRepository,
    LiveHistoryRepository,
    NotificationRepository,
    TagRepository,
    VodRepository,
)

MIGRATION_FLAG = "json_migrated_at"
#: 종류별 상태 자리에 완료 시각 대신 적는 값.
_FAILED = "failed"


def _read_json(path: Path) -> Any:
    """JSON 파일을 읽는다. 없으면 None, 읽지 못하면 예외를 던진다."""
    if not path.exists():
        return None
    # 메모장으로 고쳐 저장한 파일은 앞에 BOM이 붙는다.
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _archive(path: Path) -> None:
    """이관이 끝난 원본을 .migrated로 보관한다 (삭제하지 않는다)."""
    try:
        target = path.with_suffix(path.suffix + ".migrated")
        if target.exists():
            target.unlink()
        path.rename(target)
    except Exception as e:
        logger.warning(f"원본 파일 보관 실패 ({path.name}): {e}")


def _table_is_empty(db: Database, table: str) -> bool:
    row = db.query_one(f"SELECT 1 FROM {table} LIMIT 1")  # noqa: S608 — 내부 상수만 사용
    return row is None


@contextmanager
def _skip_if_invalid(name: str) -> Iterator[None]:
    """값이 잘못된 항목 하나 때문에 나머지까지 못 옮기는 일을 막는다.

    디스크 부족 같은 저장소 오류는 여기서 넘기지 않는다. 종류 전체를 되돌리고 다시 시도해야 한다.
    """
    try:
        yield
    except (sqlite3.IntegrityError, sqlite3.ProgrammingError, ValueError, TypeError) as e:
        logger.warning(f"{name}: 값이 올바르지 않아 이관하지 않습니다. ({e})")


def _migrate_channels(db: Database, data: dict) -> int:
    repo = ChannelRepository(db)
    existing = {channel["composite_key"] for channel in repo.list_all()}
    count = 0
    for key, config in data.items():
        if not isinstance(config, dict):
            continue
        # 레거시 키(':' 없음)는 Chzzk 채널이었다.
        if ":" in key:
            key_platform, key_id = key.split(":", 1)
            platform = config.get("platform") or key_platform
            channel_id = config.get("channel_id") or key_id
            composite_key = key
        else:
            platform = "chzzk"
            channel_id = key
            composite_key = f"chzzk:{key}"
        if composite_key in existing:
            continue

        with _skip_if_invalid(f"채널 {key}"), db.transaction():
            repo.upsert(
                composite_key=composite_key,
                platform=platform,
                channel_id=channel_id,
                auto_record=bool(config.get("auto_record", True)),
                tags=config.get("tags") or [],
            )
            repo.update_capture(
                composite_key=composite_key,
                captured_m3u8_url=config.get("captured_m3u8_url"),
                captured_m3u8_at=config.get("captured_m3u8_at"),
                master_url=config.get("master_url"),
                master_url_captured_at=config.get("master_url_captured_at"),
                master_url_file=config.get("master_url_file"),
            )
            count += 1
    return count


def _migrate_live_history(db: Database, data: list) -> int:
    repo = LiveHistoryRepository(db)
    count = 0
    for index, entry in enumerate(data, start=1):
        if not isinstance(entry, dict):
            continue
        with _skip_if_invalid(f"녹화 이력 {index}번째"):
            repo.add_session(entry)
            count += 1
    return count


def _migrate_vod_history(db: Database, data: dict | list) -> int:
    repo = VodRepository(db)
    existing = {task["task_id"] for task in repo.list_all()}
    count = 0
    # 구버전은 {task_id: {...}} 형태, 더 오래된 버전은 [{...}] 형태였다.
    items = data.items() if isinstance(data, dict) else (
        (rec.get("task_id", ""), rec) for rec in data if isinstance(rec, dict)
    )
    for task_id, record in items:
        if not task_id or not isinstance(record, dict) or task_id in existing:
            continue
        with _skip_if_invalid(f"VOD 이력 {task_id}"):
            repo.upsert(task_id, record)
            count += 1
    return count


def _migrate_tags(db: Database, data: dict) -> int:
    repo = TagRepository(db)
    count = 0
    for name in data.get("tags") or []:
        if isinstance(name, str) and name.strip():
            repo.add(name)
            count += 1
    return count


def _migrate_pending_notifications(db: Database, data: list) -> int:
    repo = NotificationRepository(db)
    pending = repo.list_all()
    existing = {note["id"] for note in pending}
    valid = [
        n for n in data
        if isinstance(n, dict)
        and all(n.get(field) for field in ("id", "kind", "title"))
        and n["id"] not in existing
    ]
    repo.replace_all(pending + valid)
    return len(valid)


class _Step(NamedTuple):
    label: str
    filename: str
    table: str
    formats: tuple[type, ...]
    insert: Callable[[Database, Any], int]


#: 하나가 실패해도 나머지는 계속 진행한다.
_STEPS = [
    _Step("채널 목록", "channels.json", "channels", (dict,), _migrate_channels),
    _Step("녹화 이력", "live_history.json", "live_history", (list,), _migrate_live_history),
    _Step("VOD 이력", "vod_history.json", "vod_tasks", (dict, list), _migrate_vod_history),
    _Step("태그", "user_preferences.json", "tags", (dict,), _migrate_tags),
    _Step(
        "대기 알림", "pending_notifications.json", "pending_notifications", (list,),
        _migrate_pending_notifications,
    ),
]


def _state_key(step: _Step) -> str:
    return f"{MIGRATION_FLAG}:{step.filename}"


def _run_step(db: Database, data_dir: Path, step: _Step, retry: bool) -> int:
    path = data_dir / step.filename
    data = _read_json(path)
    if data and not isinstance(data, step.formats):
        raise ValueError("알 수 없는 형식입니다.")

    # 처음부터 데이터가 있으면 건너뛰지만, 실패한 뒤에 쌓인 데이터라면 합쳐야 한다.
    skipped = bool(data) and not retry and not _table_is_empty(db, step.table)
    if skipped:
        logger.info(f"{step.table} 테이블에 이미 데이터가 있어 JSON 이관을 건너뜁니다.")

    # 완료 표시를 데이터와 함께 저장해야 어디서 멈춰도 두 번 들어가지 않는다.
    with db.transaction():
        count = step.insert(db, data) if data and not skipped else 0
        db.set_meta(_state_key(step), datetime.now().isoformat())
    if path.exists() and not skipped:
        _archive(path)
    return count


def migrate_json_files(db: Database, data_dir: Path) -> dict[str, int]:
    """레거시 JSON 파일을 SQLite로 옮긴다. 이미 수행했으면 아무것도 하지 않는다.

    Returns:
        {단계 이름: 이관된 항목 수}
    """
    if db.get_meta(MIGRATION_FLAG):
        return {}

    results: dict[str, int] = {}
    failed = False
    for step in _STEPS:
        state = db.get_meta(_state_key(step))
        if state and state != _FAILED:
            continue
        try:
            results[step.label] = _run_step(db, data_dir, step, retry=state == _FAILED)
        except Exception as e:
            # 한 종류가 실패해도 나머지는 살린다. 원본 JSON은 그대로 남는다.
            logger.error(
                f"{step.label} 이관 실패 ({step.filename}): {e} — 다음 실행 때 다시 시도합니다."
            )
            db.set_meta(_state_key(step), _FAILED)
            results[step.label] = 0
            failed = True

    migrated = {k: v for k, v in results.items() if v}
    if migrated:
        summary = ", ".join(f"{k} {v}건" for k, v in migrated.items())
        logger.info(f"🗃️ 기존 데이터를 저장소로 이관했습니다: {summary}")
        logger.info("🗃️ 원본 JSON은 '.migrated' 접미사로 보관되어 있습니다.")

    if not failed:
        db.set_meta(MIGRATION_FLAG, datetime.now().isoformat())
    return results
