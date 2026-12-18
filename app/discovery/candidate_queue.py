"""持久化资产发现候选队列（Candidate Queue）。

遵循核心原则：任何文件扫描或变更事件首先进入候选队列，而不是自动判定其为高价值已验证资产。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.exceptions import EntityNotFoundError
from app.core.models import SourceType
from app.storage.database import DatabaseManager


class CandidateEventType(StrEnum):
    DISCOVERED = "discovered"
    CREATED = "created"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"


class CandidateStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    IGNORED = "ignored"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class DiscoveryCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_id: str | None = None
    source_type: SourceType
    file_path: str
    event_type: CandidateEventType
    content_hash: str = ""
    file_size: int = 0
    metadata_only: bool = False
    status: CandidateStatus = CandidateStatus.PENDING
    retry_count: int = 0
    details: dict[str, Any] = Field(default_factory=dict)
    detected_at: str
    updated_at: str


class CandidateQueue:
    """SQLite 持久化候选事件队列，内置重复事件折叠抑制。"""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    @staticmethod
    def _row_to_candidate(row: sqlite3.Row) -> DiscoveryCandidate:
        return DiscoveryCandidate(
            id=row["id"],
            source_id=row["source_id"],
            source_type=SourceType(row["source_type"]),
            file_path=row["file_path"],
            event_type=CandidateEventType(row["event_type"]),
            content_hash=row["content_hash"],
            file_size=int(row["file_size"]),
            metadata_only=bool(row["metadata_only"]),
            status=CandidateStatus(row["status"]),
            retry_count=int(row["retry_count"]),
            details=json.loads(row["details"] or "{}"),
            detected_at=row["detected_at"],
            updated_at=row["updated_at"],
        )

    def enqueue(
        self,
        *,
        source_id: str | None,
        source_type: SourceType,
        file_path: str,
        event_type: CandidateEventType,
        content_hash: str = "",
        file_size: int = 0,
        metadata_only: bool = False,
        details: dict[str, Any] | None = None,
    ) -> tuple[DiscoveryCandidate, bool]:
        """写入一条候选记录；若存在同路径、同事件且同哈希的 pending 记录则折叠去重。

        返回 (candidate, newly_created)。
        """
        now = datetime.now(timezone.utc).isoformat()
        details_json = json.dumps(details or {}, ensure_ascii=False, default=str)

        def _insert(conn: sqlite3.Connection) -> tuple[DiscoveryCandidate, bool]:
            existing = conn.execute(
                """
                SELECT * FROM discovery_candidates
                WHERE COALESCE(source_id, '') = COALESCE(?, '')
                  AND file_path = ?
                  AND event_type = ?
                  AND content_hash = ?
                  AND status = 'pending'
                ORDER BY detected_at DESC
                LIMIT 1
                """,
                (source_id, file_path, event_type.value, content_hash),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    "UPDATE discovery_candidates SET updated_at = ? WHERE id = ?",
                    (now, existing["id"]),
                )
                row = conn.execute(
                    "SELECT * FROM discovery_candidates WHERE id = ?", (existing["id"],)
                ).fetchone()
                assert row is not None
                return self._row_to_candidate(row), False

            cid = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO discovery_candidates (
                    id, source_id, source_type, file_path, event_type,
                    content_hash, file_size, metadata_only, status,
                    retry_count, details, detected_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?)
                """,
                (
                    cid,
                    source_id,
                    source_type.value,
                    file_path,
                    event_type.value,
                    content_hash,
                    int(file_size),
                    1 if metadata_only else 0,
                    details_json,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM discovery_candidates WHERE id = ?", (cid,)).fetchone()
            assert row is not None
            return self._row_to_candidate(row), True

        return self._db.write_transaction(_insert)

    def list_candidates(
        self,
        *,
        status: CandidateStatus | None = None,
        source_id: str | None = None,
        limit: int = 200,
    ) -> list[DiscoveryCandidate]:
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if source_id is not None:
            clauses.append("source_id = ?")
            params.append(source_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self._db.query_all(
            f"""
            SELECT * FROM discovery_candidates
            {where}
            ORDER BY detected_at DESC
            LIMIT ?
            """,
            tuple(params),
        )
        return [self._row_to_candidate(row) for row in rows]

    def update_status(
        self,
        candidate_id: str,
        status: CandidateStatus,
        *,
        increment_retry: bool = False,
    ) -> DiscoveryCandidate:
        now = datetime.now(timezone.utc).isoformat()

        def _upd(conn: sqlite3.Connection) -> DiscoveryCandidate:
            existing = conn.execute(
                "SELECT * FROM discovery_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"候选记录不存在: {candidate_id}")
            retry_count = int(existing["retry_count"]) + (1 if increment_retry else 0)
            conn.execute(
                """
                UPDATE discovery_candidates
                SET status = ?, retry_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (status.value, retry_count, now, candidate_id),
            )
            row = conn.execute(
                "SELECT * FROM discovery_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_candidate(row)

        return self._db.write_transaction(_upd)

    def count_by_status(self) -> dict[str, int]:
        rows = self._db.query_all(
            "SELECT status, COUNT(*) AS cnt FROM discovery_candidates GROUP BY status"
        )
        return {row["status"]: int(row["cnt"]) for row in rows}
