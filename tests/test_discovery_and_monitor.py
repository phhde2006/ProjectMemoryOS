"""Milestone 2 本地目录注册、排除规则、只读扫描与 Watchdog 实时监控测试。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.core.container import MemoryOSRuntime
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.discovery.candidate_queue import CandidateEventType, CandidateStatus
from app.discovery.monitor import FileMonitorService


def test_exclusions_block_sensitive_and_noise_files(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    assert runtime.exclusions.check_directory(tmp_path / "node_modules").excluded is True
    assert runtime.exclusions.check_directory(tmp_path / ".venv").excluded is True
    assert runtime.exclusions.check_file(tmp_path / ".env").excluded is True
    assert runtime.exclusions.check_file(tmp_path / "id_rsa").excluded is True
    assert runtime.exclusions.check_file(tmp_path / "个人身份证扫描.png").excluded is True
    assert runtime.exclusions.check_file(tmp_path / "海报定稿.png").excluded is False


def test_source_registration_refuses_drive_root_and_unregistered_scan(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    drive_root = Path(tmp_path.anchor)
    with pytest.raises(ValidationError):
        runtime.sources.register_directory(drive_root)

    with pytest.raises(EntityNotFoundError):
        runtime.scanner.scan_source("non-existent-source-id")


def test_readonly_initial_and_incremental_scan(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    workspace = tmp_path / "registered_project"
    workspace.mkdir()
    (workspace / "node_modules").mkdir()
    (workspace / "node_modules" / "ignore_me.svg").write_text("<svg/>", encoding="utf-8")
    (workspace / ".env").write_text("SECRET=never_read", encoding="utf-8")
    good_file = workspace / "design_poster.png"
    good_file.write_bytes(b"PNG-DATA-V1")
    original_mtime = good_file.stat().st_mtime_ns

    # 未注册的兄弟目录绝不会被扫描
    unregistered = tmp_path / "unregistered_other"
    unregistered.mkdir()
    (unregistered / "private_unregistered.png").write_bytes(b"DO-NOT-SCAN")

    src = runtime.sources.register_directory(workspace)
    run1 = runtime.scanner.scan_source(src.id, incremental=False)
    assert run1.status == "completed"
    assert run1.candidates_created == 1
    assert good_file.stat().st_mtime_ns == original_mtime  # 严格只读未改动原文件

    pending = runtime.candidates.list_candidates(source_id=src.id, status=CandidateStatus.PENDING)
    assert len(pending) == 1
    assert pending[0].file_path == str(good_file.resolve())
    assert pending[0].event_type == CandidateEventType.DISCOVERED
    assert all("unregistered_other" not in c.file_path for c in pending)
    assert all(".env" not in c.file_path for c in pending)

    # 增量扫描无变化 -> 0 新候选
    run2 = runtime.scanner.scan_source(src.id, incremental=True)
    assert run2.candidates_created == 0
    assert run2.files_unchanged == 1

    # 修改文件并新增文件 -> 增量扫描仅产出变化项
    good_file.write_bytes(b"PNG-DATA-V2")
    new_svg = workspace / "diagram.svg"
    new_svg.write_text("<svg>new</svg>", encoding="utf-8")
    run3 = runtime.scanner.scan_source(src.id, incremental=True)
    assert run3.candidates_created == 2

    # 暂停数据源后应拒绝扫描
    runtime.sources.pause_source(src.id)
    with pytest.raises(ValidationError):
        runtime.scanner.scan_source(src.id)

    history = runtime.scanner.list_scan_history(source_id=src.id)
    assert len(history) == 3


def test_watchdog_monitor_detects_create_modify_delete_and_ignores_excluded(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    watched = tmp_path / "watched_dir"
    watched.mkdir()
    src = runtime.sources.register_directory(watched)

    monitor = FileMonitorService(
        runtime.config,
        runtime.db,
        runtime.sources,
        runtime.exclusions,
        runtime.candidates,
        debounce_seconds=0.1,
        stability_wait_seconds=0.03,
    )
    monitor.start()
    try:
        # 创建正常文件与敏感排除文件
        normal = watched / "slide_demo.pptx"
        normal.write_bytes(b"PPTX-CONTENT-1")
        (watched / ".env.local").write_text("API_KEY=123", encoding="utf-8")

        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            cands = runtime.candidates.list_candidates(source_id=src.id)
            if any(c.file_path == str(normal.resolve()) for c in cands):
                break
            time.sleep(0.08)

        cands = runtime.candidates.list_candidates(source_id=src.id)
        assert any(c.file_path == str(normal.resolve()) for c in cands)
        assert all(".env.local" not in c.file_path for c in cands)

        # 修改文件内容
        normal.write_bytes(b"PPTX-CONTENT-2-CHANGED")
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            cands = runtime.candidates.list_candidates(source_id=src.id)
            if any(c.event_type == CandidateEventType.MODIFIED for c in cands):
                break
            time.sleep(0.08)

        cands = runtime.candidates.list_candidates(source_id=src.id)
        assert any(c.event_type == CandidateEventType.MODIFIED for c in cands)

        # 删除文件
        normal.unlink()
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            cands = runtime.candidates.list_candidates(source_id=src.id)
            if any(c.event_type == CandidateEventType.DELETED for c in cands):
                break
            time.sleep(0.08)

        cands = runtime.candidates.list_candidates(source_id=src.id)
        assert any(c.event_type == CandidateEventType.DELETED for c in cands)
    finally:
        monitor.stop()
