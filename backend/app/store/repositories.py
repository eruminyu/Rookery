"""
Rookery: 저장소 레포지토리

각 도메인의 SQL을 한곳에 모아 엔진/서비스 계층이 SQL을 직접 다루지 않게 한다.
모든 메서드는 동기다 — SQLite 쓰기는 마이크로초 단위라 이벤트 루프를 막지 않으며,
기존 JSON 전체 재작성보다 오히려 빠르다.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Iterable, Optional

from app.core.logger import logger
from app.store.db import Database, get_database


def _loads(raw: Any, default: Any) -> Any:
    """DB에 JSON 문자열로 저장된 값을 복원한다. 깨져 있으면 기본값."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


class ChatIndexRepository:
    """채팅 로그 파일의 줄 수·바이트 오프셋 인덱스.

    JSONL 원본에서 언제든 다시 만들 수 있는 파생 데이터다. 행이 사라지거나
    파일과 어긋나면 그 파일만 다시 훑으면 되므로 정확성에 영향이 없다.
    """

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    def get(self, path: str) -> Optional[dict]:
        row = self._db.query_one(
            "SELECT message_count, offsets, scanned_bytes FROM chat_file_index WHERE path = ?",
            (path,),
        )
        if row is None:
            return None
        return {
            "message_count": row["message_count"],
            "offsets": _loads(row["offsets"], []),
            "scanned_bytes": row["scanned_bytes"],
        }

    def save(
        self,
        path: str,
        message_count: int,
        offsets: list[int],
        scanned_bytes: int,
    ) -> None:
        self._db.execute(
            """
            INSERT INTO chat_file_index (path, message_count, offsets, scanned_bytes)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                message_count = excluded.message_count,
                offsets       = excluded.offsets,
                scanned_bytes = excluded.scanned_bytes
            """,
            (path, message_count, json.dumps(offsets), scanned_bytes),
        )

    def delete(self, path: str) -> None:
        self._db.execute("DELETE FROM chat_file_index WHERE path = ?", (path,))


