"""审计日志管理模块（Audit Manager）。

所有关键状态变更均记录至 audit_logs 表与结构化运行日志，并对详情字段执行敏感信息脱敏。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from app.core.logging_config import redact_value
from app.core.models import AuditLogEntry
from app.storage.database import DatabaseManager


class AuditManager:
    """负责记录与查询系统审计事件。"""

    def __init__(
        self,
        db: DatabaseManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._logger = logger or logging.getLogger("pmos.audit")

    def record_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        actor: str,
        action: str,
        target_type: str,
        target_id: str,
        details: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        """在调用方已有数据库写事务内原子写入审计记录。"""
        entry_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc).isoformat()
        sanitized_details = redact_value(details or {})
        conn.execute(
            """
            INSERT INTO audit_logs (id, actor, action, target_type, target_id, details, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                actor,
                action,
                target_type,
                target_id,
                json.dumps(sanitized_details, ensure_ascii=False, default=str),
                timestamp,
            ),
        )
        entry = AuditLogEntry(
            id=entry_id,
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=sanitized_details,
            timestamp=timestamp,
        )
        self._logger.info(
            "审计事件已记录",
            extra={
                "audit_id": entry_id,
                "actor": actor,
                "action": action,
                "target_type": target_type,
                "target_id": target_id,
            },
        )
        return entry

    def record(
        self,
        *,
        actor: str,
        action: str,
        target_type: str,
        target_id: str,
        details: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        """独立开启写事务记录单条审计事件。"""
        return self._db.write_transaction(
            lambda conn: self.record_in_tx(
                conn,
                actor=actor,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details,
            )
        )

    def list_logs(
        self,
        *,
        target_type: str | None = None,
        target_id: str | None = None,
        action: str | None = None,
        limit: int = 100,
    ) -> list[AuditLogEntry]:
        conditions: list[str] = []
        params: list[Any] = []

        if target_type is not None:
            conditions.append("target_type = ?")
            params.append(target_type)
        if target_id is not None:
            conditions.append("target_id = ?")
            params.append(target_id)
        if action is not None:
            conditions.append("action = ?")
            params.append(action)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)
        rows = self._db.query_all(
            f"""
            SELECT id, actor, action, target_type, target_id, details, timestamp
            FROM audit_logs
            {where_clause}
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            tuple(params),
        )
        return [
            AuditLogEntry(
                id=row["id"],
                actor=row["actor"],
                action=row["action"],
                target_type=row["target_type"],
                target_id=row["target_id"],
                details=json.loads(row["details"] or "{}"),
                timestamp=row["timestamp"],
            )
            for row in rows
        ]
