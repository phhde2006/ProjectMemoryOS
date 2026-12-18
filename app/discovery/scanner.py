"""本地目录只读扫描引擎（Local Directory Scanner）。

核心安全与工程约束：
- 仅允许扫描已在 source_registry 注册且启用的本地目录，拒绝扫描未注册目录。
- 扫描过程严格只读，严禁修改、重命名或删除用户原始项目文件。
- 扫描前优先经过 ExclusionEngine 过滤，敏感文件绝不读取内容。
- 大文件默认仅记录元数据（metadata_only=True），不读取全部字节。
- 支持初始扫描（initial）与增量扫描（incremental）、进度回调与扫描历史追踪。
"""

from __future__ import annotations

import logging
import os
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.core.audit import AuditManager
from app.core.config import AppConfig
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.core.models import SourceType
from app.discovery.candidate_queue import CandidateEventType, CandidateQueue
from app.discovery.exclusions import ExclusionEngine
from app.discovery.source_manager import SourceRegistryManager
from app.storage.database import DatabaseManager
from app.storage.hashing import compute_file_sha256


@dataclass(frozen=True)
class ScanProgress:
    run_id: str
    source_id: str
    files_seen: int
    files_excluded: int
    candidates_created: int
    files_unchanged: int
    current_path: str


class ScanRunRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_id: str
    scan_mode: str
    status: str
    files_seen: int
    files_excluded: int
    candidates_created: int
    files_unchanged: int
    started_at: str
    finished_at: str | None = None
    error_message: str = ""


