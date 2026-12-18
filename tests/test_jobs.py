"""Milestone 5 测试：持久化后台任务系统（BackgroundJobManager，规范第 17 节）。"""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.job_manager import (
    BackgroundJobManager,
    JobContext,
    JobStatus,
    JobType,
    NonRetryableJobError,
)
from tests.conftest import PROJECT_ROOT


def test_job_persistence_idempotency_and_progress(runtime: MemoryOSRuntime) -> None:
    """验证任务持久化、幂等键防重与进度上报。"""
    progress_seen: list[tuple[float, str]] = []

    def _handler(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        ctx.report_progress(0.3, "第一阶段")
        progress_seen.append((0.3, "第一阶段"))
        ctx.report_progress(0.8, "第二阶段")
        progress_seen.append((0.8, "第二阶段"))
        return {"echo": payload.get("key")}

    runtime.jobs.register_handler(JobType.VALIDATION_PROCESSING, _handler)

    j1 = runtime.jobs.submit_job(
        JobType.VALIDATION_PROCESSING,
        payload={"key": "alpha"},
        idempotency_key="idem-val-001",
        actor="test_actor",
    )
    j2 = runtime.jobs.submit_job(
        JobType.VALIDATION_PROCESSING,
        payload={"key": "alpha-duplicate"},
        idempotency_key="idem-val-001",
        actor="test_actor",
    )
    assert j1.id == j2.id
    assert j1.status == JobStatus.PENDING

    finished = runtime.jobs.run_job_now(j1.id)
    assert finished.status == JobStatus.COMPLETED
    assert finished.progress == 1.0
    assert finished.result == {"echo": "alpha"}
    assert len(progress_seen) == 2


def test_job_bounded_retry_and_exhaustion(runtime: MemoryOSRuntime) -> None:
    """验证瞬时失败进入 retry_scheduled 并受有界重试保护，超过上限后进入 failed。"""
    attempts = {"count": 0}
    runtime.jobs._config.base_retry_delay_seconds = 0.05  # noqa: SLF001
    runtime.jobs._config.poll_interval_seconds = 0.03  # noqa: SLF001

    def _flaky(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        attempts["count"] += 1
        if payload.get("always_fail"):
            raise RuntimeError("transient network error")
        if attempts["count"] < 2:
            raise RuntimeError("temporary glitch")
        return {"recovered_on_attempt": attempts["count"]}

    runtime.jobs.register_handler(JobType.GITHUB_SYNC, _flaky)
    runtime.jobs.start()
    try:
        # 第一次失败，第二次成功
        j_ok = runtime.jobs.submit_job(JobType.GITHUB_SYNC, payload={"always_fail": False}, max_retries=2)
        res_ok = runtime.jobs.wait_for_job(j_ok.id, timeout=8.0)
        assert res_ok.status == JobStatus.COMPLETED
        assert res_ok.retry_count == 1
        assert res_ok.result["recovered_on_attempt"] == 2

        # 持续失败，达到 max_retries=1 后终态失败
        j_fail = runtime.jobs.submit_job(JobType.GITHUB_SYNC, payload={"always_fail": True}, max_retries=1)
        res_fail = runtime.jobs.wait_for_job(j_fail.id, timeout=8.0)
        assert res_fail.status == JobStatus.FAILED
        assert res_fail.retry_count == 2
        assert "transient network error" in res_fail.error_message
    finally:
        runtime.jobs.stop()


def test_ai_expensive_jobs_strictly_serialized(runtime: MemoryOSRuntime) -> None:
    """验证昂贵 AI 任务严格遵守 max_concurrent_ai_jobs=1，防止并发失控与预算暴涨。"""
    runtime.jobs._config.max_concurrent_jobs = 3  # noqa: SLF001
    runtime.jobs._config.max_concurrent_ai_jobs = 1  # noqa: SLF001
    runtime.jobs._config.poll_interval_seconds = 0.02  # noqa: SLF001

    lock = threading.Lock()
    state = {"active_ai": 0, "peak_ai": 0}

    def _slow_ai(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        with lock:
            state["active_ai"] += 1
            state["peak_ai"] = max(state["peak_ai"], state["active_ai"])
        try:
            time.sleep(0.18)
            return {"idx": payload["idx"]}
        finally:
            with lock:
                state["active_ai"] -= 1

    runtime.jobs.register_handler(JobType.AI_SUMMARIZATION, _slow_ai)
    runtime.jobs.start()
    try:
        j1 = runtime.jobs.submit_job(JobType.AI_SUMMARIZATION, payload={"idx": 1})
        j2 = runtime.jobs.submit_job(JobType.AI_SUMMARIZATION, payload={"idx": 2})
        j3 = runtime.jobs.submit_job(JobType.AI_SUMMARIZATION, payload={"idx": 3})

        for j in (j1, j2, j3):
            done = runtime.jobs.wait_for_job(j.id, timeout=10.0)
            assert done.status == JobStatus.COMPLETED

        assert state["peak_ai"] == 1
    finally:
        runtime.jobs.stop()


def test_job_cancellation_pending_and_running(runtime: MemoryOSRuntime) -> None:
    """验证待执行任务立即取消，运行中任务协作式安全取消。"""
    # 1. Pending 直接取消
    j_pending = runtime.jobs.submit_job(JobType.INTEGRITY_VERIFICATION, payload={})
    cancelled = runtime.jobs.cancel_job(j_pending.id, actor="user")
    assert cancelled.status == JobStatus.CANCELLED
    assert cancelled.cancel_requested is True

    # 2. Running 协作取消
    started = threading.Event()
    runtime.jobs._config.poll_interval_seconds = 0.02  # noqa: SLF001

    def _cancellable(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        started.set()
        for _ in range(100):
            ctx.raise_if_cancelled()
            time.sleep(0.02)
        return {"finished": True}

    runtime.jobs.register_handler(JobType.KNOWLEDGE_EXTRACTION, _cancellable)
    runtime.jobs.start()
    try:
        j_run = runtime.jobs.submit_job(JobType.KNOWLEDGE_EXTRACTION, payload={})
        assert started.wait(timeout=5.0)
        runtime.jobs.cancel_job(j_run.id, actor="user")
        done = runtime.jobs.wait_for_job(j_run.id, timeout=5.0)
        assert done.status == JobStatus.CANCELLED
    finally:
        runtime.jobs.stop()


def test_job_recovery_after_process_restart(isolated_env: dict[str, str]) -> None:
    """模拟进程崩溃重启后，处于 running 状态的持久化任务自动恢复并完成执行。"""
    config1 = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    with MemoryOSRuntime(config1, logger_name=f"pmos.jobr1.{uuid.uuid4().hex[:6]}") as rt1:
        job = rt1.jobs.submit_job(JobType.INTEGRITY_VERIFICATION, payload={"verify_hash": False}, max_retries=2)
        # 模拟进程意外崩溃时任务卡在 running 状态
        rt1.db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE jobs SET status = 'running', started_at = created_at WHERE id = ?",
                (job.id,),
            )
        )
        stuck = rt1.jobs.get_job(job.id)
        assert stuck is not None and stuck.status == JobStatus.RUNNING
        job_id = job.id

    # 重启新运行时，自动恢复并执行完成
    config2 = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    with MemoryOSRuntime(config2, logger_name=f"pmos.jobr2.{uuid.uuid4().hex[:6]}") as rt2:
        rt2.jobs._config.poll_interval_seconds = 0.02  # noqa: SLF001
        recovered = rt2.jobs.recover_interrupted_jobs()
        assert len(recovered) == 1
        assert recovered[0].id == job_id
        assert recovered[0].status == JobStatus.RETRY_SCHEDULED
        assert recovered[0].retry_count == 1

        rt2.jobs.start(recover_on_start=False)
        try:
            finished = rt2.jobs.wait_for_job(job_id, timeout=8.0)
            assert finished.status == JobStatus.COMPLETED
            assert finished.result["total_checked"] == 0
        finally:
            rt2.jobs.stop()


def test_builtin_directory_scan_and_notion_honest_failure(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    """验证内置目录扫描后台任务与未授权 Notion 任务的诚实非重试报错。"""
    src = runtime.sources.register_directory(sample_workspace["root"])
    scan_job = runtime.jobs.submit_job(
        JobType.INITIAL_DIRECTORY_SCAN,
        payload={"source_id": src.id, "actor": "test"},
    )
    scan_done = runtime.jobs.run_job_now(scan_job.id)
    assert scan_done.status == JobStatus.COMPLETED
    assert scan_done.result["total_candidates"] >= 3

    notion_job = runtime.jobs.submit_job(JobType.NOTION_SYNC, payload={"full_sync": False})
    notion_done = runtime.jobs.run_job_now(notion_job.id)
    assert notion_done.status == JobStatus.FAILED
    assert notion_done.retry_count == 0  # NonRetryableJobError 不空耗重试
    assert "Blocked by external authorization" in notion_done.error_message
