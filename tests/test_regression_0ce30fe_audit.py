"""针对 0ce30fe 回归复测报告全部 7 大项组合边界条件的专项端到端验收测试。"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai_gateway.base import BudgetExceededError, ProviderResponse
from app.ai_gateway.gateway import AIGateway, AITaskType
from app.api.server import create_app
from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import EntityNotFoundError, PermissionDeniedError, ValidationError
from app.core.models import AssetType, SearchQuery, SecurityClassification, SourceType, ValidationStatus
from app.mcp.server import create_mcp_server
from app.mcp.tools import PMOSMCPTools
from app.memory.models import MemoryCategory, MemoryVerificationStatus
from app.notion.schemas import NotionEntityType, serialize_validation_properties, serialize_version_properties
from app.notion.sync_engine import NotionSyncEngine

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _make_runtime(tmp_path: Path) -> MemoryOSRuntime:
    env = {
        "PMOS_DATA_DIR": str(tmp_path / "data"),
        "PMOS_LOGS_DIR": str(tmp_path / "logs"),
        "PMOS_BACKUPS_DIR": str(tmp_path / "backups"),
        "PMOS_CONFIG_DIR": str(PROJECT_ROOT / "config"),
        "PMOS_MIGRATIONS_DIR": str(PROJECT_ROOT / "migrations"),
    }
    cfg = ConfigManager.load(project_root=PROJECT_ROOT, env=env)
    cfg.settings.obsidian.auto_sync_on_write = False
    return MemoryOSRuntime(cfg, auto_migrate=True, start_jobs=False, logger_name=f"pmos.reg.{uuid.uuid4().hex[:6]}")


class _PagedFakeNotionClient:
    """支持 page_size=1 分页与同时间戳双改复现的 Notion 模拟器。"""

    def __init__(self, *, page_size_override: int = 1) -> None:
        self._page_size = page_size_override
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
        eff_size = min(page_size, self._page_size)
        start = int(start_cursor) if start_cursor else 0
        chunk = matched[start : start + eff_size]
        nxt = start + len(chunk)
        has_more = nxt < len(matched)
        return {
            "results": [json.loads(json.dumps(p)) for p in chunk],
            "has_more": has_more,
            "next_cursor": str(nxt) if has_more else None,
        }


def test_reg_p0_01_notion_same_timestamp_dual_edit_pull_and_direct_push(tmp_path: Path) -> None:
    """复现复测报告 P0-01 5 场景表（含同时间戳双端改写 + 跳过 pull 直接 push）。"""
    with _make_runtime(tmp_path) as rt:
        client = _PagedFakeNotionClient(page_size_override=1)
        engine = NotionSyncEngine(rt.db, client, rt.screener, rt.audit, rt.config.settings.notion)  # type: ignore[arg-type]

        # 建 5 条独立知识并完成首次同步
        items = []
        for idx in range(5):
            k = rt.knowledge.create_knowledge(
                title=f"知识条目-{idx}",
                content=f"初始正文-{idx}",
                validation_status=ValidationStatus.VERIFIED,
                actor="user",
            )
            items.append(k)

        rep0 = engine.sync_all(parent_page_id="root-page", actor="user")
        assert rep0.synced_count >= 5

        def _page_id_of(kid: str) -> str:
            m = engine._get_mapping(NotionEntityType.KNOWLEDGE, kid)
            assert m is not None and m.remote_page_id
            return m.remote_page_id

        # 场景 0：只改远端，时间戳相同 -> 进冲突，保留两端
        p0 = _page_id_of(items[0].id)
        client._pages[p0]["properties"]["Content"] = {"rich_text": [{"text": {"content": "远端同戳仅改0"}}]}

        # 场景 1：双端都改，远端时间前进 -> 进冲突，保留两端
        p1 = _page_id_of(items[1].id)
        rt.knowledge.update_knowledge(items[1].id, content="本机改写1", actor="user")
        client._pages[p1]["properties"]["Content"] = {"rich_text": [{"text": {"content": "远端改写1"}}]}
        client._pages[p1]["last_edited_time"] = "2026-12-25T10:10:00.000Z"

        # 场景 2（关键复现）：双端都改，远端时间戳完全不变 -> 绝不可静默覆盖，必须进 conflict
        p2 = _page_id_of(items[2].id)
        rt.knowledge.update_knowledge(items[2].id, content="本机改写2", actor="user")
        client._pages[p2]["properties"]["Content"] = {"rich_text": [{"text": {"content": "远端改写2"}}]}
        # 刻意不推进 p2 的 last_edited_time

        # 场景 3：只改远端，时间前进 -> 正文拉回且旧 verified 降级为 unverified
        p3 = _page_id_of(items[3].id)
        client._pages[p3]["properties"]["Content"] = {"rich_text": [{"text": {"content": "远端新正文3"}}]}
        client._pages[p3]["last_edited_time"] = "2026-12-25T10:15:00.000Z"

        # 场景 4：只改本机 -> 新值推到远端
        p4 = _page_id_of(items[4].id)
        rt.knowledge.update_knowledge(items[4].id, content="本机新正文4", actor="user")

        pull_rep = engine.pull_remote_changes(entity_types=(NotionEntityType.KNOWLEDGE,))
        push_rep = engine.sync_all(parent_page_id="root-page", actor="user")

        conflict_ids = {c["entity_id"] for c in pull_rep.conflicts}
        assert items[0].id in conflict_ids
        assert items[1].id in conflict_ids
        assert items[2].id in conflict_ids  # 双端同时间戳改写被准确拦下

        # 验证场景 2 远端与本机都未被静默覆盖
        assert client._pages[p2]["properties"]["Content"]["rich_text"][0]["text"]["content"] == "远端改写2"
        k2 = rt.knowledge.get_knowledge(items[2].id)
        assert k2 is not None and k2.content == "本机改写2"
        assert engine._get_mapping(NotionEntityType.KNOWLEDGE, items[2].id).sync_status == "conflict"  # type: ignore[union-attr]

        # 场景 3 拉回成功且降级 verified
        k3 = rt.knowledge.get_knowledge(items[3].id)
        assert k3 is not None and k3.content == "远端新正文3"
        assert k3.validation_status == ValidationStatus.UNVERIFIED

        # 场景 4 推送成功
        assert client._pages[p4]["properties"]["Content"]["rich_text"][0]["text"]["content"] == "本机新正文4"
        assert push_rep.conflict_count >= 1

        # 额外测试：守护进程跳过 pull 直接 push 时的同时间戳双端改写保护
        k_direct = rt.knowledge.create_knowledge(title="直推测试", content="基线正文", actor="user")
        engine.sync_all(parent_page_id="root-page", actor="user")
        pd = _page_id_of(k_direct.id)
        rt.knowledge.update_knowledge(k_direct.id, content="本机直推改写", actor="user")
        client._pages[pd]["properties"]["Content"] = {"rich_text": [{"text": {"content": "远端同戳改写"}}]}
        direct_push = engine.sync_all(parent_page_id="root-page", actor="user")
        assert any(c["entity_id"] == k_direct.id for c in direct_push.conflicts)
        assert client._pages[pd]["properties"]["Content"]["rich_text"][0]["text"]["content"] == "远端同戳改写"


def test_reg_p0_02_revision_isolation_validation_promotion_rest_parity_and_fake_source(tmp_path: Path) -> None:
    """复现复测报告 P0-02：修订串版、资产状态混用、自评借力升格、REST双标、假来源B级。"""
    with _make_runtime(tmp_path) as rt:
        tools_a = PMOSMCPTools(rt, permission_level="metadata_update", client_name="agent_a")
        tools_b = PMOSMCPTools(rt, permission_level="metadata_update", client_name="agent_b")
        tools_c = PMOSMCPTools(rt, permission_level="metadata_update", client_name="agent_c")

        # 1. 记忆与知识 rev/1 vs rev/2 vs rev/999 精确读取，杜绝串版
        mem = rt.memories.create_memory(
            title="框架选择",
            content="第1版决定：使用 Qt Widgets",
            category=MemoryCategory.DECISIONS,
            verification_status=MemoryVerificationStatus.USER_STATED,
            actor="user",
        )
        rt.memories.update_memory(
            mem.memory_id,
            content="第2版决定：改用 WebEngine 混合",
            explicit_user_confirmation=True,
            actor="user",
        )
        r_m1 = tools_a.pmos_read(ref=f"pmos:memory/{mem.memory_id}/rev/1")
        assert r_m1["ref"] == f"pmos:memory/{mem.memory_id}/rev/1"
        assert "第1版决定" in r_m1["content"]
        assert r_m1["is_latest"] is False
        r_m999 = tools_a.pmos_read(ref=f"pmos:memory/{mem.memory_id}/rev/999")
        assert r_m999["state"] == "revision_unavailable"
        assert r_m999["latest_ref"] == f"pmos:memory/{mem.memory_id}/rev/2"

        kn = rt.knowledge.create_knowledge(title="部署规范", content="V1部署说明", actor="user")
        rt.knowledge.update_knowledge(kn.id, content="V2部署说明", actor="user")
        r_k1 = tools_a.pmos_read(ref=f"pmos:knowledge/{kn.id}/rev/1")
        assert r_k1["ref"] == f"pmos:knowledge/{kn.id}/rev/1"
        assert "V1部署说明" in r_k1["content"]
        assert r_k1["is_latest"] is False
        r_k999 = tools_a.pmos_read(ref=f"pmos:knowledge/{kn.id}/rev/999")
        assert r_k999["state"] == "revision_unavailable"
        assert r_k999["latest_ref"] == f"pmos:knowledge/{kn.id}/rev/2"

        # 2. 只验证 v2 后读取 v1，v1 不得声称 verified
        sub = tools_a.register_asset(name="版本隔离脚本.py", content="print('v1')", asset_type="source_code")
        aid = sub["asset"]["id"]
        v1_id = sub["version"]["id"]
        v2 = rt.assets.add_version_from_bytes(aid, b"print('v2')", change_description="v2", actor="user").version
        tools_b.record_validation(
            asset_id=aid,
            asset_version_id=v2.id,
            validation_type="python_test_result",
            result="passed",
            evidence_uri="logs/v2_ok.txt",
            details="独立测试通过",
        )
        r_v1 = tools_a.pmos_read(ref=f"pmos:asset/{aid}/version/{v1_id}")
        assert r_v1["validation_status"] == "unverified"
        assert r_v1["version_verified"] is False
        assert r_v1["trust"] != "verified"

        # 3. 历史人工精选标 verified 但当前版无独立 passed 记录，简报绝不标 trust=verified
        curated = rt.assets.import_bytes(
            b"curated poster bytes",
            name="精选海报样例.png",
            asset_type=AssetType.IMAGE,
            description="人工精选但未跑实测",
            validation_status=ValidationStatus.VERIFIED,
            actor="user",
        )
        brief = tools_a.pmos_brief(goal="精选海报样例")
        matched_curated = [h for h in brief["hits"] if curated.asset.id in h["ref"]]
        assert matched_curated
        assert matched_curated[0]["trust"] == "curated_untested"
        assert matched_curated[0]["version_verified"] is False

        # 4. 提交者自报 passed 后，另一位仅报 partial -> 严禁借用旧自评升格为 verified
        sub2 = tools_a.register_asset(name="自证防借力.py", content="x = 1", asset_type="source_code")
        aid2 = sub2["asset"]["id"]
        ver2_id = sub2["version"]["id"]
        self_res = tools_a.record_validation(
            asset_id=aid2,
            asset_version_id=ver2_id,
            validation_type="python_test_result",
            result="passed",
            evidence_uri="logs/self.txt",
            details="提交者自报通过",
        )
        assert self_res["computed_status"] == "partially_verified"
        assert self_res["record"]["promotion_eligible"] is False

        partial_res = tools_b.record_validation(
            asset_id=aid2,
            asset_version_id=ver2_id,
            validation_type="runtime_log",
            result="partial",
            details="只核对了一半功能",
        )
        assert partial_res["computed_status"] == "partially_verified"
        assert rt.assets.get_asset(aid2).validation_status == ValidationStatus.PARTIALLY_VERIFIED  # type: ignore[union-attr]

        # 只有独立验证者 C 提交有证据 passed 后才升格 verified
        indep_res = tools_c.record_validation(
            asset_id=aid2,
            asset_version_id=ver2_id,
            validation_type="python_test_result",
            result="passed",
            evidence_uri="logs/indep.txt",
            details="独立回归全部通过",
        )
        assert indep_res["computed_status"] == "verified"

        # 5. REST API 与 MCP 共享统一验证规则（缺版本、空证据 passed 均拒绝）
        token = "pmos_test_" "rest_token_9876543210"
        app = create_app(rt, api_token=token, require_auth=True)
        api_client = TestClient(app)
        headers = {"Authorization": f"Bearer {token}"}

        resp_no_ver = api_client.post(
            f"/api/v1/assets/{aid2}/validate",
            json={"validation_type": "python_test_result", "result": "passed", "evidence_uri": "logs/a.log"},
            headers=headers,
        )
        assert resp_no_ver.status_code in (400, 422)

        resp_no_ev = api_client.post(
            f"/api/v1/assets/{aid2}/validate",
            json={"asset_version_id": ver2_id, "validation_type": "python_test_result", "result": "passed"},
            headers=headers,
        )
        assert resp_no_ev.status_code in (400, 422)

        # 6. 非空但数据库无法解析的合成来源 ID 提交 source_backed -> 退回 ai_inferred，不入底色
        fake_b = tools_a.memory_create(
            title="假来源偏好",
            content="声称有依据但来源并不存在",
            category="preferences",
            source_id="nonexistent-fake-source-999",
            verification_status="source_backed",
        )
        assert fake_b["verification_status"] == "ai_inferred"
        assert fake_b["verification_grade"] in ("C", "D")

        # 即使是历史遗留入库的无据 B 级，也不进入 profile/brief
        legacy_b = rt.memories.create_memory(
            title="历史无据B级",
            content="旧记录指向不存在的ID",
            category="preferences",
            source_id="legacy-unresolvable-id",
            verification_status=MemoryVerificationStatus.SOURCE_BACKED,
            actor="user",
        )
        prof = tools_a.get_profile_brief_resource()
        all_brief_ids = [item["memory_id"] for bucket in prof["categories"].values() for item in bucket]
        assert legacy_b.memory_id not in all_brief_ids


def test_reg_p0_03_full_egress_paths_revisions_citations_and_cjk_budget_ceiling(tmp_path: Path) -> None:
    """复现复测报告 P0-03：项目/历史修订/引文出站漏洞、file:///与EvidenceURI路径脱敏、18000字中文预算硬顶。"""
    with _make_runtime(tmp_path) as rt:
        tools = PMOSMCPTools(rt, permission_level="metadata_update", client_name="audit_agent")
        secret_marker = "internal only secret marker 9912"

        # 1. 受限项目在 active 资源、project_search、project_read、pmos_search 中全部被挡
        sec_proj = rt.projects.create_project(
            name="机密项目A",
            description=f"此项目包含 {secret_marker}",
            actor="user",
        )
        assert all(p["project_id"] != sec_proj.id for p in tools.get_active_projects_resource()["items"])
        assert all(p["id"] != sec_proj.id for p in tools.project_search(query="机密项目A")["items"])
        assert all(sec_proj.id not in p["ref"] for p in tools.pmos_search(kind="project", q="机密项目A")["hits"])
        with pytest.raises(EntityNotFoundError):
            tools.project_read(project_id=sec_proj.id)

        # 2. 受限记忆/知识改写为普通正文后，历史修订不得带出旧受限正文
        m = rt.memories.create_memory(
            title="普通标题",
            content=f"旧版受限内容 {secret_marker}",
            category=MemoryCategory.PREFERENCES,
            verification_status=MemoryVerificationStatus.USER_STATED,
            actor="user",
        )
        rt.memories.update_memory(
            m.memory_id,
            content="新版完全公开的普通偏好",
            explicit_user_confirmation=True,
            actor="user",
        )
        m_read = tools.memory_read(memory_id=m.memory_id, include_revisions=True)
        assert secret_marker not in json.dumps(m_read, ensure_ascii=False)
        with pytest.raises(EntityNotFoundError):
            tools.pmos_read(ref=f"pmos:memory/{m.memory_id}/rev/1")

        k = rt.knowledge.create_knowledge(
            title="普通知识",
            content=f"旧版受限知识 {secret_marker}",
            actor="user",
        )
        rt.knowledge.update_knowledge(k.id, content="新版普通知识正文", actor="user")
        k_read = tools.knowledge_read(knowledge_id=k.id, include_revisions=True)
        assert secret_marker not in json.dumps(k_read, ensure_ascii=False)
        with pytest.raises(EntityNotFoundError):
            tools.pmos_read(ref=f"pmos:knowledge/{k.id}/rev/1")

        # 3. 含受限词引文的知识被出站守卫拦截
        k_cite = rt.knowledge.create_knowledge(
            title="普通标题引文藏密",
            content="正文完全普通",
            source_citations=[f"cite: {secret_marker}"],
            actor="user",
        )
        assert all(it["id"] != k_cite.id for it in tools.knowledge_search(query="引文藏密")["items"])
        with pytest.raises(EntityNotFoundError):
            tools.knowledge_read(knowledge_id=k_cite.id)

        # 4. Notion StorageURI (file:///) 与 EvidenceURI 彻底脱敏，不含盘符与上级目录
        v_props = serialize_version_properties(
            {
                "id": "v1",
                "asset_id": "a1",
                "version_number": 1,
                "content_hash": "a" * 64,
                "file_size": 100,
                "storage_uri": "file:///C:/Users/private_user/secret_dir/report.pdf",
                "change_description": "init",
                "created_at": "2026-12-25T00:00:00Z",
            },
            asset_name="报告",
        )
        s_uri = v_props["StorageURI"]["rich_text"][0]["text"]["content"]
        assert s_uri == "local://report.pdf"
        assert "private_user" not in s_uri and "file://" not in s_uri

        ev_props = serialize_validation_properties(
            {
                "id": "vr1",
                "asset_version_id": "v1",
                "validation_type": "runtime_log",
                "result": "passed",
                "environment": "win11",
                "evidence_uri": r"..\..\secret_parent\proof.log",
                "details": "ok",
                "created_at": "2026-12-25T00:00:00Z",
            }
        )
        e_uri = ev_props["EvidenceURI"]["rich_text"][0]["text"]["content"]
        assert e_uri == "evidence://proof.log"
        assert "secret_parent" not in e_uri and ".." not in e_uri

        # 5. 18,000 字中文财务文本压力样本在 $1.9925 账本余额下绝不穿透 $2.00 日上限
        rt.ai_gateway._tracker.record_usage(
            provider="openai",
            model="gpt-4.1-mini",
            task_type="classification",
            input_tokens=100,
            output_tokens=100,
            estimated_cost_usd=1.9925,
            actual_cost_usd=1.9925,
            status="success",
            billing_state="settled",
        )

        class _DummyProvider:
            provider_name = "openai"

            def is_configured(self) -> bool:
                return True

            def default_model(self) -> str:
                return "gpt-4.1-mini"

            def embedding_model(self) -> str:
                return "text-embedding-3-small"

            async def chat_json(self, *args: Any, **kwargs: Any) -> ProviderResponse:
                return ProviderResponse(
                    provider="openai",
                    model="gpt-4.1-mini",
                    content="{}",
                    input_tokens=19548,
                    output_tokens=32,
                    estimated_cost_usd=0.0078704,
                )

        rt.ai_gateway._registry.register(_DummyProvider())  # type: ignore[arg-type]
        rt.ai_gateway.set_ai_consent(True)
        cjk_payload = ("资产负债表净利润现金流核算审计" * 1300)[:18000]

        with pytest.raises(BudgetExceededError):
            asyncio.run(
                rt.ai_gateway.summarize_asset(
                    cjk_payload,
                    preferred_provider="openai",
                )
            )
        summary = rt.ai_gateway.get_usage_summary()
        assert summary.daily_spend_usd <= 2.0


