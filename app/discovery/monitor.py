"""基于 Watchdog 的实时文件监控服务（File Monitor Service）。

实现规范第 5.2 节全部要求：
- 仅监控已注册且启用的本地目录。
- 检测新建（created）、修改（modified）、删除（deleted）、重命名（renamed）。
- 内置去抖（debouncing）、稳定文件检测（stable-file detection）、
  重复事件抑制（duplicate suppression）、哈希比对（hash comparison）、
  被锁文件重试（retry for locked files）与持久化候选事件队列。
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.core.config import AppConfig
from app.core.models import SourceType
from app.discovery.candidate_queue import CandidateEventType, CandidateQueue
from app.discovery.exclusions import ExclusionEngine
from app.discovery.source_manager import SourceRegistryManager
from app.storage.database import DatabaseManager
from app.storage.hashing import compute_file_sha256


@dataclass
class _PendingEvent:
    source_id: str
    file_path: str
    event_type: CandidateEventType
    due_monotonic: float
    previous_path: str | None = None
    retries: int = 0


class _RegisteredDirHandler(FileSystemEventHandler):
    def __init__(self, source_id: str, monitor: FileMonitorService) -> None:
        super().__init__()
        self._source_id = source_id
        self._monitor = monitor

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._monitor._schedule_raw_event(
                self._source_id, str(event.src_path), CandidateEventType.CREATED
            )

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._monitor._schedule_raw_event(
                self._source_id, str(event.src_path), CandidateEventType.MODIFIED
            )

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._monitor._schedule_raw_event(
                self._source_id, str(event.src_path), CandidateEventType.DELETED
            )

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._monitor._schedule_raw_event(
                self._source_id,
                str(event.dest_path),
                CandidateEventType.RENAMED,
                previous_path=str(event.src_path),
            )


class FileMonitorService:
    """只监控已注册目录的 Watchdog 实时发现服务。"""

    def __init__(
        self,
        config: AppConfig,
        db: DatabaseManager,
        sources: SourceRegistryManager,
        exclusions: ExclusionEngine,
        candidates: CandidateQueue,
        *,
        debounce_seconds: float = 0.25,
        stability_wait_seconds: float = 0.08,
        max_lock_retries: int = 4,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._sources = sources
        self._exclusions = exclusions
        self._candidates = candidates
        self._debounce_seconds = debounce_seconds
        self._stability_wait_seconds = stability_wait_seconds
        self._max_lock_retries = max_lock_retries
        self._logger = logger or logging.getLogger("pmos.monitor")

        self._lock = threading.Lock()
        self._observer: Any = None
        self._watches: dict[str, Any] = {}
        self._pending: dict[tuple[str, str], _PendingEvent] = {}
        self._stop_event = threading.Event()
        self._paused = False
        self._worker_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._observer is not None and not self._stop_event.is_set()

    @property
    def is_paused(self) -> bool:
        return self._paused

    def start(self) -> None:
        with self._lock:
            if self._observer is not None:
                return
            self._stop_event.clear()
            self._paused = False
            self._observer = Observer()
            self._sync_watches_locked()
            self._observer.start()
            self._worker_thread = threading.Thread(
                target=self._flush_loop,
                name="pmos-monitor-debouncer",
                daemon=True,
            )
            self._worker_thread.start()
        self._logger.info("实时文件监控服务已启动", extra={"watched_count": len(self._watches)})

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            observer = self._observer
            worker = self._worker_thread
            self._observer = None
            self._worker_thread = None
            self._watches.clear()
            self._pending.clear()

        if observer is not None:
            observer.stop()
            observer.join(timeout=5.0)
        if worker is not None:
            worker.join(timeout=5.0)
        self._logger.info("实时文件监控服务已停止")

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def sync_watches(self) -> list[str]:
        with self._lock:
            return self._sync_watches_locked()

    def _sync_watches_locked(self) -> list[str]:
        if self._observer is None:
            return []
        desired = {
            src.id: src
            for src in self._sources.list_sources(
                source_type=SourceType.LOCAL_DIRECTORY, enabled_only=True
            )
            if Path(src.source_location).is_dir()
        }

        for sid in list(self._watches.keys()):
            if sid not in desired:
                watch = self._watches.pop(sid)
                try:
                    self._observer.unschedule(watch)
                except Exception:
                    pass

        for sid, src in desired.items():
            if sid not in self._watches:
                handler = _RegisteredDirHandler(sid, self)
                watch = self._observer.schedule(handler, src.source_location, recursive=True)
                self._watches[sid] = watch

        return list(self._watches.keys())

    def _schedule_raw_event(
        self,
        source_id: str,
        raw_path: str,
        event_type: CandidateEventType,
        *,
        previous_path: str | None = None,
    ) -> None:
        if self._paused or self._stop_event.is_set():
            return
        resolved = str(Path(raw_path).resolve())
        if self._exclusions.check_file(resolved).excluded:
            return

        key = (source_id, resolved)
        due = time.monotonic() + self._debounce_seconds
        with self._lock:
            existing = self._pending.get(key)
            if existing is not None:
                # 若先 created 后紧跟 modified，保留 created 或升级为 deleted/renamed
                if event_type in (CandidateEventType.DELETED, CandidateEventType.RENAMED):
                    merged_type = event_type
                elif existing.event_type == CandidateEventType.CREATED and event_type == CandidateEventType.MODIFIED:
                    merged_type = CandidateEventType.CREATED
                else:
                    merged_type = event_type
                self._pending[key] = _PendingEvent(
                    source_id=source_id,
                    file_path=resolved,
                    event_type=merged_type,
                    due_monotonic=due,
                    previous_path=previous_path or existing.previous_path,
                    retries=0,
                )
            else:
                self._pending[key] = _PendingEvent(
                    source_id=source_id,
                    file_path=resolved,
                    event_type=event_type,
                    due_monotonic=due,
                    previous_path=previous_path,
                )

    def _flush_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            ready: list[_PendingEvent] = []
            with self._lock:
                for key in list(self._pending.keys()):
                    item = self._pending[key]
                    if item.due_monotonic <= now:
                        ready.append(self._pending.pop(key))

            for item in ready:
                if self._stop_event.is_set():
                    return
                self._process_event(item)

            self._stop_event.wait(0.05)

    def _is_file_stable(self, path: Path) -> tuple[bool, int, int]:
        st1 = path.stat()
        if self._stability_wait_seconds > 0:
            time.sleep(self._stability_wait_seconds)
        st2 = path.stat()
        return (st1.st_size == st2.st_size and st1.st_mtime_ns == st2.st_mtime_ns), int(st2.st_size), int(st2.st_mtime_ns)

    def _process_event(self, item: _PendingEvent) -> None:
        path = Path(item.file_path)
        if item.event_type == CandidateEventType.DELETED:
            self._candidates.enqueue(
                source_id=item.source_id,
                source_type=SourceType.LOCAL_DIRECTORY,
                file_path=item.file_path,
                event_type=CandidateEventType.DELETED,
                details={"monitor": "watchdog"},
            )
            self._db.write_transaction(
                lambda conn: conn.execute(
                    "DELETE FROM source_file_state WHERE source_id = ? AND file_path = ?",
                    (item.source_id, item.file_path),
                )
            )
            return

        if not path.is_file():
            return

        large_threshold = self._config.settings.storage.large_file_threshold_mb * 1024 * 1024
        chunk_size = self._config.settings.storage.hash_chunk_size_bytes

        try:
            stable, file_size, mtime_ns = self._is_file_stable(path)
            if not stable:
                self._requeue_for_retry(item)
                return

            metadata_only = (
                self._config.sources.scan_options.large_file_metadata_only
                and file_size >= large_threshold
            )
            content_hash = ""
            if not metadata_only:
                content_hash, _ = compute_file_sha256(path, chunk_size=chunk_size)
        except OSError:
            # Windows 下常见写入锁冲突：按上限进行退避重试
            self._requeue_for_retry(item)
            return

        # 哈希比对：若 modified 事件内容哈希完全未变则抑制噪声候选
        prev_row = self._db.query_one(
            """
            SELECT content_hash, file_size FROM source_file_state
            WHERE source_id = ? AND file_path = ?
            """,
            (item.source_id, item.file_path),
        )
        if (
            item.event_type == CandidateEventType.MODIFIED
            and prev_row is not None
            and content_hash
            and prev_row["content_hash"] == content_hash
        ):
            return

        details: dict[str, Any] = {"monitor": "watchdog", "extension": path.suffix.lower()}
        if item.previous_path:
            details["previous_path"] = item.previous_path

        self._candidates.enqueue(
            source_id=item.source_id,
            source_type=SourceType.LOCAL_DIRECTORY,
            file_path=item.file_path,
            event_type=item.event_type,
            content_hash=content_hash,
            file_size=file_size,
            metadata_only=metadata_only,
            details=details,
        )

        now_iso = datetime.now(timezone.utc).isoformat()

        def _update_state(conn: sqlite3.Connection) -> None:
            if item.previous_path:
                conn.execute(
                    "DELETE FROM source_file_state WHERE source_id = ? AND file_path = ?",
                    (item.source_id, str(Path(item.previous_path).resolve())),
                )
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
                    item.source_id,
                    item.file_path,
                    file_size,
                    mtime_ns,
                    content_hash,
                    1 if metadata_only else 0,
                    now_iso,
                ),
            )

        self._db.write_transaction(_update_state)

    def _requeue_for_retry(self, item: _PendingEvent) -> None:
        if item.retries >= self._max_lock_retries:
            self._logger.warning(
                "被锁文件重试达上限，已跳过事件",
                extra={"file_path": item.file_path, "retries": item.retries},
            )
            return
        delay = self._debounce_seconds * (2**item.retries)
        with self._lock:
            self._pending[(item.source_id, item.file_path)] = _PendingEvent(
                source_id=item.source_id,
                file_path=item.file_path,
                event_type=item.event_type,
                due_monotonic=time.monotonic() + delay,
                previous_path=item.previous_path,
                retries=item.retries + 1,
            )
