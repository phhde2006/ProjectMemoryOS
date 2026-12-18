"""Milestone 1 测试公共夹具（全部运行在隔离临时目录，严禁接触用户真实项目）。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def isolated_env(tmp_path: Path) -> dict[str, str]:
    """为单次测试构造独立隔离的运行时目录环境变量。"""
    return {
        "PMOS_DATA_DIR": str(tmp_path / "runtime_data"),
        "PMOS_LOGS_DIR": str(tmp_path / "runtime_logs"),
        "PMOS_BACKUPS_DIR": str(tmp_path / "runtime_backups"),
        "PMOS_CONFIG_DIR": str(PROJECT_ROOT / "config"),
        "PMOS_MIGRATIONS_DIR": str(PROJECT_ROOT / "migrations"),
    }


@pytest.fixture()
def runtime(isolated_env: dict[str, str]) -> Iterator[MemoryOSRuntime]:
    """提供完整初始化并自动关闭的隔离 MemoryOSRuntime 实例。"""
    config = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    rt = MemoryOSRuntime(config, logger_name=f"pmos.test.{uuid.uuid4().hex[:8]}")
    try:
        yield rt
    finally:
        rt.close()


@pytest.fixture()
def sample_workspace(tmp_path: Path) -> dict[str, Path]:
    """构造合成示例项目文件夹具。"""
    ws = tmp_path / "sample_workspace"
    ws.mkdir(parents=True, exist_ok=True)

    reconstruct_script = ws / "reconstruct_3d_character.py"
    reconstruct_script.write_text(
        '"""3D character reconstruction pipeline script."""\n'
        "def run_pipeline(mesh_path: str) -> str:\n"
        "    return f'reconstructed:{mesh_path}'\n",
        encoding="utf-8",
    )

    duplicate_script = ws / "reconstruct_3d_character_copy.py"
    duplicate_script.write_bytes(reconstruct_script.read_bytes())

    render_workflow = ws / "blender_render_workflow.yaml"
    render_workflow.write_text(
        "engine: CYCLES\n"
        "samples: 128\n"
        "description: Reliable rendering workflow for 3D character turnaround\n",
        encoding="utf-8",
    )

    cn_note = ws / "三维角色重建说明.md"
    cn_note.write_text(
        "# 三维角色重建脚本使用指南\n\n支持批量网格清理与 Cycles 渲染输出。\n",
        encoding="utf-8",
    )

    return {
        "root": ws,
        "reconstruct_script": reconstruct_script,
        "duplicate_script": duplicate_script,
        "render_workflow": render_workflow,
        "cn_note": cn_note,
    }