def test_reg_p0_04_backup_321_offline_same_drive_and_cas_same_length_corruption(tmp_path: Path) -> None:
    """复现复测报告 P0-04：同盘三目录不达标3-2-1、副本消失立刻失效、CAS同长度损坏不报ok。"""
    with _make_runtime(tmp_path) as rt:
        tools = PMOSMCPTools(rt, permission_level="read", client_name="reader")
        imported = rt.assets.import_bytes(
            b"original-payload-bytes-1234567890",
            name="关键资产.txt",
            asset_type=AssetType.DOCUMENT,
            actor="user",
        )
        aid = imported.asset.id
        vid = imported.version.id
        sha = imported.version.content_hash

        # 同盘创建主备 + 两个同盘目录副本 -> 绝不可判 meets_3_2_1=True
        sec_dir = tmp_path / "sec_copy"
        off_dir = tmp_path / "off_copy"
        rt.backups.create_backup(
            encrypt=True,
            secondary_dir=sec_dir,
            offsite_dir=off_dir,
            actor="user",
        )
        cov_same_drive = rt.backups.audit_recovery_coverage(scope="curated")
        assert cov_same_drive.primary_copy_present is True
        assert cov_same_drive.has_secondary_copy is True
        assert cov_same_drive.meets_3_2_1 is False  # 同盘多目录不算跨介质 3-2-1

        # 删除第二与异地副本文件 -> 立即失去有效标记
        for f in list(sec_dir.glob("*")) + list(off_dir.glob("*")):
            f.unlink()
        cov_offline = rt.backups.audit_recovery_coverage(scope="curated")
        assert cov_offline.has_secondary_copy is False
        assert cov_offline.has_offsite_copy is False
        assert cov_offline.meets_3_2_1 is False

        # 模拟 CAS 对象同长度字节篡改 -> audit 与 pmos_read 均不得返回 ok
        blob = rt.cas.get_blob_path(sha)
        assert blob is not None and blob.is_file()
        raw_bytes = blob.read_bytes()
        tampered = bytes([raw_bytes[0] ^ 0xFF]) + raw_bytes[1:]
        assert len(tampered) == len(raw_bytes)
        blob.chmod(0o666)
        blob.write_bytes(tampered)

        cov_corrupt = rt.backups.audit_recovery_coverage(scope="curated")
        assert cov_corrupt.cas_backed_count == 0
        assert aid in cov_corrupt.cas_corrupted_asset_ids

        read_corrupt = tools.pmos_read(ref=f"pmos:asset/{aid}/version/{vid}")
        assert read_corrupt["integrity"] == "corrupted"


