"""已注册数据源管理服务（Source Registry Manager）。

遵循规范第 2.3 与第 5.1 节：
- 仅允许扫描和监控用户显式注册的目录或仓库。
- 严禁无限制全盘扫描或注册操作系统核心目录。
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.core.models import SourceType
from app.storage.database import DatabaseManager

_FORBIDDEN_ROOT_NAMES = frozenset(
    {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "$recycle.bin",
        "system volume information",
    }
)


class RegisteredSource(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_type: SourceType
    source_location: str
    enabled: bool = True
    configuration: dict[str, Any] = Field(default_factory=dict)
    sync_cursor: str | None = None
    last_scanned_at: str | None = None


class SourceRegistryManager:
    """负责本地目录与外部数据源的注册、启停、移除与归属判断。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.sources")

    @staticmethod
    def _row_to_source(row: sqlite3.Row) -> RegisteredSource:
        return RegisteredSource(
            id=row["id"],
            source_type=SourceType(row["source_type"]),
            source_location=row["source_location"],
            enabled=bool(row["enabled"]),
            configuration=json.loads(row["configuration"] or "{}"),
            sync_cursor=row["sync_cursor"],
            last_scanned_at=row["last_scanned_at"],
        )

    @staticmethod
    def _validate_local_directory(directory: Path) -> Path:
        resolved = directory.expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise ValidationError(f"待注册目录不存在或不是目录: {resolved}")

        # 拒绝直接注册盘符根目录（防止无限制全盘扫描）
        if resolved == resolved.parent:
            raise ValidationError(f"出于安全约束，禁止直接注册磁盘根目录进行全盘扫描: {resolved}")

        # 拒绝 Windows 系统根目录
        if os.name == "nt":
            parts_low = [p.lower() for p in resolved.parts]
            if len(parts_low) >= 2 and parts_low[1] in _FORBIDDEN_ROOT_NAMES:
                raise ValidationError(f"禁止注册操作系统核心目录: {resolved}")
        return resolved

    def register_directory(
        self,
        directory: Path | str,
        *,
        configuration: dict[str, Any] | None = None,
        enabled: bool = True,
        actor: str = "system",
    ) -> RegisteredSource:
        resolved = self._validate_local_directory(Path(directory))
        location = str(resolved)
        cfg_json = json.dumps(configuration or {}, ensure_ascii=False)

        def _upsert(conn: sqlite3.Connection) -> RegisteredSource:
            existing = conn.execute(
                """
                SELECT * FROM source_registry
                WHERE source_type = ? AND LOWER(source_location) = LOWER(?)
                """,
                (SourceType.LOCAL_DIRECTORY.value, location),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE source_registry
                    SET enabled = ?, configuration = ?
                    WHERE id = ?
                    """,
                    (1 if enabled else 0, cfg_json, existing["id"]),
                )
                row = conn.execute(
                    "SELECT * FROM source_registry WHERE id = ?", (existing["id"],)
                ).fetchone()
                assert row is not None
                return self._row_to_source(row)

            source_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO source_registry (
                    id, source_type, source_location, enabled, configuration, sync_cursor, last_scanned_at
                )
                VALUES (?, ?, ?, ?, ?, NULL, NULL)
                """,
                (source_id, SourceType.LOCAL_DIRECTORY.value, location, 1 if enabled else 0, cfg_json),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="source.register_directory",
                target_type="source",
                target_id=source_id,
                details={"source_location": location, "enabled": enabled},
            )
            row = conn.execute("SELECT * FROM source_registry WHERE id = ?", (source_id,)).fetchone()
            assert row is not None
            return self._row_to_source(row)

        src = self._db.write_transaction(_upsert)
        self._logger.info("已注册本地目录数据源", extra={"source_id": src.id, "location": src.source_location})
        return src

    def register_github_source(
        self,
        repo_full_name: str,
        *,
        configuration: dict[str, Any] | None = None,
        enabled: bool = True,
        actor: str = "system",
    ) -> RegisteredSource:
        cleaned = repo_full_name.strip().strip("/")
        if "/" not in cleaned or len(cleaned.split("/")) != 2:
            raise ValidationError(f"GitHub 仓库名格式必须为 'owner/repo': {repo_full_name!r}")
        cfg_json = json.dumps(configuration or {}, ensure_ascii=False)

        def _upsert(conn: sqlite3.Connection) -> RegisteredSource:
            existing = conn.execute(
                """
                SELECT * FROM source_registry
                WHERE source_type = ? AND LOWER(source_location) = LOWER(?)
                """,
                (SourceType.GITHUB_REPO.value, cleaned),
            ).fetchone()
            if existing is not None:
                row = conn.execute(
                    "SELECT * FROM source_registry WHERE id = ?", (existing["id"],)
                ).fetchone()
                assert row is not None
                return self._row_to_source(row)

            source_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO source_registry (
                    id, source_type, source_location, enabled, configuration, sync_cursor, last_scanned_at
                )
                VALUES (?, ?, ?, ?, ?, NULL, NULL)
                """,
                (source_id, SourceType.GITHUB_REPO.value, cleaned, 1 if enabled else 0, cfg_json),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="source.register_github",
                target_type="source",
                target_id=source_id,
                details={"repo": cleaned},
            )
            row = conn.execute("SELECT * FROM source_registry WHERE id = ?", (source_id,)).fetchone()
            assert row is not None
            return self._row_to_source(row)

        return self._db.write_transaction(_upsert)

    def get_source(self, source_id: str) -> RegisteredSource | None:
        row = self._db.query_one("SELECT * FROM source_registry WHERE id = ?", (source_id,))
        return self._row_to_source(row) if row is not None else None

    def list_sources(
        self,
        *,
        source_type: SourceType | None = None,
        enabled_only: bool = False,
    ) -> list[RegisteredSource]:
        clauses: list[str] = []
        params: list[Any] = []
        if source_type is not None:
            clauses.append("source_type = ?")
            params.append(source_type.value)
        if enabled_only:
            clauses.append("enabled = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._db.query_all(
            f"SELECT * FROM source_registry {where} ORDER BY source_location ASC",
            tuple(params),
        )
        return [self._row_to_source(row) for row in rows]

    def set_enabled(self, source_id: str, enabled: bool, *, actor: str = "system") -> RegisteredSource:
        def _update(conn: sqlite3.Connection) -> RegisteredSource:
            existing = conn.execute(
                "SELECT * FROM source_registry WHERE id = ?", (source_id,)
            ).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"数据源不存在: {source_id}")
            conn.execute(
                "UPDATE source_registry SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, source_id),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="source.resume" if enabled else "source.pause",
                target_type="source",
                target_id=source_id,
                details={"enabled": enabled},
            )
            row = conn.execute("SELECT * FROM source_registry WHERE id = ?", (source_id,)).fetchone()
            assert row is not None
            return self._row_to_source(row)

        return self._db.write_transaction(_update)

    def pause_source(self, source_id: str, *, actor: str = "system") -> RegisteredSource:
        return self.set_enabled(source_id, False, actor=actor)

    def resume_source(self, source_id: str, *, actor: str = "system") -> RegisteredSource:
        return self.set_enabled(source_id, True, actor=actor)

    def remove_source(self, source_id: str, *, actor: str = "system") -> None:
        """从监控与扫描注册表移除目录（绝不删除磁盘上的原始用户文件）。"""

        def _delete(conn: sqlite3.Connection) -> None:
            existing = conn.execute(
                "SELECT * FROM source_registry WHERE id = ?", (source_id,)
            ).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"数据源不存在: {source_id}")
            conn.execute("DELETE FROM source_registry WHERE id = ?", (source_id,))
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="source.remove",
                target_type="source",
                target_id=source_id,
                details={"source_location": existing["source_location"]},
            )

        self._db.write_transaction(_delete)

    def update_scan_cursor(
        self,
        source_id: str,
        *,
        sync_cursor: str | None = None,
        scanned_at: str | None = None,
    ) -> None:
        ts = scanned_at or datetime.now(timezone.utc).isoformat()

        def _upd(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE source_registry
                SET sync_cursor = COALESCE(?, sync_cursor),
                    last_scanned_at = ?
                WHERE id = ?
                """,
                (sync_cursor, ts, source_id),
            )

        self._db.write_transaction(_upd)

    def find_registered_source_for_path(self, file_path: Path | str) -> RegisteredSource | None:
        """判断某本地路径是否位于已启用的注册目录下。"""
        target = Path(file_path).expanduser().resolve()
        local_sources = self.list_sources(source_type=SourceType.LOCAL_DIRECTORY, enabled_only=True)
        # 若存在嵌套注册，优先匹配路径最长的具体源
        local_sources.sort(key=lambda s: len(s.source_location), reverse=True)
        for src in local_sources:
            src_root = Path(src.source_location).resolve()
            if target == src_root or src_root in target.parents:
                return src
        return None