class LocalDirectoryScanner:
    """只读初始扫描与增量扫描引擎。"""

    def __init__(
        self,
        config: AppConfig,
        db: DatabaseManager,
        sources: SourceRegistryManager,
        exclusions: ExclusionEngine,
        candidates: CandidateQueue,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._sources = sources
        self._exclusions = exclusions
        self._candidates = candidates
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.scanner")

    def scan_source(
        self,
        source_id: str,
        *,
        incremental: bool = False,
        progress_callback: Callable[[ScanProgress], None] | None = None,
        actor: str = "system",
    ) -> ScanRunRecord:
        """扫描指定已注册本地目录（严格只读）。"""
        source = self._sources.get_source(source_id)
        if source is None:
            raise EntityNotFoundError(f"未找到已注册数据源，拒绝扫描: {source_id}")
        if source.source_type != SourceType.LOCAL_DIRECTORY:
            raise ValidationError(f"数据源不是本地目录类型: {source.source_type}")
        if not source.enabled:
            raise ValidationError(f"数据源已暂停，请恢复后再扫描: {source.source_location}")

        root = Path(source.source_location).resolve()
        if not root.is_dir():
            raise ValidationError(f"注册目录当前不可访问: {root}")

        run_id = str(uuid.uuid4())
        scan_mode = "incremental" if incremental else "initial"
        started_at = datetime.now(timezone.utc).isoformat()
        large_threshold_bytes = self._config.settings.storage.large_file_threshold_mb * 1024 * 1024
        chunk_size = self._config.settings.storage.hash_chunk_size_bytes

        self._create_scan_run(run_id, source_id, scan_mode, started_at)

        existing_states = self._load_source_states(source_id)
        seen_paths: set[str] = set()
        files_seen = 0
        files_excluded = 0
        candidates_created = 0
        files_unchanged = 0

        try:
            for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
                # 先按排除规则剪枝子目录（不进入 node_modules/.venv/.git 等）
                kept_dirs: list[str] = []
                for dname in dirnames:
                    full_dir = Path(dirpath) / dname
                    decision = self._exclusions.check_directory(full_dir)
                    if decision.excluded:
                        files_excluded += 1
                        continue
                    kept_dirs.append(dname)
                dirnames[:] = kept_dirs

                for fname in filenames:
                    full_file = Path(dirpath) / fname
                    files_seen += 1
                    decision = self._exclusions.check_file(full_file)
                    if decision.excluded:
                        files_excluded += 1
                        continue

                    try:
                        st = full_file.stat()
                    except OSError:
                        files_excluded += 1
                        continue

                    file_str = str(full_file.resolve())
                    seen_paths.add(file_str)
                    file_size = int(st.st_size)
                    mtime_ns = int(st.st_mtime_ns)
                    prev = existing_states.get(file_str)

                    # 增量扫描快速跳过未变化文件
                    if (
                        incremental
                        and prev is not None
                        and prev["file_size"] == file_size
                        and prev["mtime_ns"] == mtime_ns
                    ):
                        files_unchanged += 1
                        continue

                    metadata_only = (
                        self._config.sources.scan_options.large_file_metadata_only
                        and file_size >= large_threshold_bytes
                    )
                    content_hash = ""
                    if not metadata_only:
                        try:
                            content_hash, _ = compute_file_sha256(full_file, chunk_size=chunk_size)
                        except OSError:
                            files_excluded += 1
                            continue

                    # 增量扫描哈希未变化（仅 mtime 变动）
                    if (
                        incremental
                        and prev is not None
                        and content_hash
                        and prev["content_hash"] == content_hash
                    ):
                        self._upsert_file_state(
                            source_id, file_str, file_size, mtime_ns, content_hash, metadata_only
                        )
                        files_unchanged += 1
                        continue

                    event_type = (
                        CandidateEventType.MODIFIED
                        if (incremental and prev is not None)
                        else CandidateEventType.DISCOVERED
                    )
                    _, newly_created = self._candidates.enqueue(
                        source_id=source_id,
                        source_type=SourceType.LOCAL_DIRECTORY,
                        file_path=file_str,
                        event_type=event_type,
                        content_hash=content_hash,
                        file_size=file_size,
                        metadata_only=metadata_only,
                        details={
                            "scan_run_id": run_id,
                            "scan_mode": scan_mode,
                            "extension": full_file.suffix.lower(),
                        },
                    )
                    if newly_created:
                        candidates_created += 1

                    self._upsert_file_state(
                        source_id, file_str, file_size, mtime_ns, content_hash, metadata_only
                    )

                    if progress_callback is not None and (files_seen % 25 == 0 or newly_created):
                        progress_callback(
                            ScanProgress(
                                run_id=run_id,
                                source_id=source_id,
                                files_seen=files_seen,
                                files_excluded=files_excluded,
                                candidates_created=candidates_created,
                                files_unchanged=files_unchanged,
                                current_path=file_str,
                            )
                        )

            # 增量扫描检测已被删除的文件
            if incremental:
                deleted_paths = set(existing_states.keys()) - seen_paths
                for missing_path in deleted_paths:
                    prev_state = existing_states[missing_path]
                    _, newly_created = self._candidates.enqueue(
                        source_id=source_id,
                        source_type=SourceType.LOCAL_DIRECTORY,
                        file_path=missing_path,
                        event_type=CandidateEventType.DELETED,
                        content_hash=prev_state["content_hash"],
                        file_size=prev_state["file_size"],
                        metadata_only=bool(prev_state["metadata_only"]),
                        details={"scan_run_id": run_id, "scan_mode": scan_mode},
                    )
                    if newly_created:
                        candidates_created += 1
                    self._delete_file_state(source_id, missing_path)

            finished_at = datetime.now(timezone.utc).isoformat()
            self._sources.update_scan_cursor(source_id, scanned_at=finished_at)
            record = self._finish_scan_run(
                run_id=run_id,
                status="completed",
                files_seen=files_seen,
                files_excluded=files_excluded,
                candidates_created=candidates_created,
                files_unchanged=files_unchanged,
                finished_at=finished_at,
                error_message="",
                actor=actor,
                source_id=source_id,
            )
            self._logger.info(
                "本地目录扫描完成",
                extra={
                    "run_id": run_id,
                    "source_id": source_id,
                    "scan_mode": scan_mode,
                    "files_seen": files_seen,
                    "files_excluded": files_excluded,
                    "candidates_created": candidates_created,
                },
            )
            return record
        except Exception as exc:
            finished_at = datetime.now(timezone.utc).isoformat()
            self._finish_scan_run(
                run_id=run_id,
                status="failed",
                files_seen=files_seen,
                files_excluded=files_excluded,
                candidates_created=candidates_created,
                files_unchanged=files_unchanged,
                finished_at=finished_at,
                error_message=str(exc),
                actor=actor,
                source_id=source_id,
            )
            raise

    def list_scan_history(
        self,
        *,
        source_id: str | None = None,
        limit: int = 50,
    ) -> list[ScanRunRecord]:
        if source_id is not None:
            rows = self._db.query_all(
                """
                SELECT * FROM scan_runs
                WHERE source_id = ?
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (source_id, limit),
            )
        else:
            rows = self._db.query_all(
                "SELECT * FROM scan_runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            )
        return [
            ScanRunRecord(
                id=row["id"],
                source_id=row["source_id"],
                scan_mode=row["scan_mode"],
                status=row["status"],
                files_seen=int(row["files_seen"]),
                files_excluded=int(row["files_excluded"]),
                candidates_created=int(row["candidates_created"]),
                files_unchanged=int(row["files_unchanged"]),
                started_at=row["started_at"],
                finished_at=row["finished_at"],
                error_message=row["error_message"],
            )
            for row in rows
        ]

    def _load_source_states(self, source_id: str) -> dict[str, dict]:
        rows = self._db.query_all(
            """
            SELECT file_path, file_size, mtime_ns, content_hash, metadata_only
            FROM source_file_state
            WHERE source_id = ?
            """,
            (source_id,),
        )
        return {
            row["file_path"]: {
                "file_size": int(row["file_size"]),
                "mtime_ns": int(row["mtime_ns"]),
                "content_hash": row["content_hash"],
                "metadata_only": bool(row["metadata_only"]),
            }
            for row in rows
        }

    def _upsert_file_state(
        self,
        source_id: str,
        file_path: str,
        file_size: int,
        mtime_ns: int,
        content_hash: str,
        metadata_only: bool,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()

        def _write(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO source_file_state (
                    id, source_id, file_path, file_size, mtime_ns,
                    content_hash, metadata_only, last_seen_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id, file_path) DO UPDATE SET
                    file_size = excluded.file_size,
                    mtime_ns = excluded.mtime_ns,
                    content_hash = excluded.content_hash,
                    metadata_only = excluded.metadata_only,
                    last_seen_at = excluded.last_seen_at
                """,
                (
                    str(uuid.uuid4()),
                    source_id,
                    file_path,
                    file_size,
                    mtime_ns,
                    content_hash,
                    1 if metadata_only else 0,
                    now,
                ),
            )

        self._db.write_transaction(_write)

    def _delete_file_state(self, source_id: str, file_path: str) -> None:
        self._db.write_transaction(
            lambda conn: conn.execute(
                "DELETE FROM source_file_state WHERE source_id = ? AND file_path = ?",
                (source_id, file_path),
            )
        )

    def _create_scan_run(self, run_id: str, source_id: str, scan_mode: str, started_at: str) -> None:
        self._db.write_transaction(
            lambda conn: conn.execute(
                """
                INSERT INTO scan_runs (id, source_id, scan_mode, status, started_at)
                VALUES (?, ?, ?, 'running', ?)
                """,
                (run_id, source_id, scan_mode, started_at),
            )
        )

    def _finish_scan_run(
        self,
        *,
        run_id: str,
        status: str,
        files_seen: int,
        files_excluded: int,
        candidates_created: int,
        files_unchanged: int,
        finished_at: str,
        error_message: str,
        actor: str,
        source_id: str,
    ) -> ScanRunRecord:
        def _write(conn: sqlite3.Connection) -> ScanRunRecord:
            conn.execute(
                """
                UPDATE scan_runs
                SET status = ?,
                    files_seen = ?,
                    files_excluded = ?,
                    candidates_created = ?,
                    files_unchanged = ?,
                    finished_at = ?,
                    error_message = ?
                WHERE id = ?
                """,
                (
                    status,
                    files_seen,
                    files_excluded,
                    candidates_created,
                    files_unchanged,
                    finished_at,
                    error_message,
                    run_id,
                ),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="discovery.scan_completed" if status == "completed" else "discovery.scan_failed",
                target_type="source",
                target_id=source_id,
                details={
                    "run_id": run_id,
                    "files_seen": files_seen,
                    "files_excluded": files_excluded,
                    "candidates_created": candidates_created,
                },
            )
            row = conn.execute("SELECT * FROM scan_runs WHERE id = ?", (run_id,)).fetchone()
            assert row is not None
            return ScanRunRecord(
                id=row["id"],
                source_id=row["source_id"],
                scan_mode=row["scan_mode"],
                status=row["status"],
                files_seen=int(row["files_seen"]),
                files_excluded=int(row["files_excluded"]),
                candidates_created=int(row["candidates_created"]),
                files_unchanged=int(row["files_unchanged"]),
                started_at=row["started_at"],
                finished_at=row["finished_at"],
                error_message=row["error_message"],
            )

        return self._db.write_transaction(_write)
