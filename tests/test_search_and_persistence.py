"""Phase 1 多维/FTS5 检索引擎与完整重启持久化验收测试。"""

from __future__ import annotations

import uuid
from pathlib import Path

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.models import (
    AssetType,
    ImportMode,
    RelationType,
    SearchQuery,
    ValidationStatus,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_phase1_search_all_modes_and_structured_fields(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    project = runtime.projects.create_project(
        name="Character3D-Reconstruction",
        description="3D character reconstruction pipeline with Blender rendering",
        project_type="3d",
        tech_stack=["Python", "Blender"],
    )
    script_res = runtime.assets.import_file(
        sample_workspace["reconstruct_script"],
        project_id=project.id,
        asset_type=AssetType.SCRIPT,
        description="Reliable 3D character reconstruction pipeline script",
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.VERIFIED,
        reusability_score=92.5,
        usage_instructions="python reconstruct_3d_character.py --input mesh.obj",
        tags=["3d", "character", "reconstruction", "pipeline"],
    )
    workflow_res = runtime.assets.import_file(
        sample_workspace["render_workflow"],
        project_id=project.id,
        asset_type=AssetType.AGENT_WORKFLOW,
        description="Cycles rendering workflow for 3D character turnaround",
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.VERIFIED,
        reusability_score=85.0,
        usage_instructions="blender -b scene.blend --python run_render.py",
        tags=["3d", "rendering", "workflow", "blender"],
    )
    cn_res = runtime.assets.import_file(
        sample_workspace["cn_note"],
        project_id=project.id,
        asset_type=AssetType.DOCUMENT,
        description="三维角色重建脚本中文操作手册与避坑指南",
        import_mode=ImportMode.MANAGED_COPY,
        validation_status=ValidationStatus.PARTIALLY_VERIFIED,
        reusability_score=75.0,
        usage_instructions="查阅文档第三节配置渲染采样参数",
        tags=["中文文档", "三维重建"],
    )
    runtime.assets.add_relation(script_res.asset.id, workflow_res.asset.id, RelationType.DEPENDS_ON)

    # 1. 精确 ID 检索 + 校验全部 10 项必需结构字段
    by_id = runtime.search.search(SearchQuery(exact_id=script_res.asset.id))
    assert by_id.total_count == 1
    item = by_id.items[0]
    assert item.asset_id == script_res.asset.id
    assert item.asset_name == "reconstruct_3d_character.py"
    assert item.project is not None and item.project.name == "Character3D-Reconstruction"
    assert item.asset_type == AssetType.SCRIPT
    assert item.validation_status == ValidationStatus.VERIFIED
    assert item.reusability_info.score == 92.5
    assert item.reusability_info.tier == "high"
    assert item.source_location == str(sample_workspace["reconstruct_script"].resolve())
    assert item.version.version_number == 1
    assert len(item.related_assets) == 1
    assert item.related_assets[0].asset_id == workflow_res.asset.id
    assert "reconstruct_3d_character.py" in item.usage_instructions

    # 2. 精确哈希检索 & 精确名称检索
    by_hash = runtime.search.search(SearchQuery(content_hash=script_res.asset.content_hash))
    assert [r.asset_id for r in by_hash.items] == [script_res.asset.id]

    by_name = runtime.search.search(SearchQuery(exact_name="blender_render_workflow.yaml"))
    assert [r.asset_id for r in by_name.items] == [workflow_res.asset.id]

    # 3. 文件名检索
    by_filename = runtime.search.search(SearchQuery(filename="blender_render"))
    assert [r.asset_id for r in by_filename.items] == [workflow_res.asset.id]

    # 4. 项目检索 & 标签检索
    by_proj = runtime.search.search(SearchQuery(project_name="Character3D"))
    assert by_proj.total_count == 3

    by_tags = runtime.search.search(SearchQuery(tags=["3d", "rendering"], match_all_tags=True))
    assert [r.asset_id for r in by_tags.items] == [workflow_res.asset.id]

    # 5. 规范第 10 节自然语言示例检索（SQLite FTS5）
    nl_query = (
        "I previously built a 3D character reconstruction pipeline. "
        "Find the most reliable scripts and rendering workflow I can reuse."
    )
    nl_res = runtime.search.search(SearchQuery(text=nl_query))
    returned_ids = {r.asset_id for r in nl_res.items}
    assert script_res.asset.id in returned_ids
    assert workflow_res.asset.id in returned_ids

    # 6. 中文检索
    cn_search = runtime.search.search(SearchQuery(text="三维角色重建"))
    assert cn_res.asset.id in {r.asset_id for r in cn_search.items}

    # 7. 关系检索
    rel_search = runtime.search.search(SearchQuery(related_to_asset_id=script_res.asset.id))
    assert [r.asset_id for r in rel_search.items] == [workflow_res.asset.id]


def test_full_restart_persistence_without_data_loss(
    isolated_env: dict[str, str], sample_workspace: dict[str, Path]
) -> None:
    """核心验收测试：彻底关闭运行时并重新启动后，所有数据、版本、CAS 与检索索引完好无损。"""
    v1_bytes = sample_workspace["reconstruct_script"].read_bytes()
    v2_bytes = v1_bytes + b"\n# V2 optimization\n"

    # --- 第一次生命周期：写入全部核心实体 ---
    config1 = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    with MemoryOSRuntime(config1, logger_name=f"pmos.restart1.{uuid.uuid4().hex[:6]}") as rt1:
        project = rt1.projects.create_project(
            name="PersistentLab",
            description="Restart persistence verification project",
            tech_stack=["Python", "SQLite"],
        )
        imp = rt1.assets.import_file(
            sample_workspace["reconstruct_script"],
            project_id=project.id,
            asset_type=AssetType.SCRIPT,
            description="Persistent 3D script",
            import_mode=ImportMode.MANAGED_COPY,
            usage_instructions="python reconstruct_3d_character.py",
            tags=["persistent", "3d"],
        )
        v2 = rt1.assets.add_version_from_bytes(
            imp.asset.id,
            v2_bytes,
            change_description="Second persistent version",
        )
        workflow = rt1.assets.import_file(
            sample_workspace["render_workflow"],
            project_id=project.id,
            asset_type=AssetType.AGENT_WORKFLOW,
            import_mode=ImportMode.MANAGED_COPY,
        )
        rt1.assets.add_relation(imp.asset.id, workflow.asset.id, RelationType.DEPENDS_ON)

        project_id = project.id
        asset_id = imp.asset.id
        v1_id = imp.version.id
        v2_id = v2.version.id
        workflow_id = workflow.asset.id

    # --- 第二次生命周期：全新进程级对象重启，验证零数据丢失 ---
    config2 = ConfigManager.load(project_root=PROJECT_ROOT, env=isolated_env)
    with MemoryOSRuntime(config2, logger_name=f"pmos.restart2.{uuid.uuid4().hex[:6]}") as rt2:
        # 迁移幂等，不重复应用
        assert rt2.applied_migrations == []

        restored_project = rt2.projects.get_project(project_id)
        assert restored_project is not None
        assert restored_project.name == "PersistentLab"

        restored_asset = rt2.assets.get_asset(asset_id)
        assert restored_asset is not None
        assert restored_asset.current_version == 2
        assert {t.tag for t in restored_asset.tags} == {"persistent", "3d"}

        versions = rt2.versions.list_versions(asset_id)
        assert [v.version_number for v in versions] == [1, 2]
        assert rt2.versions.recover_version_content(v1_id) == v1_bytes
        assert rt2.versions.recover_version_content(v2_id) == v2_bytes

        related = rt2.assets.get_related_assets(asset_id)
        assert [r.asset_id for r in related] == [workflow_id]

        search_res = rt2.search.search(SearchQuery(text="Persistent 3D script", tags=["persistent"]))
        assert search_res.total_count == 1
        assert search_res.items[0].asset_id == asset_id
        assert search_res.items[0].version.version_number == 2

        audit_logs = rt2.audit.list_logs(target_type="asset", target_id=asset_id)
        assert len(audit_logs) >= 3


def test_chinese_unspaced_compound_search(runtime: MemoryOSRuntime) -> None:
    """验证无空格 4+ 字中文组合词（如 '古建海报' / '星辰三视图'）的双字词元联合检索召回。"""
    p = runtime.projects.create_project(name="非遗视觉专题", description="古建剪纸与海报")
    a1 = runtime.assets.import_bytes(
        b"fake-png-bytes-1",
        name="古建风物剪纸_非遗主视觉海报.png",
        project_id=p.id,
        asset_type=AssetType.IMAGE,
        description="传统古建木版剪纸艺术展板",
        tags=["古建", "海报"],
    )
    a2 = runtime.assets.import_bytes(
        b"fake-png-bytes-2",
        name="星辰使者_角色正侧背三视图设定稿.png",
        project_id=p.id,
        asset_type=AssetType.IMAGE,
        description="二次元星辰使者角色三视图原画",
        tags=["立绘", "三视图"],
    )

    res1 = runtime.search.search(SearchQuery(text="古建海报"))
    assert res1.total_count >= 1
    assert res1.items[0].asset_id == a1.asset.id

    res2 = runtime.search.search(SearchQuery(text="星辰三视图"))
    assert res2.total_count >= 1
    assert res2.items[0].asset_id == a2.asset.id