def test_reg_p1_05_06_07_run_mcp_examples_search_pagination_idempotency_tags_and_notes(tmp_path: Path) -> None:
    """复现复测报告 P1-05/06/07：示例脚本 stdio 握手、精简搜索标题摘要、知识配额、分页、跨进程去重、新中文问法、裸词防删与评语保护。"""
    import os
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    # 1. 真实 stdio 子进程验证 scripts/run_mcp.py 完整支持示例配置参数
    async def _probe_run_mcp(profile: str, perm: str) -> list[str]:
        env = {
            **os.environ,
            "PMOS_PROJECT_ROOT": str(PROJECT_ROOT),
            "PMOS_DATA_DIR": str(tmp_path / f"stdio_{profile}_{perm}" / "data"),
            "PMOS_LOGS_DIR": str(tmp_path / f"stdio_{profile}_{perm}" / "logs"),
            "PMOS_BACKUPS_DIR": str(tmp_path / f"stdio_{profile}_{perm}" / "backups"),
            "PYTHONUTF8": "1",
        }
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                str(PROJECT_ROOT / "scripts" / "run_mcp.py"),
                "--transport",
                "stdio",
                "--profile",
                profile,
                "--permission-level",
                perm,
                "--client-name",
                "codex",
            ],
            env=env,
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                listed = await session.list_tools()
                return sorted(t.name for t in listed.tools)

    core_tools = asyncio.run(_probe_run_mcp("core", "candidate_submission"))
    assert core_tools == ["pmos_brief", "pmos_propose", "pmos_read", "pmos_search"]
    ro_tools = asyncio.run(_probe_run_mcp("readonly", "read"))
    assert ro_tools == ["pmos_brief", "pmos_read", "pmos_search"]

    with _make_runtime(tmp_path) as rt:
        _, core_svc = create_mcp_server(rt, permission_level="candidate_submission", profile="core", client_name="codex")
        full_svc = PMOSMCPTools(rt, permission_level="metadata_update", client_name="codex")

        # 2. core 档 pmos://guide 不教模型去调该档不存在的旧工具
        guide_md = core_svc.get_ai_guide_markdown()
        assert "pmos_brief" in guide_md and "pmos_search" in guide_md
        assert "search_assets" not in guide_md and "get_asset(" not in guide_md

        # 3. 5 条同名资产 + 1 条精准知识 -> pmos_search 保留标题/摘要、pmos_brief 预留知识位且写入 agent_activity
        for i in range(5):
            rt.assets.import_bytes(
                f"asset body {i}".encode(),
                name=f"图表规范资产-{i}.png",
                asset_type=AssetType.IMAGE,
                description=f"清晰摘要说明第{i}号",
                tags=["主题:论文图例", "类型:科研图"],
                actor="user",
            )
        rt.knowledge.create_knowledge(
            title="图表规范资产配色原则",
            content="顶刊配色应控制在高对比低饱和区间",
            validation_status=ValidationStatus.VERIFIED,
            actor="user",
        )
        s_res = core_svc.pmos_search(kind="asset", q="图表规范资产", limit=5)
        assert s_res["returned_count"] == 5
        assert all(h["title"].startswith("图表规范资产-") for h in s_res["hits"])
        assert all("清晰摘要说明" in h["summary"] for h in s_res["hits"])

        brief_res = core_svc.pmos_brief(goal="图表规范资产")
        assert any(h["kind"] == "knowledge" for h in brief_res["hits"])
        assert len(json.dumps(brief_res, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= 2048
        act_row = rt.db.query_one("SELECT COUNT(*) AS c FROM agent_activity WHERE tool = 'pmos_brief'")
        assert act_row is not None and int(act_row["c"]) >= 1

        # 4. 非资产三类分页（knowledge / memory / project）：各造 2 条，按 limit=1 翻页不重复且 matched_total 真实
        rt.knowledge.create_knowledge(title="分页知识B", content="分页测试内容B", actor="user")
        rt.knowledge.create_knowledge(title="分页知识A", content="分页测试内容A", actor="user")
        kp1 = core_svc.pmos_search(kind="knowledge", q="分页测试内容", limit=1, offset=0)
        kp2 = core_svc.pmos_search(kind="knowledge", q="分页测试内容", limit=1, offset=1)
        assert kp1["matched_total"] == 2 and kp1["next_offset"] == 1
        assert kp1["hits"][0]["id"] != kp2["hits"][0]["id"]

        rt.memories.create_memory(title="分页记忆1", content="分页记忆正文1", category=MemoryCategory.PREFERENCES, actor="user")
        rt.memories.create_memory(title="分页记忆2", content="分页记忆正文2", category=MemoryCategory.PREFERENCES, actor="user")
        mp1 = core_svc.pmos_search(kind="memory", q="分页记忆正文", limit=1, offset=0)
        mp2 = core_svc.pmos_search(kind="memory", q="分页记忆正文", limit=1, offset=1)
        assert mp1["matched_total"] == 2 and mp1["next_offset"] == 1
        assert mp1["hits"][0]["memory_id"] != mp2["hits"][0]["memory_id"]

        rt.projects.create_project(name="分页项目1", description="分页项目描述", actor="user")
        rt.projects.create_project(name="分页项目2", description="分页项目描述", actor="user")
        pp1 = core_svc.pmos_search(kind="project", q="分页项目", limit=1, offset=0)
        pp2 = core_svc.pmos_search(kind="project", q="分页项目", limit=1, offset=1)
        assert pp1["matched_total"] == 2 and pp1["next_offset"] == 1
        assert pp1["hits"][0]["ref"] != pp2["hits"][0]["ref"]

        # 5. pmos_propose 跨进程（全新 PMOSMCPTools 实例）持久化幂等去重 + 异文冲突拦截
        first_prop = core_svc.pmos_propose(
            kind="knowledge",
            title="跨进程去重标题",
            statement="这是一条需要跨进程幂等去重的结论",
            request_id="req-cross-proc-001",
        )
        restarted_svc = PMOSMCPTools(rt, permission_level="candidate_submission", client_name="codex", profile="core")
        replay_prop = restarted_svc.pmos_propose(
            kind="knowledge",
            title="跨进程去重标题",
            statement="这是一条需要跨进程幂等去重的结论",
            request_id="req-cross-proc-001",
        )
        assert replay_prop["ref"] == first_prop["ref"]
        assert replay_prop.get("idempotent_replay") is True
        with pytest.raises(ValidationError):
            restarted_svc.pmos_propose(
                kind="knowledge",
                title="跨进程去重标题",
                statement="篡改后的不同内容",
                request_id="req-cross-proc-001",
            )

        # 6. 泛化新中文问法 + facet="paper_chart" + "论文配图"/"科研配图" 不返回 0 条
        rt.assets.import_bytes(
            b"paper chart sample",
            name="论文图例-散点对比图.png",
            asset_type=AssetType.IMAGE,
            description="科研论文多组数据对比图例",
            tags=["论文图例", "按数据选图"],
            actor="user",
        )
        pchart = rt.search.search(SearchQuery(text="论文配图", facet="paper_chart", scope="curated", limit=5))
        assert pchart.total_count >= 1
        pchart2 = rt.search.search(SearchQuery(text="科研配图", facet="paper_chart", scope="curated", limit=5))
        assert pchart2.total_count >= 1

        # 7. P1-07：MCP 裸词命中多维拒绝跨维误删 + 禁止外部覆写用户个人态度评语
        tag_asset = rt.assets.import_bytes(
            b"tag test",
            name="双维标签样本.py",
            asset_type=AssetType.SOURCE_CODE,
            tags=["项目:锁表", "问题:锁表"],
            actor="user",
        ).asset
        rt.assets.rate_asset(tag_asset.id, user_rating=5, user_attitude_note="本人亲自标注主力首选", actor="user")

        with pytest.raises(ValidationError) as exc_info:
            full_svc.update_asset_metadata(asset_id=tag_asset.id, remove_tags=["锁表"])
        assert "项目:锁表" in str(exc_info.value) and "问题/Bug:锁表" in str(exc_info.value)
        assert len(rt.assets.get_tags(tag_asset.id)) == 2

        full_svc.update_asset_metadata(asset_id=tag_asset.id, remove_tags=["问题:锁表"])
        remained = rt.assets.get_tags(tag_asset.id)
        assert len(remained) == 1 and remained[0].category == "project"

        with pytest.raises(PermissionDeniedError):
            full_svc.update_asset_metadata(asset_id=tag_asset.id, user_attitude_note="AI试图覆盖用户评语")
        with pytest.raises(PermissionDeniedError):
            full_svc.register_asset(name="带评语.txt", content="abc", user_attitude_note="AI自填评语")
        assert rt.assets.get_asset(tag_asset.id).user_attitude_note == "本人亲自标注主力首选"  # type: ignore[union-attr]