class ChannelRepository:
    """감시 채널 목록."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    def list_all(self) -> list[dict]:
        """등록된 모든 채널을 등록순으로 반환한다.

        created_at은 초 단위라 같은 초에 추가된 항목의 순서를 구분하지 못한다.
        rowid는 삽입 순서 그대로이고 UPSERT의 UPDATE에서도 바뀌지 않는다.
        """
        rows = self._db.query("SELECT * FROM channels ORDER BY rowid")
        return [self._to_dict(row) for row in rows]

    def upsert(
        self,
        composite_key: str,
        platform: str,
        channel_id: str,
        auto_record: bool,
        tags: Optional[list[str]] = None,
    ) -> None:
        """채널을 등록하거나 기본 정보를 갱신한다.

        캡처된 URL 계열 컬럼은 건드리지 않는다 — 재등록으로 캡처 결과가
        날아가면 안 되기 때문이다.
        """
        self._db.execute(
            """
            INSERT INTO channels (composite_key, platform, channel_id, auto_record, tags)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(composite_key) DO UPDATE SET
                platform    = excluded.platform,
                channel_id  = excluded.channel_id,
                auto_record = excluded.auto_record,
                tags        = excluded.tags
            """,
            (
                composite_key,
                platform,
                channel_id,
                1 if auto_record else 0,
                json.dumps(tags or [], ensure_ascii=False),
            ),
        )

    def delete(self, composite_key: str) -> None:
        self._db.execute("DELETE FROM channels WHERE composite_key = ?", (composite_key,))

    def set_auto_record(self, composite_key: str, value: bool) -> None:
        self._db.execute(
            "UPDATE channels SET auto_record = ? WHERE composite_key = ?",
            (1 if value else 0, composite_key),
        )

    def set_tags(self, composite_key: str, tags: list[str]) -> None:
        self._db.execute(
            "UPDATE channels SET tags = ? WHERE composite_key = ?",
            (json.dumps(tags, ensure_ascii=False), composite_key),
        )

    def remove_tag_everywhere(self, tag_name: str) -> int:
        """모든 채널에서 특정 태그를 제거하고 변경된 채널 수를 반환한다."""
        changed = 0
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT composite_key, tags FROM channels").fetchall()
            for row in rows:
                tags = _loads(row["tags"], [])
                if tag_name not in tags:
                    continue
                tags = [t for t in tags if t != tag_name]
                conn.execute(
                    "UPDATE channels SET tags = ? WHERE composite_key = ?",
                    (json.dumps(tags, ensure_ascii=False), row["composite_key"]),
                )
                changed += 1
        return changed

    def update_capture(
        self,
        composite_key: str,
        captured_m3u8_url: Optional[str],
        captured_m3u8_at: Optional[str],
        master_url: Optional[str],
        master_url_captured_at: Optional[str],
        master_url_file: Optional[str],
    ) -> None:
        """X Spaces 캡처 정보를 갱신한다 (Space 종료 시 None으로 초기화)."""
        self._db.execute(
            """
            UPDATE channels SET
                captured_m3u8_url      = ?,
                captured_m3u8_at       = ?,
                master_url             = ?,
                master_url_captured_at = ?,
                master_url_file        = ?
            WHERE composite_key = ?
            """,
            (
                captured_m3u8_url,
                captured_m3u8_at,
                master_url,
                master_url_captured_at,
                master_url_file,
                composite_key,
            ),
        )

    @staticmethod
    def _to_dict(row) -> dict:
        return {
            "composite_key": row["composite_key"],
            "platform": row["platform"],
            "channel_id": row["channel_id"],
            "auto_record": bool(row["auto_record"]),
            "tags": _loads(row["tags"], []),
            "captured_m3u8_url": row["captured_m3u8_url"],
            "captured_m3u8_at": row["captured_m3u8_at"],
            "master_url": row["master_url"],
            "master_url_captured_at": row["master_url_captured_at"],
            "master_url_file": row["master_url_file"],
        }


class LiveHistoryRepository:
    """녹화 세션 이력과 라이브 감지 이력."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    def add_session(self, entry: dict) -> None:
        """녹화 완료 세션 한 건을 추가한다.

        기존 JSON 구현은 전체 파일을 읽고 다시 썼기 때문에 이력이 쌓일수록
        녹화 종료가 느려졌다. 여기서는 INSERT 한 번이다.
        """
        self._db.execute(
            """
            INSERT INTO live_history (
                composite_key, platform, channel_id, channel_name,
                started_at, ended_at, duration_seconds, file_size_bytes, output_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.get("composite_key", ""),
                entry.get("platform", ""),
                entry.get("channel_id", ""),
                entry.get("channel_name"),
                entry.get("started_at"),
                entry.get("ended_at") or datetime.now().isoformat(),
                float(entry.get("duration_seconds") or 0),
                int(entry.get("file_size_bytes") or 0),
                entry.get("output_path"),
            ),
        )

    def list_sessions(self, limit: Optional[int] = None) -> list[dict]:
        """녹화 이력을 오래된 순으로 반환한다 (기존 JSON 파일과 동일한 순서)."""
        sql = "SELECT * FROM live_history ORDER BY id"
        params: tuple = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        return [
            {
                "id": row["id"],
                "composite_key": row["composite_key"],
                "platform": row["platform"],
                "channel_id": row["channel_id"],
                "channel_name": row["channel_name"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "duration_seconds": row["duration_seconds"],
                "file_size_bytes": row["file_size_bytes"],
                "output_path": row["output_path"],
            }
            for row in self._db.query(sql, params)
        ]

    def delete_sessions(self, ids: Iterable[int]) -> int:
        """녹화 이력을 지우고 지운 개수를 돌려준다."""
        with self._db.transaction() as conn:
            return sum(
                conn.execute("DELETE FROM live_history WHERE id = ?", (session_id,)).rowcount
                for session_id in ids
            )

    def record_detection(self, composite_key: str, day: Optional[str] = None) -> None:
        """라이브 감지를 날짜 단위로 기록한다 (같은 날 중복은 무시)."""
        day = day or datetime.now().strftime("%Y-%m-%d")
        self._db.execute(
            "INSERT OR IGNORE INTO live_detections (composite_key, detected_on) VALUES (?, ?)",
            (composite_key, day),
        )

    def detection_counts(self, days: int = 30) -> dict[str, int]:
        """최근 N일간 채널별 감지 일수를 반환한다."""
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        rows = self._db.query(
            "SELECT composite_key, COUNT(*) AS cnt FROM live_detections "
            "WHERE detected_on >= ? GROUP BY composite_key",
            (cutoff,),
        )
        return {row["composite_key"]: row["cnt"] for row in rows}

    def detected_keys(self) -> list[str]:
        """라이브가 감지된 적이 있는 채널들."""
        rows = self._db.query("SELECT DISTINCT composite_key FROM live_detections")
        return [row["composite_key"] for row in rows]

    def delete_detections(self, composite_keys: Iterable[str]) -> None:
        with self._db.transaction() as conn:
            for composite_key in composite_keys:
                conn.execute(
                    "DELETE FROM live_detections WHERE composite_key = ?", (composite_key,)
                )


class VodRepository:
    """VOD 다운로드 작업 이력."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    def upsert(self, task_id: str, record: dict) -> None:
        """작업 상태를 저장한다. 스키마에 없는 필드는 payload에 JSON으로 담는다."""
        known = {
            "url",
            "title",
            "quality",
            "state",
            "progress",
            "output_path",
            "error_message",
            "created_at",
            "started_at",
            "completed_at",
        }
        payload = {k: v for k, v in record.items() if k not in known and k != "task_id"}

        self._db.execute(
            """
            INSERT INTO vod_tasks (
                task_id, url, title, quality, state, progress,
                output_path, error_message, created_at, started_at, completed_at, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                url           = excluded.url,
                title         = excluded.title,
                quality       = excluded.quality,
                state         = excluded.state,
                progress      = excluded.progress,
                output_path   = excluded.output_path,
                error_message = excluded.error_message,
                started_at    = excluded.started_at,
                completed_at  = excluded.completed_at,
                payload       = excluded.payload
            """,
            (
                task_id,
                record.get("url", ""),
                record.get("title"),
                record.get("quality"),
                str(record.get("state", "idle")),
                float(record.get("progress") or 0),
                record.get("output_path"),
                record.get("error_message"),
                record.get("created_at"),
                record.get("started_at"),
                record.get("completed_at"),
                json.dumps(payload, ensure_ascii=False, default=str),
            ),
        )

    def replace_all(self, records: dict[str, dict]) -> None:
        """전체 작업 목록을 교체한다 (완료 작업 일괄 삭제 등에 사용)."""
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM vod_tasks")
            for task_id, record in records.items():
                self.upsert(task_id, record)

    def delete(self, task_id: str) -> None:
        self._db.execute("DELETE FROM vod_tasks WHERE task_id = ?", (task_id,))

    def list_all(self) -> list[dict]:
        """저장된 작업을 생성순으로 반환한다."""
        result: list[dict] = []
        for row in self._db.query("SELECT * FROM vod_tasks ORDER BY created_at, rowid"):
            record = {
                "task_id": row["task_id"],
                "url": row["url"],
                "title": row["title"],
                "quality": row["quality"],
                "state": row["state"],
                "progress": row["progress"],
                "output_path": row["output_path"],
                "error_message": row["error_message"],
                "created_at": row["created_at"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
            }
            record.update(_loads(row["payload"], {}))
            result.append(record)
        return result


class TagRepository:
    """사용자 정의 태그 목록."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    def list_all(self) -> list[str]:
        """태그를 추가한 순서대로 반환한다 (사용자가 정렬 순서를 인지한다)."""
        return [
            row["name"]
            for row in self._db.query("SELECT name FROM tags ORDER BY rowid")
        ]

    def add(self, name: str) -> None:
        self._db.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))

    def delete(self, name: str) -> None:
        self._db.execute("DELETE FROM tags WHERE name = ?", (name,))


class NotificationRepository:
    """미전송 알림 큐의 영속 사본."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    def replace_all(self, notifications: list[dict]) -> None:
        """대기 큐 전체를 교체한다."""
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM pending_notifications")
            conn.executemany(
                """
                INSERT INTO pending_notifications (
                    id, kind, title, description, color, fields,
                    created_at, attempts, next_attempt_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        n["id"],
                        n["kind"],
                        n["title"],
                        n.get("description", ""),
                        n.get("color", "green"),
                        json.dumps(n.get("fields") or {}, ensure_ascii=False),
                        float(n.get("created_at") or 0),
                        int(n.get("attempts") or 0),
                        float(n.get("next_attempt_at") or 0),
                    )
                    for n in notifications
                ],
            )

    def list_all(self) -> list[dict]:
        return [
            {
                "id": row["id"],
                "kind": row["kind"],
                "title": row["title"],
                "description": row["description"],
                "color": row["color"],
                "fields": _loads(row["fields"], {}),
                "created_at": row["created_at"],
                "attempts": row["attempts"],
                "next_attempt_at": row["next_attempt_at"],
            }
            for row in self._db.query(
                "SELECT * FROM pending_notifications ORDER BY created_at"
            )
        ]

    def clear(self) -> None:
        self._db.execute("DELETE FROM pending_notifications")


class UploadState(str, Enum):
    """업로드할 파일의 상태."""

    PENDING = "pending"      # 대기
    UPLOADING = "uploading"  # 전송 중
    RETRY = "retry"          # 실패해서 다시 시도하기를 기다림
    DONE = "done"            # 올리고 확인까지 끝남


class UploadRepository:
    """업로드 대기열과 전송 기록."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_database()

    # ── 대기열 ──────────────────────────────────────────

    def add(self, files: Iterable[tuple[str, int, int]], next_attempt_at: float = 0) -> int:
        """(경로, 크기, 수정 시각) 파일들을 대기열에 넣고, 새로 넣은 개수를 돌려준다.

        이미 아는 파일은 그대로 둔다. 크기나 수정 시각이 달라졌으면 다른 파일이므로 처음부터
        다시 올린다.
        """
        added = 0
        with self._db.transaction() as conn:
            for path, size, mtime_ns in files:
                added += conn.execute(
                    """
                    INSERT INTO uploads (path, size, mtime_ns, state, next_attempt_at)
                    VALUES (?, ?, ?, 'pending', ?)
                    ON CONFLICT(path) DO UPDATE SET
                        size = excluded.size, mtime_ns = excluded.mtime_ns, state = 'pending',
                        next_attempt_at = excluded.next_attempt_at, attempts = 0, last_error = NULL,
                        drive_id = NULL, md5 = NULL, verified_at = NULL, deleted_at = NULL
                    WHERE size != excluded.size OR mtime_ns != excluded.mtime_ns
                    """,
                    (path, size, mtime_ns, next_attempt_at),
                ).rowcount
        return added

    def next_due(self, now: float) -> Optional[dict]:
        """지금 올릴 파일. 가장 오래된 것부터 고른다."""
        row = self._db.query_one(
            "SELECT * FROM uploads WHERE state IN ('pending', 'retry') AND next_attempt_at <= ? "
            "ORDER BY mtime_ns, id LIMIT 1",
            (now,),
        )
        return dict(row) if row else None

    def next_attempt_at(self) -> Optional[float]:
        """기다리는 파일 중 가장 먼저 올릴 수 있게 되는 시각."""
        return self._db.query_one(
            "SELECT MIN(next_attempt_at) AS at FROM uploads WHERE state IN ('pending', 'retry')"
        )["at"]

    def get(self, upload_id: int) -> Optional[dict]:
        row = self._db.query_one("SELECT * FROM uploads WHERE id = ?", (upload_id,))
        return dict(row) if row else None

    def list_by_state(self, state: UploadState, limit: int) -> list[dict]:
        """상태가 같은 파일들. 끝난 것은 최근 것부터, 나머지는 올릴 순서대로 준다."""
        order = "verified_at DESC, id DESC" if state is UploadState.DONE else "mtime_ns, id"
        rows = self._db.query(
            f"SELECT * FROM uploads WHERE state = ? ORDER BY {order} LIMIT ?", (state.value, limit)
        )
        return [dict(row) for row in rows]

    def totals(self) -> dict[str, dict[str, int]]:
        """상태별 파일 수와 용량."""
        totals = {state.value: {"count": 0, "bytes": 0} for state in UploadState}
        for row in self._db.query(
            "SELECT state, COUNT(*) AS count, SUM(size) AS bytes FROM uploads GROUP BY state"
        ):
            totals[row["state"]] = {"count": row["count"], "bytes": row["bytes"]}
        return totals

    def count_verified(self, since: float) -> int:
        """since 이후에 올리고 확인까지 마친 파일 수."""
        return self._db.query_one(
            "SELECT COUNT(*) AS count FROM uploads WHERE verified_at > ?", (since,)
        )["count"]

    def mark_done(self, upload_id: int, drive_id: str, md5: str, now: float) -> bool:
        """전송 중이던 파일을 완료로 바꾼다.

        그사이 파일이 바뀌어 대기열에 다시 들어왔으면 그대로 두고 False를 돌려준다.
        """
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE uploads SET state = 'done', drive_id = ?, md5 = ?, verified_at = ?, "
                "attempts = 0, next_attempt_at = 0, last_error = NULL "
                "WHERE id = ? AND state = 'uploading'",
                (drive_id, md5, now, upload_id),
            ).rowcount == 1

    def mark_uploading(self, upload_id: int) -> None:
        self._db.execute("UPDATE uploads SET state = 'uploading' WHERE id = ?", (upload_id,))

    def mark_failed(self, upload_id: int, error: str, next_attempt_at: float) -> None:
        self._db.execute(
            "UPDATE uploads SET state = 'retry', attempts = attempts + 1, last_error = ?, "
            "next_attempt_at = ? WHERE id = ? AND state = 'uploading'",
            (error, next_attempt_at, upload_id),
        )

    def put_back(self, upload_id: int, next_attempt_at: float = 0) -> None:
        """실패로 세지 않고 대기열에 되돌린다."""
        self._db.execute(
            "UPDATE uploads SET state = 'pending', next_attempt_at = ? "
            "WHERE id = ? AND state = 'uploading'",
            (next_attempt_at, upload_id),
        )

    def retry(self, upload_id: int) -> bool:
        """실패한 파일을 바로 다시 시도하게 한다. 실패한 파일이 아니면 False."""
        with self._db.transaction() as conn:
            return conn.execute(
                "UPDATE uploads SET state = 'pending', attempts = 0, next_attempt_at = 0 "
                "WHERE id = ? AND state = 'retry'",
                (upload_id,),
            ).rowcount == 1

    def delete(self, upload_id: int) -> None:
        self._db.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))

    # ── 전송 기록 ───────────────────────────────────────

    def recover(self, now: float) -> int:
        """앱이 갑자기 꺼져 끝맺지 못한 전송을 정리하고, 대기열에 되돌린 개수를 돌려준다."""
        with self._db.transaction() as conn:
            conn.execute("UPDATE upload_transfers SET ended_at = ? WHERE ended_at IS NULL", (now,))
            return conn.execute(
                "UPDATE uploads SET state = 'pending' WHERE state = 'uploading'"
            ).rowcount

    def begin_transfer(self, now: float) -> int:
        with self._db.transaction() as conn:
            return conn.execute(
                "INSERT INTO upload_transfers (started_at) VALUES (?)", (now,)
            ).lastrowid

    def update_transfer(
        self, transfer_id: int, sent_bytes: int, ended_at: Optional[float] = None
    ) -> None:
        self._db.execute(
            "UPDATE upload_transfers SET sent_bytes = ?, ended_at = ? WHERE id = ?",
            (sent_bytes, ended_at, transfer_id),
        )

    def transfers_since(self, since: float) -> list[tuple[float, int]]:
        """since 이후에 끝난 전송의 (끝난 시각, 보낸 바이트)를 오래된 순서로 돌려준다."""
        rows = self._db.query(
            "SELECT ended_at, sent_bytes FROM upload_transfers WHERE ended_at > ? ORDER BY ended_at",
            (since,),
        )
        return [(row["ended_at"], row["sent_bytes"]) for row in rows]
