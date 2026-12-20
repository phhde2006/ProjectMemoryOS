"""SQLite 数据库、迁移引擎、并发串行写队列与安全热备测试。"""

from __future__ import annotations

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.core.container import MemoryOSRuntime
from app.core.exceptions import MigrationError
from app.storage.database import DatabaseManager
from app.storage.migrations import MigrationRunner

PROJECT_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_TABLES = {
    "projects",
    "assets",
    "asset_versions",
    "asset_tags",
    "asset_relations",
    "validation_records",
    "knowledge",
    "source_registry",
    "agent_sessions",
    "jobs",
    "sync_records",
    "audit_logs",
    "schema_migrations",
    "assets_fts",
    "projects_fts",
}


def test_database_pragmas_and_core_schema(runtime: MemoryOSRuntime) -> None:
    pragmas = runtime.db.get_pragmas()
    assert pragmas["journal_mode"] == "wal"
    assert pragmas["foreign_keys"] is True

    rows = runtime.db.query_all(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
    )
    table_names = {row["name"] for row in rows}
    assert REQUIRED_TABLES.issubset(table_names)


def test_foreign_key_enforcement(runtime: MemoryOSRuntime) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        runtime.db.write_transaction(
            lambda conn: conn.execute(
                """
                INSERT INTO assets (
                    id, project_id, name, asset_type, source_type, content_hash,
                    created_at, updated_at
                )
                VALUES ('a1', 'non-existent-project', 'bad', 'other', 'manual_import',
                        '0000000000000000000000000000000000000000000000000000000000000000',
                        '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
                """
            )
        )


def test_migration_idempotency_incremental_and_checksum_guard(tmp_path: Path) -> None:
    mig_dir = tmp_path / "migrations"
    shutil.copytree(PROJECT_ROOT / "migrations", mig_dir)
    db_path = tmp_path / "test_mig.db"

    with DatabaseManager(db_path) as db:
        runner = MigrationRunner(db, mig_dir)
        first = runner.apply_pending()
        assert [m.version for m in first] == ["001", "002", "003", "004", "005", "006", "007", "008", "009", "010", "011"]

        # 重复执行应幂等，不重复应用
        second = runner.apply_pending()
        assert second == []

        # 写入一行数据，再增量应用 012 迁移，验证非破坏性保留旧数据
        db.write_transaction(
            lambda conn: conn.execute(
                """
                INSERT INTO projects (id, name, created_at, updated_at)
                VALUES ('p-keep', 'KeepMe', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
                """
            )
        )
        (mig_dir / "012_add_project_origin_index.sql").write_text(
            "CREATE INDEX IF NOT EXISTS idx_projects_origin ON projects(origin);\n",
            encoding="utf-8",
        )
        third = runner.apply_pending()
        assert [m.version for m in third] == ["012"]
        kept = db.query_one("SELECT name FROM projects WHERE id = 'p-keep'")
        assert kept is not None and kept["name"] == "KeepMe"

        # 篡改已应用的迁移脚本必须被校验拦截
        (mig_dir / "012_add_project_origin_index.sql").write_text(
            "-- tampered\nCREATE INDEX IF NOT EXISTS idx_projects_origin ON projects(origin);\n",
            encoding="utf-8",
        )
        with pytest.raises(MigrationError):
            runner.apply_pending()


def test_concurrent_writes_and_reads_via_serialized_queue(runtime: MemoryOSRuntime) -> None:
    def _create_one(index: int) -> str:
        project = runtime.projects.create_project(
            name=f"ConcurrentProject-{index}",
            project_type="python",
            tech_stack=["Python", "SQLite"],
        )
        # 写入后立即并发读
        fetched = runtime.projects.get_project(project.id)
        assert fetched is not None
        return project.id

    with ThreadPoolExecutor(max_workers=12) as pool:
        created_ids = list(pool.map(_create_one, range(30)))

    assert len(set(created_ids)) == 30
    all_projects = runtime.projects.list_projects(limit=100)
    assert len(all_projects) == 30


def test_online_backup_produces_consistent_snapshot(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    project = runtime.projects.create_project(name="BackupTarget", description="Online backup test")
    backup_file = tmp_path / "backups" / "snapshot.db"
    runtime.db.backup_to(backup_file)

    assert backup_file.is_file()
    conn = sqlite3.connect(str(backup_file))
    try:
        row = conn.execute("SELECT name FROM projects WHERE id = ?", (project.id,)).fetchone()
        assert row is not None and row[0] == "BackupTarget"
    finally:
        conn.close()
