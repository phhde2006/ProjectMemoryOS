"""持久化后台任务队列管理器（Background Job Manager，规范第 17 节）。

核心特性：
- 持久化存储于 SQLite `jobs` 表，应用重启后可自动恢复被中断的 `running` 任务。
- 支持全部 10 类规范后台任务与 6 种标准状态机流转。
- 支持幂等键（idempotency_key）防重、进度上报、有界指数退避重试与安全协作式取消。
- 独立限制全局并发与昂贵 AI 任务并发（默认 AI 任务并发上限为 1），防止资源与预算失控。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.config import JobsConfig
from app.core.exceptions import EntityNotFoundError, MemoryOSError, ValidationError
from app.storage.database import DatabaseManager


class JobType(StrEnum):
    INITIAL_DIRECTORY_SCAN = "initial_directory_scan"
    INCREMENTAL_SCAN = "incremental_scan"
    GITHUB_SYNC = "github_sync"
    ASSET_CLASSIFICATION = "asset_classification"
    AI_SUMMARIZATION = "ai_summarization"
    KNOWLEDGE_EXTRACTION = "knowledge_extraction"
    VALIDATION_PROCESSING = "validation_processing"
    NOTION_SYNC = "notion_sync"
    BACKUP = "backup"
    INTEGRITY_VERIFICATION = "integrity_verification"
    # v2.0 Personal Memory OS 任务类型
    WIKI_INGEST = "wiki_ingest"
    INBOX_PROCESS = "inbox_process"
    VAULT_SYNC = "vault_sync"
    PERIODIC_REVIEW = "periodic_review"
    AUTOMATION_TICK = "automation_tick"


AI_EXPENSIVE_JOB_TYPES: frozenset[JobType] = frozenset(
    {
        JobType.ASSET_CLASSIFICATION,
        JobType.AI_SUMMARIZATION,
        JobType.KNOWLEDGE_EXTRACTION,
        JobType.WIKI_INGEST,
        JobType.INBOX_PROCESS,
    }
)


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRY_SCHEDULED = "retry_scheduled"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
)


class JobCancelledError(MemoryOSError):
    """任务执行期间响应协作式取消请求时抛出。"""


class NonRetryableJobError(MemoryOSError):
    """不可通过重试解决的确定性错误（如外部授权缺失或非法配置）。"""


class JobRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    job_type: JobType
    status: JobStatus
    payload: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    progress_message: str = ""
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=3, ge=0)
    idempotency_key: str | None = None
    actor: str = "system"
    cancel_requested: bool = False
    error_message: str = ""
    next_retry_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    created_at: str
    updated_at: str


class JobContext:
    """传递给具体任务处理器的运行时控制上下文。"""

    def __init__(self, manager: BackgroundJobManager, job_id: str) -> None:
        self._manager = manager
        self.job_id = job_id

    def report_progress(self, progress: float, message: str = "") -> None:
        clamped = max(0.0, min(1.0, float(progress)))
        self._manager._update_progress(self.job_id, clamped, message)

    def is_cancel_requested(self) -> bool:
        return self._manager._is_cancel_requested(self.job_id)

    def raise_if_cancelled(self) -> None:
        if self.is_cancel_requested():
            raise JobCancelledError(f"任务 {self.job_id} 已按请求安全取消")


JobHandler = Callable[[dict[str, Any], JobContext], dict[str, Any]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    return (dt or _utc_now()).isoformat()


class BackgroundJobManager:
    """基于 SQLite 持久化与线程池的后台任务调度器。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        config: JobsConfig | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._config = config or JobsConfig()
        self._logger = logger or logging.getLogger("pmos.jobs")
        self._handlers: dict[JobType, JobHandler] = {}

        self._lock = threading.RLock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._active_jobs: dict[str, JobType] = {}
        self._active_futures: set[Future[Any]] = set()
        self._running = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def register_handler(self, job_type: JobType, handler: JobHandler) -> None:
        with self._lock:
            self._handlers[job_type] = handler

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> JobRecord:
        try:
            payload = json.loads(row["payload"] or "{}")
            if not isinstance(payload, dict):
                payload = {"raw": payload}
        except json.JSONDecodeError:
            payload = {}

        try:
            result = json.loads(row["result"] or "{}")
            if not isinstance(result, dict):
                result = {"raw": result}
        except json.JSONDecodeError:
            result = {}

        return JobRecord(
            id=row["id"],
            job_type=JobType(row["job_type"]),
            status=JobStatus(row["status"]),
            payload=payload,
            result=result,
            progress=float(row["progress"] or 0.0),
            progress_message=row["progress_message"] or "",
            retry_count=int(row["retry_count"] or 0),
            max_retries=int(row["max_retries"] if row["max_retries"] is not None else 3),
            idempotency_key=row["idempotency_key"],
            actor=row["actor"] or "system",
            cancel_requested=bool(row["cancel_requested"]),
            error_message=row["error_message"] or "",
            next_retry_at=row["next_retry_at"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def submit_job(
        self,
        job_type: JobType,
        payload: dict[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
        max_retries: int | None = None,
        actor: str = "system",
    ) -> JobRecord:
        """提交持久化后台任务；若提供重复幂等键则返回既有任务记录。"""
        cleaned_key = idempotency_key.strip() if idempotency_key else None
        if cleaned_key == "":
            cleaned_key = None

        retries_limit = (
            self._config.default_max_retries if max_retries is None else int(max_retries)
        )
        if retries_limit < 0 or retries_limit > 10:
            raise ValidationError("max_retries 必须在 0 到 10 之间")

        payload_dict = dict(payload or {})
        try:
            payload_json = json.dumps(payload_dict, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"任务 payload 无法序列化为 JSON: {exc}") from exc

        job_id = str(uuid.uuid4())
        now = _iso_utc()

        def _insert(conn: sqlite3.Connection) -> tuple[JobRecord, bool]:
            if cleaned_key is not None:
                existing = conn.execute(
                    "SELECT * FROM jobs WHERE idempotency_key = ?",
                    (cleaned_key,),
                ).fetchone()
                if existing is not None:
                    return self._row_to_record(existing), False

            if job_type in (JobType.NOTION_SYNC, JobType.BACKUP, JobType.VAULT_SYNC):
                existing = conn.execute(
                    "SELECT * FROM jobs WHERE job_type=? AND status IN ('pending','running','retry_scheduled') LIMIT 1",
                    (job_type.value,),
                ).fetchone()
                if existing:
                    before = self._row_to_record(existing)
                    if any(before.payload.get(k) != payload_dict.get(k) for k in
                           ("target_dir", "verify_only", "pull_only", "retry_failed_only", "full_sync", "resolution", "entity_id", "expected_rev")):
                        raise ValidationError("该通道正在处理另一项任务")
                    return before, False
            conn.execute(
                """
                INSERT INTO jobs (
                    id, job_type, status, payload, retry_count, max_retries,
                    idempotency_key, progress, progress_message, result, actor,
                    cancel_requested, error_message, next_retry_at, started_at,
                    completed_at, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 0, ?, ?, 0.0, '', '{}', ?, 0, '', NULL, NULL, NULL, ?, ?)
                """,
                (
                    job_id,
                    job_type.value,
                    JobStatus.PENDING.value,
                    payload_json,
                    retries_limit,
                    cleaned_key,
                    actor,
                    now,
                    now,
                ),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="job.submit",
                target_type="job",
                target_id=job_id,
                details={
                    "job_type": job_type.value,
                    "idempotency_key": cleaned_key,
                    "max_retries": retries_limit,
                },
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            assert row is not None
            return self._row_to_record(row), True

        record, created = self._db.write_transaction(_insert)
        if created:
            self._logger.info(
                "已提交后台任务",
                extra={"job_id": record.id, "job_type": record.job_type.value, "actor": actor},
            )
            self._wake_event.set()
        return record

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_record(row) if row is not None else None

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        job_type: JobType | None = None,
        limit: int = 100,
    ) -> list[JobRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if job_type is not None:
            clauses.append("job_type = ?")
            params.append(job_type.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._db.read_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs {where} ORDER BY created_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def cancel_job(self, job_id: str, *, actor: str = "system") -> JobRecord:
        """安全取消任务：待执行任务直接取消，运行中任务置位协作式取消标志。"""
        now = _iso_utc()

        def _cancel(conn: sqlite3.Connection) -> JobRecord:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise EntityNotFoundError(f"任务不存在: {job_id}")
            current = JobStatus(row["status"])
            if current in TERMINAL_JOB_STATUSES:
                return self._row_to_record(row)

            if current in (JobStatus.PENDING, JobStatus.RETRY_SCHEDULED):
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, cancel_requested = 1, completed_at = ?,
                        progress_message = '任务已取消', updated_at = ?
                    WHERE id = ?
                    """,
                    (JobStatus.CANCELLED.value, now, now, job_id),
                )
            else:
                # running 状态仅打标记，交由执行器在安全检查点优雅终止
                conn.execute(
                    """
                    UPDATE jobs
                    SET cancel_requested = 1, progress_message = '正在安全取消任务', updated_at = ?
                    WHERE id = ?
                    """,
                    (now, job_id),
                )

            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="job.cancel",
                target_type="job",
                target_id=job_id,
                details={"previous_status": current.value},
            )
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            assert updated is not None
            return self._row_to_record(updated)

        return self._db.write_transaction(_cancel)

    def recover_interrupted_jobs(self, *, actor: str = "system") -> list[JobRecord]:
        """应用启动时恢复上次意外中断的 running 任务。"""
        now = _iso_utc()

        def _recover(conn: sqlite3.Connection) -> list[JobRecord]:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status = ?",
                (JobStatus.RUNNING.value,),
            ).fetchall()
            recovered: list[JobRecord] = []
            for row in rows:
                job_id = row["id"]
                retry_count = int(row["retry_count"] or 0) + 1
                max_retries = int(row["max_retries"] if row["max_retries"] is not None else 3)
                if retry_count <= max_retries:
                    new_status = JobStatus.RETRY_SCHEDULED
                    completed_at = None
                    next_retry_at = now
                    err = "Recovered after application restart; scheduled for retry"
                else:
                    new_status = JobStatus.FAILED
                    completed_at = now
                    next_retry_at = None
                    err = "Interrupted by application restart and exceeded max_retries"

                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, retry_count = ?, error_message = ?,
                        next_retry_at = ?, completed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_status.value, retry_count, err, next_retry_at, completed_at, now, job_id),
                )
                self._audit.record_in_tx(
                    conn,
                    actor=actor,
                    action="job.recover",
                    target_type="job",
                    target_id=job_id,
                    details={"new_status": new_status.value, "retry_count": retry_count},
                )
                updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if updated is not None:
                    recovered.append(self._row_to_record(updated))
            return recovered

        records = self._db.write_transaction(_recover)
        if records:
            self._logger.warning(
                "检测到上次进程退出时中断的后台任务并已恢复",
                extra={"recovered_count": len(records), "job_ids": [r.id for r in records]},
            )
            self._wake_event.set()
        return records

    def start(self, *, recover_on_start: bool = True) -> None:
        """启动后台调度循环与工作线程池（幂等）。"""
        with self._lock:
            if self._running:
                return
            from app.workbench.lock import exclusive
            self._lease = exclusive(self._db.db_path, "worker")
            if self._lease is None:
                return
            if recover_on_start:
                self.recover_interrupted_jobs()
            self._stop_event.clear()
            self._executor = ThreadPoolExecutor(
                max_workers=self._config.max_concurrent_jobs,
                thread_name_prefix="pmos-job-worker",
            )
            self._running = True
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop,
                name="pmos-job-scheduler",
                daemon=True,
            )
            self._scheduler_thread.start()
            self._wake_event.set()

    def stop(self, timeout: float = 5.0) -> None:
        """优雅停止调度循环并等待在途工作线程退出。"""
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._stop_event.set()
            self._wake_event.set()
            sched = self._scheduler_thread
            executor = self._executor
            self._scheduler_thread = None
            self._executor = None

        if sched is not None and sched.is_alive():
            sched.join(timeout=timeout)
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=False)
        self._lease.close()

    def wait_for_job(self, job_id: str, *, timeout: float = 15.0) -> JobRecord:
        """轮询等待任务到达终态（常用于集成测试与同步调用方）。"""
        deadline = time.monotonic() + timeout
        while True:
            rec = self.get_job(job_id)
            if rec is None:
                raise EntityNotFoundError(f"任务不存在: {job_id}")
            if rec.status in TERMINAL_JOB_STATUSES:
                return rec
            if time.monotonic() >= deadline:
                return rec
            time.sleep(0.03)

    def run_job_now(self, job_id: str) -> JobRecord:
        """在当前线程同步执行指定待执行任务（便于无调度线程测试或命令行直跑）。"""
        claimed = self._claim_specific_job(job_id)
        if claimed is None:
            existing = self.get_job(job_id)
            if existing is None:
                raise EntityNotFoundError(f"任务不存在: {job_id}")
            return existing
        self._execute_claimed_job(claimed)
        refreshed = self.get_job(job_id)
        assert refreshed is not None
        return refreshed

    def _update_progress(self, job_id: str, progress: float, message: str) -> None:
        now = _iso_utc()
        self._db.write_transaction(
            lambda conn: conn.execute(
                """
                UPDATE jobs
                SET progress = ?, progress_message = ?, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (progress, message.strip(), now, job_id, JobStatus.RUNNING.value),
            )
        )

    def _is_cancel_requested(self, job_id: str) -> bool:
        with self._db.read_connection() as conn:
            row = conn.execute(
                "SELECT cancel_requested FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            return bool(row["cancel_requested"]) if row is not None else False

    def _active_counts(self) -> tuple[int, int]:
        with self._lock:
            total = len(self._active_jobs)
            ai_count = sum(1 for jt in self._active_jobs.values() if jt in AI_EXPENSIVE_JOB_TYPES)
            return total, ai_count

    def _claim_specific_job(self, job_id: str) -> JobRecord | None:
        now = _iso_utc()

        def _claim(conn: sqlite3.Connection) -> JobRecord | None:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return None
            if JobStatus(row["status"]) not in (JobStatus.PENDING, JobStatus.RETRY_SCHEDULED):
                return None
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, started_at = COALESCE(started_at, ?),
                    next_retry_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (JobStatus.RUNNING.value, now, now, job_id),
            )
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_record(updated) if updated is not None else None

        return self._db.write_transaction(_claim)

    def _claim_next_due_job(self, *, allow_ai_jobs: bool) -> JobRecord | None:
        now = _iso_utc()
        ai_values = tuple(jt.value for jt in AI_EXPENSIVE_JOB_TYPES)

        def _claim(conn: sqlite3.Connection) -> JobRecord | None:
            if allow_ai_jobs:
                row = conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status = 'pending'
                       OR (status = 'retry_scheduled' AND (next_retry_at IS NULL OR next_retry_at <= ?))
                    ORDER BY created_at ASC
                    LIMIT 1
                    """,
                    (now,),
                ).fetchone()
            else:
                placeholders = ", ".join("?" for _ in ai_values)
                row = conn.execute(
                    f"""
                    SELECT * FROM jobs
                    WHERE (status = 'pending'
                           OR (status = 'retry_scheduled' AND (next_retry_at IS NULL OR next_retry_at <= ?)))
                      AND job_type NOT IN ({placeholders})
                    ORDER BY created_at ASC
                    LIMIT 1
                    """,
                    (now, *ai_values),
                ).fetchone()

            if row is None:
                return None
            job_id = row["id"]
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, started_at = COALESCE(started_at, ?),
                    next_retry_at = NULL, updated_at = ?
                WHERE id = ? AND status IN ('pending', 'retry_scheduled')
                """,
                (JobStatus.RUNNING.value, now, now, job_id),
            )
            if conn.total_changes == 0:
                return None
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_record(updated) if updated is not None else None

        return self._db.write_transaction(_claim)

    def _scheduler_loop(self) -> None:
        while not self._stop_event.is_set():
            dispatched = False
            while not self._stop_event.is_set():
                total_active, ai_active = self._active_counts()
                if total_active >= self._config.max_concurrent_jobs:
                    break
                allow_ai = ai_active < self._config.max_concurrent_ai_jobs
                job = self._claim_next_due_job(allow_ai_jobs=allow_ai)
                if job is None:
                    break

                with self._lock:
                    if not self._running or self._executor is None:
                        break
                    self._active_jobs[job.id] = job.job_type
                    future = self._executor.submit(self._execute_worker_wrapper, job)
                    self._active_futures.add(future)
                    future.add_done_callback(self._on_future_done)
                dispatched = True

            if not dispatched:
                self._wake_event.wait(timeout=self._config.poll_interval_seconds)
                self._wake_event.clear()

    def _on_future_done(self, future: Future[Any]) -> None:
        with self._lock:
            self._active_futures.discard(future)
        self._wake_event.set()

    def _execute_worker_wrapper(self, job: JobRecord) -> None:
        try:
            self._execute_claimed_job(job)
        finally:
            with self._lock:
                self._active_jobs.pop(job.id, None)
            self._wake_event.set()

    def _execute_claimed_job(self, job: JobRecord) -> None:
        handler = self._handlers.get(job.job_type)
        if handler is None:
            self._mark_failed_terminal(
                job,
                f"未注册任务类型处理器: {job.job_type.value}",
            )
            return

        ctx = JobContext(self, job.id)
        try:
            ctx.raise_if_cancelled()
            result_data = handler(dict(job.payload), ctx)
            if ctx.is_cancel_requested():
                raise JobCancelledError(f"任务 {job.id} 在完成前收到取消指令")
            self._mark_completed(job, result_data or {})
        except JobCancelledError as exc:
            self._mark_cancelled(job, str(exc))
        except NonRetryableJobError as exc:
            self._mark_failed_terminal(job, str(exc))
        except Exception as exc:  # noqa: BLE001
            self._handle_retryable_failure(job, exc)

    def _mark_completed(self, job: JobRecord, result_data: dict[str, Any]) -> None:
        now = _iso_utc()
        result_json = json.dumps(result_data, ensure_ascii=False, default=str)

        def _done(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, progress = 1.0, progress_message = '任务已完成',
                    result = ?, error_message = '', completed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (JobStatus.COMPLETED.value, result_json, now, now, job.id),
            )
            self._audit.record_in_tx(
                conn,
                actor=job.actor,
                action="job.complete",
                target_type="job",
                target_id=job.id,
                details={"job_type": job.job_type.value},
            )

        self._db.write_transaction(_done)

    def _mark_cancelled(self, job: JobRecord, reason: str) -> None:
        now = _iso_utc()

        def _cancel(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, cancel_requested = 1, progress_message = ?,
                    completed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (JobStatus.CANCELLED.value, reason, now, now, job.id),
            )
            self._audit.record_in_tx(
                conn,
                actor=job.actor,
                action="job.cancelled",
                target_type="job",
                target_id=job.id,
                details={"job_type": job.job_type.value, "reason": reason},
            )

        self._db.write_transaction(_cancel)

    def _mark_failed_terminal(self, job: JobRecord, error_message: str) -> None:
        now = _iso_utc()

        def _fail(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, error_message = ?, progress_message = '任务执行失败',
                    completed_at = ?, next_retry_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (JobStatus.FAILED.value, error_message, now, now, job.id),
            )
            self._audit.record_in_tx(
                conn,
                actor=job.actor,
                action="job.failed",
                target_type="job",
                target_id=job.id,
                details={"job_type": job.job_type.value, "error": error_message[:300]},
            )

        self._db.write_transaction(_fail)

    def _handle_retryable_failure(self, job: JobRecord, exc: Exception) -> None:
        next_retry_count = job.retry_count + 1
        err_msg = f"{type(exc).__name__}: {exc}"
        now_dt = _utc_now()
        now = _iso_utc(now_dt)

        if next_retry_count <= job.max_retries:
            delay = self._config.base_retry_delay_seconds * (2 ** (next_retry_count - 1))
            next_retry_at = _iso_utc(now_dt + timedelta(seconds=delay))

            def _schedule_retry(conn: sqlite3.Connection) -> None:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, retry_count = ?, error_message = ?,
                        progress_message = ?, next_retry_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        JobStatus.RETRY_SCHEDULED.value,
                        next_retry_count,
                        err_msg,
                        f"第 {next_retry_count}/{job.max_retries} 次重试已排期",
                        next_retry_at,
                        now,
                        job.id,
                    ),
                )
                self._audit.record_in_tx(
                    conn,
                    actor=job.actor,
                    action="job.retry_scheduled",
                    target_type="job",
                    target_id=job.id,
                    details={
                        "job_type": job.job_type.value,
                        "retry_count": next_retry_count,
                        "next_retry_at": next_retry_at,
                    },
                )

            self._db.write_transaction(_schedule_retry)
            self._logger.warning(
                "后台任务失败并进入退避重试",
                extra={"job_id": job.id, "retry_count": next_retry_count, "error": err_msg},
            )
        else:
            def _fail_exhausted(conn: sqlite3.Connection) -> None:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, retry_count = ?, error_message = ?,
                        progress_message = '超过最大重试次数，任务失败',
                        completed_at = ?, next_retry_at = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (JobStatus.FAILED.value, next_retry_count, err_msg, now, now, job.id),
                )
                self._audit.record_in_tx(
                    conn,
                    actor=job.actor,
                    action="job.failed_exhausted",
                    target_type="job",
                    target_id=job.id,
                    details={
                        "job_type": job.job_type.value,
                        "retry_count": next_retry_count,
                        "error": err_msg[:300],
                    },
                )

            self._db.write_transaction(_fail_exhausted)
            self._logger.error(
                "后台任务重试耗尽最终失败",
                extra={"job_id": job.id, "retry_count": next_retry_count, "error": err_msg},
            )
