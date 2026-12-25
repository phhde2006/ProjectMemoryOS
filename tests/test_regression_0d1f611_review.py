"""针对 PMOS 016 更新复审（0d1f611）全部 22 条定向边界（N1-N3 / V1-V6 / X1-X5 / D1-D2 / C1-C6）的专项验收测试。"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai_gateway.base import BudgetExceededError, ProviderResponse
from app.ai_gateway.cost_control import estimate_tokens_from_text
from app.ai_gateway.gateway import AIGateway, AITaskType
from app.api.server import create_app
from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.core.job_manager import JobStatus, JobType
from app.core.models import AssetType, SearchQuery, SecurityClassification, SourceType, ValidationStatus
from app.mcp.tools import PMOSMCPTools
from app.memory.models import MemoryCategory, MemoryVerificationStatus
from app.notion.schemas import NotionEntityType, serialize_validation_properties
from app.notion.sync_engine import NotionSyncEngine
from app.storage.database import DatabaseManager
from app.storage.migrations import MigrationRunner

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _make_runtime(
    tmp_path: Path,
    *,
    auto_sync_vault: bool = False,
    migrations_dir: Path | None = None,
) -> MemoryOSRuntime:
    env = {
        "PMOS_DATA_DIR": str(tmp_path / "data"),
        "PMOS_LOGS_DIR": str(tmp_path / "logs"),
        "PMOS_BACKUPS_DIR": str(tmp_path / "backups"),
        "PMOS_CONFIG_DIR": str(PROJECT_ROOT / "config"),
        "PMOS_MIGRATIONS_DIR": str(migrations_dir or (PROJECT_ROOT / "migrations")),
    }
    cfg = ConfigManager.load(project_root=PROJECT_ROOT, env=env)
    cfg.settings.obsidian.auto_sync_on_write = auto_sync_vault
    return MemoryOSRuntime(
        cfg,
        auto_migrate=True,
        start_jobs=False,
        logger_name=f"pmos.r017.{uuid.uuid4().hex[:6]}",
    )


class _MutableNotionMock:
    """支持模拟同时间戳改写与远端内容断言的 Notion 客户端模拟器。"""

    def __init__(self) -> None:
        self._dbs: dict[str, dict[str, Any]] = {}
        self._pages: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def has_token(self) -> bool:
        return True

    def create_database(self, parent_page_id: str, title: str, properties: dict[str, Any]) -> dict[str, Any]:
        self._seq += 1
        did = f"db-{self._seq}"
        self._dbs[did] = {"id": did, "title": title}
        return self._dbs[did]

    def create_page(self, database_id: str, properties: dict[str, Any]) -> dict[str, Any]:
        self._seq += 1
        pid = f"page-{self._seq}"
        page = {
            "id": pid,
            "parent": {"database_id": database_id},
            "last_edited_time": "2026-12-25T10:00:00.000Z",
            "properties": json.loads(json.dumps(properties)),
        }
        self._pages[pid] = page
        return json.loads(json.dumps(page))

    def retrieve_page(self, page_id: str) -> dict[str, Any]:
        return json.loads(json.dumps(self._pages[page_id]))

    def update_page(self, page_id: str, properties: dict[str, Any]) -> dict[str, Any]:
        page = self._pages[page_id]
        page["properties"] = json.loads(json.dumps(properties))
        page["last_edited_time"] = "2026-12-25T10:05:00.000Z"
        return json.loads(json.dumps(page))

    def query_database(
        self,
        database_id: str,
        *,
        start_cursor: str | None = None,
        page_size: int = 100,
    ) -> dict[str, Any]:
        matched = [p for p in self._pages.values() if p["parent"]["database_id"] == database_id]
        return {"results": [json.loads(json.dumps(p)) for p in matched], "has_more": False, "next_cursor": None}

    def set_remote_prop_same_timestamp(self, page_id: str, prop_name: str, text: str) -> None:
        self._pages[page_id]["properties"][prop_name] = {
            "rich_text": [{"type": "text", "text": {"content": text}}]
        }

    def get_remote_prop(self, page_id: str, prop_name: str) -> str:
        items = self._pages[page_id]["properties"].get(prop_name, {}).get("rich_text", [])
        return "".join(x.get("text", {}).get("content", "") for x in items)


def test_p0_01_upgrade_blank_baseline_retry_and_stale_resolution(tmp_path: Path) -> None:
    """覆盖 N1（旧库空基线直推防覆盖）、N2（中断同步任务恢复防覆盖）、N3（同戳改写后两种裁决均作废）。"""
    # 构造仅 001-015 的旧迁移目录模拟旧库，再升级到 016+017
    mig15 = tmp_path / "migs_15"
    mig15.mkdir()
    for sql in sorted((PROJECT_ROOT / "migrations").glob("*.sql"))[:15]:
        shutil.copy2(sql, mig15 / sql.name)

    notion = _MutableNotionMock()
    with _make_runtime(tmp_path, migrations_dir=mig15) as rt_old:
        proj = rt_old.projects.create_project(name="旧库升级项目", description="初始项目描述", actor="user")
        know = rt_old.knowledge.create_knowledge(
            title="旧库升级知识",
            content="初始知识正文",
            source_project_id=proj.id,
            actor="user",
        )
        # 在 015 库直接写入既有同步映射（无 synced_projection_json 列）
        eng_old = NotionSyncEngine(rt_old.db, notion, rt_old.screener, rt_old.audit)
        dbs = eng_old.setup_databases(parent_page_id="root")
        p_page = notion.create_page(dbs[NotionEntityType.PROJECTS], {
            "Name": {"title": [{"type": "text", "text": {"content": proj.name}}]},
            "InternalUUID": {"rich_text": [{"type": "text", "text": {"content": proj.id}}]},
            "Description": {"rich_text": [{"type": "text", "text": {"content": "初始项目描述"}}]},
            "Status": {"select": {"name": "active"}},
        })
        k_page = notion.create_page(dbs[NotionEntityType.KNOWLEDGE], {
            "Title": {"title": [{"type": "text", "text": {"content": know.title}}]},
            "InternalUUID": {"rich_text": [{"type": "text", "text": {"content": know.id}}]},
            "Content": {"rich_text": [{"type": "text", "text": {"content": "初始知识正文"}}]},
            "ApplicableConditions": {"rich_text": [{"type": "text", "text": {"content": ""}}]},
            "Limitations": {"rich_text": [{"type": "text", "text": {"content": ""}}]},
        })
        now = datetime.now(timezone.utc).isoformat()
        rt_old.db.write_transaction(
            lambda c: (
                c.execute(
                    """
                    INSERT INTO notion_sync_mappings (
                        id, entity_type, entity_id, database_id, remote_page_id,
                        local_fingerprint, local_updated_at, remote_last_edited_time,
                        sync_status, retry_count, last_error, last_synced_at, created_at, updated_at
                    ) VALUES (?, 'projects', ?, ?, ?, 'old-fp-p', ?, ?, 'synced', 0, '', ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), proj.id, dbs[NotionEntityType.PROJECTS], p_page["id"], proj.updated_at, p_page["last_edited_time"], now, now, now),
                ),
                c.execute(
                    """
                    INSERT INTO notion_sync_mappings (
                        id, entity_type, entity_id, database_id, remote_page_id,
                        local_fingerprint, local_updated_at, remote_last_edited_time,
                        sync_status, retry_count, last_error, last_synced_at, created_at, updated_at
                    ) VALUES (?, 'knowledge', ?, ?, ?, 'old-fp-k', ?, ?, 'synced', 0, '', ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), know.id, dbs[NotionEntityType.KNOWLEDGE], k_page["id"], know.updated_at, k_page["last_edited_time"], now, now, now),
                ),
            )
        )

    # 升级至完整 001-017
    with _make_runtime(tmp_path) as rt:
        eng = NotionSyncEngine(rt.db, notion, rt.screener, rt.audit)
        # N1：同时间戳下本机和远端同时修改，旧映射基线为空，直推必须保留远端并入冲突
        rt.projects.update_project(proj.id, description="本机项目修改", actor="user")
        rt.knowledge.update_knowledge(know.id, content="本机知识修改", actor="user")
        notion.set_remote_prop_same_timestamp(p_page["id"], "Description", "远端项目修改")
        notion.set_remote_prop_same_timestamp(k_page["id"], "Content", "远端知识修改")

        rep = eng.sync_all(full_sync=False, actor="user")
        assert rep.conflict_count >= 2
        assert notion.get_remote_prop(p_page["id"], "Description") == "远端项目修改"
        assert notion.get_remote_prop(k_page["id"], "Content") == "远端知识修改"

        # N2：模拟中断的 running Notion 同步任务恢复后重跑，仍不得覆盖未审远端改动
        proj2 = rt.projects.create_project(name="中断恢复项目", description="初始2", actor="user")
        p2_page = notion.create_page(dbs[NotionEntityType.PROJECTS], {
            "Name": {"title": [{"type": "text", "text": {"content": proj2.name}}]},
            "InternalUUID": {"rich_text": [{"type": "text", "text": {"content": proj2.id}}]},
            "Description": {"rich_text": [{"type": "text", "text": {"content": "初始2"}}]},
            "Status": {"select": {"name": "active"}},
        })
        rt.db.write_transaction(
            lambda c: c.execute(
                """
                INSERT INTO notion_sync_mappings (
                    id, entity_type, entity_id, database_id, remote_page_id,
                    local_fingerprint, local_updated_at, remote_last_edited_time,
                    synced_projection_json, sync_status, retry_count, last_error, last_synced_at, created_at, updated_at
                ) VALUES (?, 'projects', ?, ?, ?, 'old-fp-p2', ?, ?, '', 'synced', 0, '', ?, ?, ?)
                """,
                (str(uuid.uuid4()), proj2.id, dbs[NotionEntityType.PROJECTS], p2_page["id"], proj2.updated_at, p2_page["last_edited_time"], now, now, now),
            )
        )
        rt.projects.update_project(proj2.id, description="重试本机", actor="user")
        notion.set_remote_prop_same_timestamp(p2_page["id"], "Description", "重试远端")
        job_rec = rt.jobs.submit_job(
            JobType.NOTION_SYNC,
            payload={"full_sync": False},
            actor="test",
        )
        rt.db.write_transaction(
            lambda c: c.execute(
                "UPDATE jobs SET status = ?, retry_count = 1 WHERE id = ?",
                (JobStatus.RUNNING.value, job_rec.id),
            )
        )
        recovered = rt.jobs.recover_interrupted_jobs(actor="test")
        assert len(recovered) == 1 and recovered[0].status == JobStatus.RETRY_SCHEDULED
        # 按同样同步引擎执行恢复后的任务逻辑，确认远端受保护
        eng.sync_all(full_sync=False, actor="job_recovery")
        assert notion.get_remote_prop(p2_page["id"], "Description") == "重试远端"

        # N3：新基线产生冲突快照（远端甲），裁决前远端在同时间戳下变为「远端乙」，两种裁决均作废
        proj3 = rt.projects.create_project(name="裁决防陈旧项目", description="基线文本", actor="user")
        eng.sync_all(full_sync=True, actor="user")
        m3 = eng._get_mapping(NotionEntityType.PROJECTS, proj3.id)
        assert m3 is not None and m3.synced_projection_json
        rt.projects.update_project(proj3.id, description="本机甲", actor="user")
        notion.set_remote_prop_same_timestamp(m3.remote_page_id, "Description", "远端甲")
        eng.pull_remote_changes(entity_types=(NotionEntityType.PROJECTS,), actor="user")
        rev_row = rt.db.query_one("SELECT rev FROM entity_versions WHERE kind='notion' AND id=?", (m3.id,))
        expected_rev = int(rev_row["rev"]) if rev_row else None

        # 裁决前同时间戳偷换成远端乙
        notion.set_remote_prop_same_timestamp(m3.remote_page_id, "Description", "远端乙")
        with pytest.raises(ValidationError):
            eng.resolve_conflict(
                entity_type=NotionEntityType.PROJECTS,
                entity_id=proj3.id,
                resolution="keep_local",
                expected_rev=expected_rev,
            )
        assert notion.get_remote_prop(m3.remote_page_id, "Description") == "远端乙"

        with pytest.raises(ValidationError):
            eng.resolve_conflict(
                entity_type=NotionEntityType.PROJECTS,
                entity_id=proj3.id,
                resolution="accept_remote",
                expected_rev=expected_rev,
            )
        assert rt.projects.get_project(proj3.id).description == "本机甲"


def test_p0_02_validation_truth_rest_actor_curation_and_memory_boundaries(tmp_path: Path) -> None:
    """覆盖 V1~V6 与 C4（51 版直读第 1 版）。"""
    # V1：在 015 库构造提交者自评（result='passed', assets.validation_status='partially_verified'）再升级至 017
    mig15 = tmp_path / "migs_15"
    mig15.mkdir()
    for sql in sorted((PROJECT_ROOT / "migrations").glob("*.sql"))[:15]:
        shutil.copy2(sql, mig15 / sql.name)

    with _make_runtime(tmp_path, migrations_dir=mig15) as rt_old:
        imp_old = rt_old.assets.import_bytes(
            b"v1-self-attest-code",
            name="旧库自评脚本.py",
            asset_type=AssetType.SCRIPT,
            source_type=SourceType.AGENT_SUBMISSION,
            validation_status=ValidationStatus.PARTIALLY_VERIFIED,
            change_description="MCP Agent (agent_alpha) 提交内联资产",
            actor="mcp:agent_alpha",
        )
        aid_v1 = imp_old.asset.id
        vid_v1 = imp_old.version.id
        now = datetime.now(timezone.utc).isoformat()
        rt_old.db.write_transaction(
            lambda c: c.execute(
                """
                INSERT INTO validation_records (
                    id, asset_version_id, validation_type, result, evidence_uri, environment, details, created_at
                ) VALUES (?, ?, 'python_test_result', 'passed', 'evidence://self', 'win11', 'self check', ?)
                """,
                (str(uuid.uuid4()), vid_v1, now),
            )
        )

    with _make_runtime(tmp_path) as rt:
        tools_core = PMOSMCPTools(rt, permission_level="candidate_submission", client_name="reviewer_b", profile="core")
        tools_full = PMOSMCPTools(rt, permission_level="admin", client_name="reviewer_b", profile="full")

        # V1 验证：升级 017 后旧自评不会自动变成 verified，追加独立 partial 后仍不升格
        r_v1 = tools_core.pmos_read(ref=f"pmos:asset/{aid_v1}/version/{vid_v1}", part="summary")
        assert r_v1["trust"] != "verified"
        assert r_v1["version_verified"] is False
        _, after_partial = rt.validations.record_validation(
            asset_version_id=vid_v1,
            validation_type=ValidationEvidenceType.RUNTIME_LOG,
            result=ValidationOutcome.PARTIAL,
            details="独立部分核对",
            actor="reviewer_b",
        )
        assert after_partial != ValidationStatus.VERIFIED

        # V2：新库同版先独立 passed 再 failed，read / search / brief 三端均不再宣称 verified
        imp_mix = rt.assets.import_bytes(
            b"mixed-evidence-code",
            name="反证冲突工具函数.py",
            description="用于验证先通过后失败的反证一致性",
            asset_type=AssetType.SCRIPT,
            source_type=SourceType.AGENT_SUBMISSION,
            reusability_score=85.0,
            actor="mcp:author_a",
        )
        rt.validations.submit_client_validation(
            asset_id=imp_mix.asset.id,
            asset_version_id=imp_mix.version.id,
            validation_type=ValidationEvidenceType.PYTHON_TEST_RESULT,
            result=ValidationOutcome.PASSED,
            details="初次测试通过",
            submitter_identity="verifier_one",
            actor="mcp:verifier_one",
        )
        rt.validations.submit_client_validation(
            asset_id=imp_mix.asset.id,
            asset_version_id=imp_mix.version.id,
            validation_type=ValidationEvidenceType.RUNTIME_LOG,
            result=ValidationOutcome.FAILED,
            details="生产边界回归失败",
            submitter_identity="verifier_two",
            actor="mcp:verifier_two",
        )
        m_read = tools_core.pmos_read(ref=f"pmos:asset/{imp_mix.asset.id}/version/{imp_mix.version.id}")
        m_search = tools_core.pmos_search(kind="asset", q="反证冲突工具函数")["hits"]
        m_brief = [h for h in tools_core.pmos_brief(goal="反证冲突工具函数")["hits"] if h.get("kind") == "asset"]
        for entry in [m_read, *m_search, *m_brief]:
            assert entry["trust"] != "verified"
            assert entry["version_verified"] is False

        # V3：REST 默认 actor='api_client' 无法将 agent_submission 升格为 verified
        imp_api = rt.assets.import_bytes(
            b"agent-sub-for-rest",
            name="REST无独立身份测试.py",
            asset_type=AssetType.SCRIPT,
            source_type=SourceType.AGENT_SUBMISSION,
            actor="mcp:agent_x",
        )
        app = create_app(rt, require_auth=False)
        client = TestClient(app)
        resp_api = client.post(
            f"/api/v1/assets/{imp_api.asset.id}/validate",
            json={
                "asset_version_id": imp_api.version.id,
                "validation_type": "python_test_result",
                "result": "passed",
                "details": "默认 api_client 提交证据",
            },
        )
        assert resp_api.status_code == 201
        assert resp_api.json()["computed_status"] != "verified"

        # V4：full 入口 find_reusable_components(verified_only=True) 排除 curated_untested
        imp_curated = rt.assets.import_bytes(
            b"curated-no-test-asset",
            name="精选未测图表模板.svg",
            asset_type=AssetType.SVG,
            source_type=SourceType.LOCAL_DIRECTORY,
            validation_status=ValidationStatus.VERIFIED,
            reusability_score=95.0,
            actor="user",
        )
        reusable = tools_full.find_reusable_components(query="精选未测图表模板", verified_only=True)
        assert all(it["asset_id"] != imp_curated.asset.id for it in reusable["items"])

        # V5：真实知识 ID + 不存在的 rev/999 不可成为 B 级，也不进底色和简报
        know = rt.knowledge.create_knowledge(title="唯一基线知识", content="知识正文", actor="user")
        bad_ref = f"pmos:knowledge/{know.id}/rev/999"
        assert tools_core.pmos_read(ref=bad_ref)["state"] == "revision_unavailable"
        assert rt.memories.is_source_resolvable(bad_ref) is False
        mem_bad = rt.memories.create_memory(
            title="假修订来源偏好",
            content="依赖不存在修订 999 的偏好",
            category=MemoryCategory.PREFERENCES,
            source_id=bad_ref,
            verification_status=MemoryVerificationStatus.SOURCE_BACKED,
            is_ai_inferred=False,
            explicit_user_confirmation=False,
            actor="mcp:agent",
        )
        assert mem_bad.verification_grade not in ("A", "B")
        brief_profile = tools_core.get_profile_brief_resource()
        all_prof_ids = [item["memory_id"] for vals in brief_profile["categories"].values() for item in vals]
        assert mem_bad.memory_id not in all_prof_ids
        assert all(h["ref"] != f"pmos:memory/{mem_bad.memory_id}/rev/{mem_bad.current_revision}" for h in tools_core.pmos_brief(goal="假修订来源偏好")["hits"])

        # V6：已过期 A 级记忆在关键词检索与简报中均被排除
        stale_mem = rt.memories.create_memory(
            title="历史求职旧目标关键词XYZ",
            content="已于 2000 年过期的旧目标历史求职旧目标关键词XYZ",
            category=MemoryCategory.GOALS,
            verification_status=MemoryVerificationStatus.USER_STATED,
            is_ai_inferred=False,
            explicit_user_confirmation=True,
            expires_at="2000-01-01T00:00:00+00:00",
            actor="user",
        )
        assert all(m.memory_id != stale_mem.memory_id for m in rt.memories.search_memories(query="历史求职旧目标关键词XYZ"))
        assert all(
            stale_mem.memory_id not in h.get("ref", "")
            for h in tools_core.pmos_brief(goal="历史求职旧目标关键词XYZ")["hits"]
        )

        # C4：知识与记忆连续更新至第 51 版，pmos_read 仍可精确读回 rev/1 与 rev/2
        k51 = rt.knowledge.create_knowledge(title="长修订知识", content="知识第1版内容", actor="user")
        for idx in range(2, 52):
            rt.knowledge.update_knowledge(k51.id, content=f"知识第{idx}版内容", actor="user")
        assert tools_core.pmos_read(ref=f"pmos:knowledge/{k51.id}/rev/1")["state"] == "ok"
        assert "第1版" in tools_core.pmos_read(ref=f"pmos:knowledge/{k51.id}/rev/1")["content"]
        assert tools_core.pmos_read(ref=f"pmos:knowledge/{k51.id}/rev/2")["state"] == "ok"

        m51 = rt.memories.create_memory(
            title="长修订记忆",
            content="记忆第1版内容",
            category=MemoryCategory.EXPERIENCES,
            verification_status=MemoryVerificationStatus.AI_INFERRED,
            actor="user",
        )
        for idx in range(2, 52):
            rt.memories.update_memory(
                m51.memory_id,
                content=f"记忆第{idx}版内容",
                explicit_user_confirmation=True,
                actor="user",
            )
        assert tools_core.pmos_read(ref=f"pmos:memory/{m51.memory_id}/rev/1")["state"] == "ok"
        assert "第1版" in tools_core.pmos_read(ref=f"pmos:memory/{m51.memory_id}/rev/1")["content"]
        assert tools_core.pmos_read(ref=f"pmos:memory/{m51.memory_id}/rev/2")["state"] == "ok"


def test_p0_03_full_egress_paths_and_byte_budget_bounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """覆盖 X1~X5：list_recent_assets、受限版本说明、关联受限记忆、全路径脱敏及混合表格预算拦截。"""
    with _make_runtime(tmp_path) as rt:
        tools_full = PMOSMCPTools(rt, permission_level="read", client_name="reader", profile="full")
        tools_core = PMOSMCPTools(rt, permission_level="read", client_name="reader", profile="core")

        # X1：受限资产在 get_asset 和 list_recent_assets 中均不可读
        imp_res = rt.assets.import_bytes(
            b"restricted-payload",
            name="受限合同资产",
            security_classification=SecurityClassification.RESTRICTED,
            actor="user",
        )
        with pytest.raises(EntityNotFoundError):
            tools_full.get_asset(asset_id=imp_res.asset.id)
        recent = tools_full.list_recent_assets(limit=50)
        assert all(it["id"] != imp_res.asset.id for it in recent["items"])

        # X2：受限版本说明不从 selected_version 与 pmos_read(part="evidence") 回流
        imp_ver = rt.assets.import_bytes(
            b"public-v1",
            name="公开资产带受限版说明.py",
            security_classification=SecurityClassification.INTERNAL,
            change_description="正常第一版",
            actor="user",
        )
        v2 = rt.assets.add_version_from_bytes(
            imp_ver.asset.id,
            b"public-v2",
            change_description="STRICTLY CONFIDENTIAL internal only 禁止外发说明",
            actor="user",
        )
        got = tools_full.get_asset(asset_id=imp_ver.asset.id)
        assert got["selected_version"] is None
        assert "STRICTLY CONFIDENTIAL" not in json.dumps(got, ensure_ascii=False)
        with pytest.raises(EntityNotFoundError):
            tools_core.pmos_read(ref=f"pmos:asset/{imp_ver.asset.id}/version/{v2.version.id}", part="evidence")

        # X3：关联记忆不回带受限正文
        m_secret = rt.memories.create_memory(
            title="受限关联项",
            content="internal only 机密正文绝不可借关联记忆泄露",
            category=MemoryCategory.EXPERIENCES,
            actor="user",
        )
        m_public = rt.memories.create_memory(
            title="公开记忆",
            content="普通公开工程记录",
            category=MemoryCategory.EXPERIENCES,
            related_memory_ids=[m_secret.memory_id],
            actor="user",
        )
        m_read = tools_full.memory_read(memory_id=m_public.memory_id)
        assert "机密正文绝不可借关联记忆泄露" not in json.dumps(m_read, ensure_ascii=False)
        assert m_read["related_memories"] == []

        # X4：独立路径、行内引文、修订快照与 Notion 验证备注 Details 均不回带本机父目录
        parent_marker = "secret_parent_dir_x4"
        k_path = rt.knowledge.create_knowledge(
            title="路径脱敏验证知识",
            content=f"第一版参考 C:\\{parent_marker}\\sub\\old.md",
            source_citations=[
                f"C:\\{parent_marker}\\sub\\cite1.pdf",
                f"详见 ../{parent_marker}/sub/inline.md 第3页",
            ],
            actor="user",
        )
        rt.knowledge.update_knowledge(
            k_path.id,
            content="第二版已移除路径",
            source_citations=[f"file:///C:/{parent_marker}/sub/cite2.pdf"],
            actor="user",
        )
        k_full = tools_full.knowledge_read(knowledge_id=k_path.id, include_revisions=True)
        assert parent_marker not in json.dumps(k_full, ensure_ascii=False)
        k_r1 = tools_core.pmos_read(ref=f"pmos:knowledge/{k_path.id}/rev/1")
        assert parent_marker not in json.dumps(k_r1, ensure_ascii=False)

        notion_val = serialize_validation_properties(
            {
                "id": "v1",
                "asset_version_id": "av1",
                "validation_type": "python_test_result",
                "result": "passed",
                "environment": f"dir=C:\\{parent_marker}\\env",
                "evidence_uri": f"file:///C:/{parent_marker}/sub/proof.log",
                "details": f"复现日志见 C:\\{parent_marker}\\logs\\run.txt 与 ../{parent_marker}/a.txt",
                "created_at": "2026-12-25T10:00:00Z",
            }
        )
        assert parent_marker not in json.dumps(notion_val, ensure_ascii=False)

        # X5：中文财务段落、中文金额表格、纯 ASCII 数字矩阵在无 tiktoken 回退分支全部发前拦截不越 $2.00
        import builtins

        real_import = builtins.__import__

        def _block_tiktoken(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "tiktoken":
                raise ImportError("simulated missing tiktoken")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _block_tiktoken)

        samples = [
            "财务核对样本" * 3000,  # 18,000 中文
            ("项目A金额:123456.78,税率:0.13,小计:98765.43\n" * 600),  # 中文+数字表格
            ("1234567890,9876543210,4567890123,7890123456\n" * 480),  # ASCII 数字矩阵
        ]
        for idx, sample in enumerate(samples):
            rt.cost_controller.update_limits(daily_limit_usd=2.0, explicit_user_change=True)
            # 模拟今日已消费 $1.9925
            rt.db.write_transaction(lambda c: c.execute("DELETE FROM ai_usage_records"))
            rt.token_tracker.record_usage(
                provider="openai",
                model="gpt-4.1-mini",
                task_type="asset_summary",
                input_tokens=100,
                output_tokens=100,
                estimated_cost_usd=1.9925,
                actual_cost_usd=1.9925,
                status="success",
            )
            est = estimate_tokens_from_text(sample, model="gpt-4.1-mini")
            assert est >= len(sample.encode("utf-8")), f"sample {idx} underestimated"
            with pytest.raises(BudgetExceededError):
                rt.cost_controller.enforce_before_call(
                    provider="openai",
                    model="gpt-4.1-mini",
                    estimated_input_tokens=est,
                    expected_output_tokens=1024,
                )


def test_p0_04_backup_copy_integrity_and_corrupted_starred_cas(tmp_path: Path) -> None:
    """覆盖 D1（损坏或 1 字节副本绝不计入 3-2-1 达标）与 D2（损坏的高星 CAS 同时进受损与未保护清单）。"""
    with _make_runtime(tmp_path) as rt:
        imp = rt.assets.import_bytes(
            b"important-four-star-asset-payload-bytes",
            name="高星核心图表.png",
            asset_type=AssetType.IMAGE,
            user_rating=4,
            actor="user",
        )
        # 创建正常主备 + 模拟两份副本
        pri_dir = tmp_path / "bak_pri"
        sec_dir = tmp_path / "bak_sec"
        off_dir = tmp_path / "bak_off"
        rec = rt.backups.create_backup(
            target_dir=pri_dir,
            secondary_dir=sec_dir,
            offsite_dir=off_dir,
            encrypt=True,
            actor="user",
        )
        assert rec.verification_status == "verified"

        # 模拟异地副本等长篡改 1 字节
        off_path = Path(rec.offsite_path)
        raw = bytearray(off_path.read_bytes())
        raw[0] ^= 0xFF
        off_path.write_bytes(bytes(raw))
        cov_damaged = rt.backups.audit_recovery_coverage(scope="curated")
        assert cov_damaged.has_offsite_copy is False
        assert cov_damaged.meets_3_2_1 is False

        # 再将副本截断为 1 字节
        off_path.write_bytes(b"X")
        cov_1b = rt.backups.audit_recovery_coverage(scope="curated")
        assert cov_1b.has_offsite_copy is False
        assert cov_1b.meets_3_2_1 is False

        # D2：模拟高星资产 CAS 等长损坏 -> 同时出现在 cas_corrupted_asset_ids 与 high_rated_unprotected_ids
        blob = rt.cas.get_blob_path(imp.version.content_hash)
        os.chmod(blob, stat.S_IWRITE | stat.S_IREAD)
        braw = bytearray(blob.read_bytes())
        braw[0] ^= 0xFF
        blob.write_bytes(bytes(braw))

        cov_corrupt = rt.backups.audit_recovery_coverage(scope="curated")
        assert imp.asset.id in cov_corrupt.cas_corrupted_asset_ids
        assert imp.asset.id in cov_corrupt.high_rated_unprotected_ids


def test_p1_05_06_hints_brief_knowledge_pagination_and_post_commit_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """覆盖 C1（精简提示无隐藏工具）、C2（2 KiB 裁剪保知识）、C3（501 条稳态分页）、C5（提交后镜像零孤儿）。"""
    with _make_runtime(tmp_path, auto_sync_vault=True) as rt:
        tools_core = PMOSMCPTools(
            rt, permission_level="candidate_submission", client_name="core_agent", profile="core"
        )
        tools_ro = PMOSMCPTools(rt, permission_level="read", client_name="ro_agent", profile="readonly")

        # 造 5 条长中文标题资产 + 1 条精准知识
        for i in range(5):
            rt.assets.import_bytes(
                f"asset-long-{i}".encode("utf-8"),
                name=f"超长标题检索靶标资产样本编号零零零{i}号用于挤压两千字节限制测试文件.py",
                description="检索靶标用于验证简报裁剪时不会把唯一精确知识挤出两千字节限制",
                asset_type=AssetType.SCRIPT,
                actor="user",
            )
        rt.knowledge.create_knowledge(
            title="检索靶标核心架构规范说明",
            content="关于检索靶标最关键的一条已验证架构规则",
            validation_status=ValidationStatus.VERIFIED,
            actor="user",
        )

        # C1：精简档指南与资产搜索 hint 不提及不可见的 get_asset / get_asset_usage_guide
        for t in (tools_core, tools_ro):
            guide = t.get_ai_guide_markdown()
            assert "get_asset" not in guide
            sr = t.pmos_search(kind="asset", q="检索靶标")
            assert "get_asset" not in str(sr.get("hint", ""))
            assert "get_asset_usage_guide" not in str(sr.get("hint", ""))

        # C2：pmos_brief 最终 <= 2048 字节且精准命中知识未被弹掉
        brief = tools_core.pmos_brief(goal="检索靶标")
        raw_bytes = len(json.dumps(brief, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        assert raw_bytes <= 2048
        assert any(h.get("kind") == "knowledge" for h in brief["hits"])

        # C5：模拟主页刷新首次抛 OSError，重试后实体=1、回执=1、Vault 笔记=1、replayed=True
        orig_refresh = rt.vault.refresh_homepage
        for kind_name, vault_dir_name in (("memory", "06-Experiences"), ("knowledge", "02-Knowledge")):
            # 先记录当前已有数量
            before_files = len(list((rt.vault.vault_dir / vault_dir_name).rglob("*.md"))) if (rt.vault.vault_dir / vault_dir_name).exists() else 0
            state = {"fail_once": True}

            def _flaky_refresh() -> Any:
                if state["fail_once"]:
                    state["fail_once"] = False
                    raise OSError("simulated homepage write failure")
                return orig_refresh()

            monkeypatch.setattr(rt.vault, "refresh_homepage", _flaky_refresh)
            req_id = f"req-post-commit-{kind_name}"
            with pytest.raises(OSError):
                tools_core.pmos_propose(
                    kind=kind_name,
                    title=f"提交后镜像测试-{kind_name}",
                    statement=f"验证事务提交后再刷主页防止孤儿文件-{kind_name}",
                    request_id=req_id,
                )
            replayed = tools_core.pmos_propose(
                kind=kind_name,
                title=f"提交后镜像测试-{kind_name}",
                statement=f"验证事务提交后再刷主页防止孤儿文件-{kind_name}",
                request_id=req_id,
            )
            assert replayed.get("idempotent_replay") is True
            assert replayed.get("mirror_status") == "synced"
            after_files = len(list((rt.vault.vault_dir / vault_dir_name).rglob("*.md")))
            assert after_files - before_files == 1
            receipt_cnt = rt.db.query_one(
                "SELECT COUNT(*) AS c FROM mcp_proposal_receipts WHERE request_id = ?", (req_id,)
            )["c"]
            assert receipt_cnt == 1
            if kind_name == "memory":
                row_cnt = rt.db.query_one(
                    "SELECT COUNT(*) AS c FROM personal_memories WHERE title = ?",
                    (f"提交后镜像测试-{kind_name}",),
                )["c"]
            else:
                row_cnt = rt.db.query_one(
                    "SELECT COUNT(*) AS c FROM knowledge WHERE title = ?",
                    (f"提交后镜像测试-{kind_name}",),
                )["c"]
            assert row_cnt == 1

        monkeypatch.setattr(rt.vault, "refresh_homepage", orig_refresh)

    # C3：独立空库造 501 条知识/记忆/项目，验证任意页 matched_total=501 且 offset=500 取回第 501 条
    p_dir = tmp_path / "pages_501"
    with _make_runtime(p_dir, auto_sync_vault=False) as rt_p:
        now = datetime.now(timezone.utc).isoformat()

        def _bulk_seed(conn: Any) -> None:
            for i in range(501):
                uid_k = str(uuid.uuid4())
                uid_m = str(uuid.uuid4())
                uid_p = str(uuid.uuid4())
                ts = f"2026-12-25T10:{i // 60:02d}:{i % 60:02d}+00:00"
                conn.execute(
                    """
                    INSERT INTO knowledge (id, title, content, knowledge_type, confidence, validation_status, current_revision, created_at, updated_at)
                    VALUES (?, ?, ?, 'concept', 0.7, 'unverified', 1, ?, ?)
                    """,
                    (uid_k, f"K-{i:03d}", f"知识内容 {i}", ts, ts),
                )
                conn.execute(
                    """
                    INSERT INTO personal_memories (memory_id, title, content, category, confidence, verification_status, expiration_status, current_revision, created_at, updated_at)
                    VALUES (?, ?, ?, 'experiences', 0.7, 'ai_inferred', 'active', 1, ?, ?)
                    """,
                    (uid_m, f"M-{i:03d}", f"记忆内容 {i}", ts, ts),
                )
                conn.execute(
                    """
                    INSERT INTO projects (id, name, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, 'active', ?, ?)
                    """,
                    (uid_p, f"P-{i:03d}", f"项目描述 {i}", ts, ts),
                )

        rt_p.db.write_transaction(_bulk_seed)
        t_ro = PMOSMCPTools(rt_p, permission_level="read", client_name="pager", profile="core")
        for kind in ("knowledge", "memory", "project"):
            p0 = t_ro.pmos_search(kind=kind, limit=20, offset=0)
            p180 = t_ro.pmos_search(kind=kind, limit=20, offset=180)
            p480 = t_ro.pmos_search(kind=kind, limit=20, offset=480)
            p500 = t_ro.pmos_search(kind=kind, limit=20, offset=500)
            assert p0["matched_total"] == 501 and p0["returned_count"] == 20 and p0["next_offset"] == 20
            assert p180["matched_total"] == 501 and p180["returned_count"] == 20 and p180["next_offset"] == 200
            assert p480["matched_total"] == 501 and p480["returned_count"] == 20 and p480["next_offset"] == 500
            assert p500["matched_total"] == 501 and p500["returned_count"] == 1 and "next_offset" not in p500


def test_p1_06_07_retrieval_identifier_guard_and_atomic_metadata_tag_write(tmp_path: Path) -> None:
    """覆盖 C6（歧义删标报错连带摘要回滚 + remove_tag_ids 专用入口）与检索硬编号/分类意图排序。"""
    with _make_runtime(tmp_path) as rt:
        tools = PMOSMCPTools(rt, permission_level="metadata_update", client_name="editor", profile="full")

        # C6：组合请求同时改 description 与裸删跨维同名标签 -> 报错且原摘要完整回滚
        imp = rt.assets.import_bytes(
            b"atomic-write-check",
            name="原子删标测试资产.py",
            description="原摘要",
            asset_type=AssetType.SCRIPT,
            tags=["项目:锁表", "问题:锁表"],
            actor="user",
        )
        with pytest.raises(ValidationError) as exc_info:
            tools.update_asset_metadata(
                asset_id=imp.asset.id,
                description="不应保留的摘要",
                remove_tags=["锁表"],
            )
        assert "tag_id=" in str(exc_info.value)
        refreshed = rt.assets.get_asset(imp.asset.id)
        assert refreshed is not None
        assert refreshed.description == "原摘要"
        assert len(refreshed.tags) == 2

        # 使用新增的 remove_tag_ids 专用入参精确删除 1 个维度，另一维度完好
        target_tag_id = next(t.id for t in refreshed.tags if t.category == "issue")
        updated = tools.update_asset_metadata(
            asset_id=imp.asset.id,
            description="合法更新后的摘要",
            remove_tag_ids=[target_tag_id],
        )
        assert updated["description"] == "合法更新后的摘要"
        assert updated["removed_tag_rows"] == 1
        assert len(updated["tag_items"]) == 1
        assert updated["tag_items"][0]["category"] == "project"

        # 检索硬编号约束 + 自然改写问法 + 防止同源子串叠加压过目标分类
        rt.assets.import_bytes(
            b"<svg></svg>",
            name="系统导航可编辑矢量图标.svg",
            description="可用于界面换色的矢量图标素材",
            asset_type=AssetType.SVG,
            actor="user",
        )
        rt.assets.import_bytes(
            b"fake-pptx",
            name="年度课题汇报演示文稿.pptx",
            description="科研项目终期答辩演示模板",
            asset_type=AssetType.DOCUMENT,
            actor="user",
        )
        rt.assets.import_bytes(
            b"paper-chart-png",
            name="按数据选图_顶刊统计对比图例.png",
            description="Nature 论文配图统计可视化曲线样例",
            asset_type=AssetType.IMAGE,
            tags=["论文图例库", "按数据选图"],
            actor="user",
        )
        rt.assets.import_bytes(
            b"<svg>noise</svg>",
            name="论文配图辅助矢量框.svg",
            description="论文配图边框装饰论文配图模板论文配图套件",
            asset_type=AssetType.SVG,
            actor="user",
        )

        # 硬编号 QAZX98765 不存在，绝不可返回 100 条无关论文配图
        r_missing_id = rt.search.search(SearchQuery(text="论文配图 QAZX98765", scope="curated", limit=5))
        assert r_missing_id.total_count == 0

        # 自然问法「论文配图」首条命中目标 paper_chart 而非被叠加刷分的 SVG
        r_paper = rt.search.search(SearchQuery(text="论文配图", scope="curated", limit=5))
        assert r_paper.total_count >= 1
        assert "按数据选图" in r_paper.items[0].asset_name

        # 自然问法「演讲用的投影片」与「能改颜色的图标」正常命中
        r_slides = rt.search.search(SearchQuery(text="演讲用的投影片", scope="curated", limit=5))
        assert r_slides.total_count >= 1
        assert r_slides.items[0].asset_name.endswith(".pptx")

        r_icon = rt.search.search(SearchQuery(text="能改颜色的图标", scope="curated", limit=5))
        assert r_icon.total_count >= 1
        assert r_icon.items[0].asset_type == AssetType.SVG
