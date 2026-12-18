"""项目管理、资产导入、不可变版本保护、断链检测与审计日志测试。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.container import MemoryOSRuntime
from app.core.models import (
    AssetType,
    ImportMode,
    ProjectOrigin,
    ProjectStatus,
    RelationType,
    ValidationStatus,
)


def test_project_lifecycle(runtime: MemoryOSRuntime) -> None:
    created = runtime.projects.create_project(
        name="3D Avatar Studio",
        description="End-to-end 3D character reconstruction and rendering",
        project_type="3d_pipeline",
        tech_stack=["Python", "Blender", "PyTorch"],
        origin=ProjectOrigin.LOCAL,
    )
    assert runtime.projects.get_project(created.id) == created
    assert runtime.projects.get_project_by_name("3d avatar studio") == created

    updated = runtime.projects.update_project(
        created.id,
        status=ProjectStatus.COMPLETED,
        tech_stack=["Python", "Blender", "CUDA"],
    )
    assert updated.status == ProjectStatus.COMPLETED
    assert "CUDA" in updated.tech_stack

    found = runtime.projects.search_projects("Blender")
    assert [p.id for p in found] == [created.id]


def test_reference_mode_indexes_without_copying_and_detects_broken_paths(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    src = sample_workspace["render_workflow"]
    result = runtime.assets.import_file(
        src,
        asset_type=AssetType.AGENT_WORKFLOW,
        import_mode=ImportMode.REFERENCE,
        description="Blender Cycles workflow",
    )

    assert result.stored_in_cas is False
    assert result.asset.storage_location == ""
    assert runtime.cas.count_objects() == 0

    # 路径健康且哈希匹配
    healthy = runtime.assets.check_source_paths(result.asset.id)
    assert len(healthy) == 1
    assert healthy[0].exists is True
    assert healthy[0].is_broken is False
    assert healthy[0].hash_matches_current is True

    # 外部修改原文件 -> 检测到内容漂移
    src.write_text("engine: EEVEE\nsamples: 64\n", encoding="utf-8")
    drifted = runtime.assets.check_source_paths(result.asset.id)
    assert drifted[0].exists is True
    assert drifted[0].hash_matches_current is False

    # 删除原文件 -> 检测到断链
    src.unlink()
    broken = runtime.assets.check_source_paths(result.asset.id)
    assert broken[0].exists is False
    assert broken[0].is_broken is True
    assert broken[0].managed_copy_available is False


def test_immutable_versions_recovery_and_validation_reset(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    v1_content = b"def solver(x):\n    return x * 2\n"
    v2_content = b"def solver(x):\n    return x * 3  # improved algorithm\n"

    imported = runtime.assets.import_bytes(
        v1_content,
        name="solver.py",
        asset_type=AssetType.REUSABLE_COMPONENT,
        description="Core math solver",
        validation_status=ValidationStatus.VERIFIED,
        reusability_score=90.0,
        change_description="Initial verified V1",
    )
    asset_id = imported.asset.id
    v1 = imported.version
    assert imported.asset.validation_status == ValidationStatus.VERIFIED

    # 相同内容重复提交不应产生冗余版本
    same_res = runtime.assets.add_version_from_bytes(
        asset_id,
        v1_content,
        change_description="No actual changes",
    )
    assert same_res.created_new_version is False
    assert same_res.is_duplicate_content is True
    assert same_res.version.version_number == 1

    # 提交 V2 变更：应递增版本、保留 V1、并且 V1 验证状态不能自动继承给 V2
    v2_res = runtime.assets.add_version_from_bytes(
        asset_id,
        v2_content,
        change_description="Upgrade multiplier to 3",
    )
    assert v2_res.created_new_version is True
    assert v2_res.version.version_number == 2
    assert v2_res.validation_reset is True
    assert v2_res.asset.validation_status == ValidationStatus.UNVERIFIED
    assert v2_res.asset.current_version == 2

    versions = runtime.versions.list_versions(asset_id)
    assert [v.version_number for v in versions] == [1, 2]

    # V1 与 V2 均保持完好且可字节级、文件级完整恢复
    assert runtime.versions.verify_version_integrity(v1.id) is True
    assert runtime.versions.verify_version_integrity(v2_res.version.id) is True
    assert runtime.versions.recover_version_content(v1.id) == v1_content
    assert runtime.versions.recover_version_content(v2_res.version.id) == v2_content

    restored_v1 = runtime.versions.restore_version_to_file(v1.id, tmp_path / "restore_v1.py")
    assert restored_v1.read_bytes() == v1_content

    # 数据库触发器强制拦截任何对 asset_versions 的原地篡改
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        runtime.db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE asset_versions SET change_description = 'hacked' WHERE id = ?",
                (v1.id,),
            )
        )


def test_relations_tags_and_audit_logs(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    a1 = runtime.assets.import_file(
        sample_workspace["reconstruct_script"],
        asset_type=AssetType.SCRIPT,
        import_mode=ImportMode.MANAGED_COPY,
        tags=["3d", ("python", "language")],
    ).asset
    a2 = runtime.assets.import_file(
        sample_workspace["render_workflow"],
        asset_type=AssetType.AGENT_WORKFLOW,
        import_mode=ImportMode.MANAGED_COPY,
        tags=["blender", "rendering"],
    ).asset

    runtime.assets.add_tags(a1.id, ["reconstruction", ("verified_pipeline", "domain")])
    relation = runtime.assets.add_relation(a1.id, a2.id, RelationType.DEPENDS_ON)
    assert relation.source_asset_id == a1.id

    a1_related = runtime.assets.get_related_assets(a1.id)
    a2_related = runtime.assets.get_related_assets(a2.id)
    assert len(a1_related) == 1 and a1_related[0].direction == "outgoing"
    assert len(a2_related) == 1 and a2_related[0].direction == "incoming"

    logs = runtime.audit.list_logs(target_type="asset", target_id=a1.id)
    actions = {entry.action for entry in logs}
    assert {"asset.import", "asset.tags_add", "asset.relation_add"}.issubset(actions)
