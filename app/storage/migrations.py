"""非破坏性 SQLite 版本化数据库迁移引擎。

所有 Schema 变更必须以编号 SQL 脚本（如 001_initial_schema.sql）存放在 migrations/ 目录，
并在 schema_migrations 表中记录版本与 SHA-256 摘要，启动时校验已应用迁移未被篡改。
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.core.exceptions import MigrationError
from app.storage.database import DatabaseManager
from app.storage.hashing import compute_bytes_sha256

_MIGRATION_FILE_RE = re.compile(r"^(\d+)_([A-Za-z0-9_\-]+)\.sql$")


@dataclass(frozen=True)
class MigrationFile:
    version: str
    name: str
    path: Path
    checksum: str
    sql: str


@dataclass(frozen=True)
class AppliedMigration:
    version: str
    name: str
    checksum: str
    applied_at: str


def split_sql_statements(sql: str) -> list[str]:
    """将 SQL 迁移脚本安全拆分为独立可执行语句（正确支持 TRIGGER 的 BEGIN ... END;）。"""
    statements: list[str] = []
    buffer: list[str] = []

    for raw_line in sql.splitlines(keepends=True):
        stripped = raw_line.strip()
        if not buffer and (not stripped or stripped.startswith("--")):
            continue
        buffer.append(raw_line)
        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            cleaned = candidate.strip()
            if cleaned and not all(
                line.strip() == "" or line.strip().startswith("--")
                for line in cleaned.splitlines()
            ):
                statements.append(cleaned)
            buffer.clear()

    remainder = "".join(buffer).strip()
    if remainder and not all(
        line.strip() == "" or line.strip().startswith("--") for line in remainder.splitlines()
    ):
        raise MigrationError(f"检测到不完整的 SQL 语句片段: {remainder[:120]!r}")

    return statements


class MigrationRunner:
    """负责发现、校验并按序应用数据库迁移脚本。"""

    def __init__(
        self,
        db: DatabaseManager,
        migrations_dir: Path | str,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._migrations_dir = Path(migrations_dir).expanduser().resolve()
        self._logger = logger or logging.getLogger("pmos.migrations")

    def discover_migrations(self) -> list[MigrationFile]:
        if not self._migrations_dir.exists():
            raise MigrationError(f"迁移目录不存在: {self._migrations_dir}")

        discovered: list[tuple[int, MigrationFile]] = []
        seen_versions: set[str] = set()

        for file_path in sorted(self._migrations_dir.iterdir()):
            if not file_path.is_file() or file_path.suffix.lower() != ".sql":
                continue
            match = _MIGRATION_FILE_RE.match(file_path.name)
            if not match:
                raise MigrationError(
                    f"迁移文件命名不符合 '<数字>_<名称>.sql' 规范: {file_path.name}"
                )
            version_str, name = match.group(1), match.group(2)
            if version_str in seen_versions:
                raise MigrationError(f"检测到重复的迁移版本号: {version_str}")
            seen_versions.add(version_str)

            raw_bytes = file_path.read_bytes()
            checksum, _ = compute_bytes_sha256(raw_bytes)
            sql_text = raw_bytes.decode("utf-8")
            discovered.append(
                (
                    int(version_str),
                    MigrationFile(
                        version=version_str,
                        name=name,
                        path=file_path,
                        checksum=checksum,
                        sql=sql_text,
                    ),
                )
            )

        discovered.sort(key=lambda item: item[0])
        return [item[1] for item in discovered]

    def _ensure_migrations_table(self) -> None:
        def _create(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )

        self._db.write_transaction(_create)

    def get_applied_migrations(self) -> list[AppliedMigration]:
        self._ensure_migrations_table()
        rows = self._db.query_all(
            "SELECT version, name, checksum, applied_at FROM schema_migrations ORDER BY CAST(version AS INTEGER) ASC"
        )
        return [
            AppliedMigration(
                version=row["version"],
                name=row["name"],
                checksum=row["checksum"],
                applied_at=row["applied_at"],
            )
            for row in rows
        ]

    def apply_pending(self) -> list[AppliedMigration]:
        """校验已执行迁移并增量执行所有待执行迁移，返回本次新应用的迁移列表。"""
        self._ensure_migrations_table()
        files = self.discover_migrations()
        applied_map = {item.version: item for item in self.get_applied_migrations()}
        newly_applied: list[AppliedMigration] = []

        for migration in files:
            existing = applied_map.get(migration.version)
            if existing is not None:
                if existing.checksum != migration.checksum:
                    raise MigrationError(
                        f"已应用的迁移文件校验和不匹配 (version={migration.version}, name={migration.name})，"
                        "请勿修改历史迁移文件，应新增下一版本迁移脚本。"
                    )
                continue

            statements = split_sql_statements(migration.sql)
            applied_at = datetime.now(timezone.utc).isoformat()

            def _apply_one(
                conn: sqlite3.Connection,
                stmts: list[str] = statements,
                mig: MigrationFile = migration,
                ts: str = applied_at,
            ) -> AppliedMigration:
                for stmt in stmts:
                    conn.execute(stmt)
                conn.execute(
                    """
                    INSERT INTO schema_migrations (version, name, checksum, applied_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (mig.version, mig.name, mig.checksum, ts),
                )
                return AppliedMigration(
                    version=mig.version,
                    name=mig.name,
                    checksum=mig.checksum,
                    applied_at=ts,
                )

            try:
                record = self._db.write_transaction(_apply_one)
            except Exception as exc:
                raise MigrationError(
                    f"执行迁移 {migration.version}_{migration.name}.sql 失败: {exc}"
                ) from exc

            newly_applied.append(record)
            self._logger.info(
                "已应用数据库迁移",
                extra={"version": record.version, "migration_name": record.name},
            )

        return newly_applied
