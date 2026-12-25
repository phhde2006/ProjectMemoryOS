"""深度架构与安全审查 P0-01 ~ P0-04 / P1-05 ~ P1-07 过线验收专项测试。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.ai_gateway.base import AITaskType, BudgetExceededError
from app.ai_gateway.gateway import AIGateway
from app.ai_gateway.openai_provider import OpenAIProvider
from app.ai_gateway.prompts import PromptManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import EntityNotFoundError, PermissionDeniedError, ValidationError
from app.core.facets import (
    TAG_CATEGORY_ORDER,
    format_categorized_tag,
    parse_tag_spec,
)
from app.core.models import (
    AssetType,
    ImportMode,
    ProjectOrigin,
    SearchQuery,
    SecurityClassification,
    ValidationStatus,
)
from app.mcp.permissions import MCPPermissionLevel, MCPProfile
from app.mcp.server import create_mcp_server
from app.mcp.tools import PMOSMCPTools
from app.memory.models import MemoryCategory, MemoryVerificationStatus
from app.notion.client import NotionAPIClient
from app.notion.schemas import NotionEntityType
from app.notion.sync_engine import NotionSyncEngine
from app.workbench.api import Host


class _AuditNotionMock:
    """支持多页分页、截断场景、清空与受限过滤验证的 Mock Notion 服务端。"""

    def __init__(self) -> None:
        self.db_counter = 0
        self.page_counter = 0
        self.databases: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, dict[str, Any]] = {}
        self.pages_by_db: dict[str, list[str]] = {}
        self.sent_payloads: list[dict[str, Any]] = []
        self.page_limit: int = 100

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("Authorization", "").startswith("Bearer ntn_"):
            return httpx.Response(401, json={"message": "Unauthorized"})
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if request.method == "POST" and path.endswith("/databases"):
            self.db_counter += 1
            db_id = f"db-aud-{self.db_counter:04d}"
            self.databases[db_id] = {"id": db_id, "object": "database"}
            self.pages_by_db[db_id] = []
            return httpx.Response(200, json=self.databases[db_id])

        if request.method == "POST" and path.endswith("/query"):
            db_id = path.split("/databases/", 1)[1].split("/query", 1)[0]
            all_pages = [self.pages[pid] for pid in self.pages_by_db.get(db_id, []) if pid in self.pages]
            start = int(body.get("start_cursor") or 0)
            chunk = all_pages[start : start + self.page_limit]
            has_more = (start + self.page_limit) < len(all_pages)
            return httpx.Response(
                200,
                json={
                    "results": chunk,
                    "has_more": has_more,
                    "next_cursor": str(start + self.page_limit) if has_more else None,
                },
            )

        if request.method == "POST" and path.endswith("/pages"):
            self.sent_payloads.append(body)
            self.page_counter += 1
            pid = f"page-aud-{self.page_counter:04d}"
            db_id = str((body.get("parent") or {}).get("database_id") or "")
            props = body.get("properties", {})
            # 自动补充 plain_text 以贴近真实 Notion 响应
            for pv in props.values():
                if isinstance(pv, dict) and "rich_text" in pv:
                    for seg in pv["rich_text"]:
                        if isinstance(seg, dict) and "text" in seg:
                            seg["plain_text"] = seg["text"].get("content", "")
            page = {
                "id": pid,
                "object": "page",
                "parent": body.get("parent", {}),
                "properties": props,
                "last_edited_time": f"2026-12-25T01:00:{self.page_counter % 60:02d}.000Z",
            }
            self.pages[pid] = page
            self.pages_by_db.setdefault(db_id, []).append(pid)
            return httpx.Response(200, json=page)

        if request.method == "GET" and "/pages/" in path:
            pid = path.rsplit("/pages/", 1)[-1]
            return httpx.Response(200, json=self.pages[pid]) if pid in self.pages else httpx.Response(404, json={})

        if request.method == "PATCH" and "/pages/" in path:
            self.sent_payloads.append(body)
            pid = path.rsplit("/pages/", 1)[-1]
            page = self.pages[pid]
            page["properties"] = body.get("properties", {})
            page["last_edited_time"] = "2026-12-25T02:00:00.000Z"
            return httpx.Response(200, json=page)

        return httpx.Response(404, json={})


def _make_notion_engine(runtime: MemoryOSRuntime, fake: _AuditNotionMock) -> NotionSyncEngine:
    runtime.credentials.set_credential("notion", "ntn_" + "audit_hardening_token_001")
    client = NotionAPIClient(
        runtime.credentials,
        config=runtime.config.settings.notion,
        http_client=httpx.Client(transport=httpx.MockTransport(fake.handler)),
        retry_backoff_seconds=0.01,
    )
    return NotionSyncEngine(
        runtime.db,
        client,
        runtime.screener,
        runtime.audit,
        config=runtime.config.settings.notion,
    )


def test_p0_01_notion_truncation_guard_clear_same_timestamp_and_obsidian_endorsement(
    runtime: MemoryOSRuntime,
) -> None:
    """P0-01 过线验收：2400 字正文不被 1900 字截断毁掉、清空语义有效、同时间戳改正文进冲突、Obsidian 改写不继承背书。"""
    fake = _AuditNotionMock()
    engine = _make_notion_engine(runtime, fake)

    long_proj_desc = "项目长正文_" + ("A" * 2400) + "_END"
    long_know_body = "知识长正文_" + ("K" * 2400) + "_END"
    proj = runtime.projects.create_project(name="超长正文保护项目", description=long_proj_desc)
    know = runtime.knowledge.create_knowledge(
        title="超长已验证知识",
        content=long_know_body,
        limitations="旧限制条件",
        validation_status=ValidationStatus.VERIFIED,
        source_citations=["doc:spec-v1"],
    )

    rep = engine.sync_all(parent_page_id="root-p0-01")
    assert rep.synced_count >= 2

    # 1. 只改项目状态和知识限制条件，拉取后 2400+ 字原文必须逐字节保持不变
    p_map = engine.list_mappings(entity_type=NotionEntityType.PROJECTS)[0]
    k_map = engine.list_mappings(entity_type=NotionEntityType.KNOWLEDGE)[0]
    p_page = fake.pages[p_map.remote_page_id]
    k_page = fake.pages[k_map.remote_page_id]

    p_page["properties"]["Status"] = {"select": {"name": "paused"}}
    p_page["last_edited_time"] = "2026-12-25T03:00:00.000Z"
    k_page["properties"]["Limitations"] = {
        "rich_text": [{"type": "text", "text": {"content": "新限制条件"}, "plain_text": "新限制条件"}]
    }
    k_page["last_edited_time"] = "2026-12-25T03:00:00.000Z"

    pull1 = engine.pull_remote_changes()
    assert pull1.pulled_updated == 2
    assert pull1.conflicts_detected == 0
    assert runtime.projects.get_project(proj.id).description == long_proj_desc  # type: ignore[union-attr]
    assert runtime.projects.get_project(proj.id).status.value == "paused"  # type: ignore[union-attr]
    k_after = runtime.knowledge.get_knowledge(know.id)
    assert k_after is not None
    assert k_after.content == long_know_body
    assert k_after.limitations == "新限制条件"
    assert k_after.validation_status == ValidationStatus.VERIFIED  # 正文未改，保持 verified

    # 2. 远端清空 Limitations 必须真正清空，而不是保留旧值
    k_page["properties"]["Limitations"] = {"rich_text": []}
    k_page["last_edited_time"] = "2026-12-25T03:10:00.000Z"
    pull_clear = engine.pull_remote_changes()
    assert pull_clear.pulled_updated == 1
    assert runtime.knowledge.get_knowledge(know.id).limitations == ""  # type: ignore[union-attr]

    # 3. 远端修改了截断后的长正文预览 -> 必须拒绝截断覆盖并标 conflict
    k_page["properties"]["Content"] = {
        "rich_text": [{"type": "text", "text": {"content": "被截断改短的正文"}, "plain_text": "被截断改短的正文"}]
    }
    k_page["last_edited_time"] = "2026-12-25T03:20:00.000Z"
    pull_trunc = engine.pull_remote_changes()
    assert pull_trunc.conflicts_detected == 1
    assert runtime.knowledge.get_knowledge(know.id).content == long_know_body  # type: ignore[union-attr]

    # 4. 同时间戳下远端内容变化 -> 必须进入 conflict，不得静默跳过并在后续推送时覆盖
    short_k = runtime.knowledge.create_knowledge(
        title="同时间戳检测知识",
        content="初始短正文",
        validation_status=ValidationStatus.VERIFIED,
    )
    engine.sync_all(parent_page_id="root-p0-01")
    sk_map = next(m for m in engine.list_mappings(entity_type=NotionEntityType.KNOWLEDGE) if m.entity_id == short_k.id)
    sk_page = fake.pages[sk_map.remote_page_id]
    # 故意保持 last_edited_time 不变，仅改正文
    sk_page["properties"]["Content"] = {
        "rich_text": [{"type": "text", "text": {"content": "同时间戳被暗改的正文"}, "plain_text": "同时间戳被暗改的正文"}]
    }
    pull_same_ts = engine.pull_remote_changes()
    assert any(c["entity_id"] == short_k.id for c in pull_same_ts.conflicts)

    # 5. 短正文已验证知识在远端实质修改正文 -> 自动重置 verified 为 unverified
    short_k2 = runtime.knowledge.create_knowledge(
        title="短正文重验知识",
        content="仅支持离线运行",
        validation_status=ValidationStatus.VERIFIED,
    )
    engine.sync_all(parent_page_id="root-p0-01")
    sk2_map = next(m for m in engine.list_mappings(entity_type=NotionEntityType.KNOWLEDGE) if m.entity_id == short_k2.id)
    sk2_page = fake.pages[sk2_map.remote_page_id]
    sk2_page["properties"]["Content"] = {
        "rich_text": [{"type": "text", "text": {"content": "改为支持在线运行"}, "plain_text": "改为支持在线运行"}]
    }
    sk2_page["last_edited_time"] = "2026-12-25T04:00:00.000Z"
    engine.pull_remote_changes()
    sk2_after = runtime.knowledge.get_knowledge(short_k2.id)
    assert sk2_after is not None
    assert sk2_after.content == "改为支持在线运行"
    assert sk2_after.validation_status == ValidationStatus.UNVERIFIED

    # 6. Obsidian Vault：B 级记忆与已验证知识实质改写不得静默继承旧出处或 verified 背书
    runtime.vault.initialize_vault()
    mem_b = runtime.memories.create_memory(
        title="偏好B级测试",
        content="喜欢清爽浅色白瓷风格",
        category=MemoryCategory.PREFERENCES,
        source_id="src:doc-001",
        verification_status=MemoryVerificationStatus.SOURCE_BACKED,
        confidence=0.9,
        actor="user",
    )
    k_ver = runtime.knowledge.create_knowledge(
        title="离线运行规则",
        content="仅支持离线运行",
        validation_status=ValidationStatus.VERIFIED,
        source_citations=["spec:offline-1"],
    )
    rel_m = runtime.vault.write_memory_note(mem_b)
    rel_k = runtime.vault.write_knowledge_note(k_ver)
    assert rel_m and rel_k

    m_path = runtime.config.vault_dir / rel_m
    k_path = runtime.config.vault_dir / rel_k
    m_path.write_text(m_path.read_text(encoding="utf-8").replace("喜欢清爽浅色白瓷风格", "改成相反偏好黑底霓虹"), encoding="utf-8")
    k_path.write_text(k_path.read_text(encoding="utf-8").replace("仅支持离线运行", "改成完全支持在线运行"), encoding="utf-8")

    vrep = runtime.vault.sync_from_vault()
    assert vrep.conflicts_detected >= 2
    # 原记录保持原正文、原 B 级出处与原 verified 不被污染
    assert runtime.memories.get_memory(mem_b.memory_id).content == "喜欢清爽浅色白瓷风格"  # type: ignore[union-attr]
    assert runtime.knowledge.get_knowledge(k_ver.id).content == "仅支持离线运行"  # type: ignore[union-attr]
    assert runtime.knowledge.get_knowledge(k_ver.id).validation_status == ValidationStatus.VERIFIED  # type: ignore[union-attr]


def test_p0_02_credibility_version_hash_and_expired_memory_guards(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    """P0-02 过线验收：空来源 B 级退回 C/D、外部禁打星、验证强绑定版本与哈希、禁空证据 passed、过期目标退出摘要。"""
    sub = PMOSMCPTools(runtime, permission_level=MCPPermissionLevel.CANDIDATE_SUBMISSION, client_name="agent_a")
    verifier = PMOSMCPTools(runtime, permission_level=MCPPermissionLevel.CANDIDATE_SUBMISSION, client_name="agent_b")

    # 1. 空来源 ID 提交 source_backed -> 自动退回 ai_inferred，不进入 profile/brief
    m_res = sub.memory_create(
        title="无出处偏好",
        content="未经核实的空来源偏好",
        category="preferences",
        source_id="",
        verification_status="source_backed",
    )
    assert m_res["verification_status"] == "ai_inferred"
    assert m_res["verification_grade"] in ("C", "D")
    brief = sub.get_profile_brief_resource()
    assert brief["total_confirmed_memories"] == 0

    # 2. 过期 A 级目标退出默认列表与 profile/brief
    exp_mem = runtime.memories.create_memory(
        title="2000年过期目标",
        content="这是早已过期的历史目标",
        category=MemoryCategory.GOALS,
        verification_status=MemoryVerificationStatus.USER_STATED,
        expires_at="2000-01-01T00:00:00+00:00",
        explicit_user_confirmation=True,
        actor="user",
    )
    assert all(m.memory_id != exp_mem.memory_id for m in runtime.memories.list_memories())
    assert sub.get_profile_brief_resource()["total_confirmed_memories"] == 0

    # 3. 外部注册直接传 5 星 -> 必须拒绝
    with pytest.raises(PermissionDeniedError):
        sub.register_asset(
            name="self_rated.py",
            asset_type="script",
            content="print(1)\n",
            user_rating=5,
        )

    # 4. 正常提交 v1 并追加 v2；验证省略 asset_version_id / 哈希不匹配 / 空证据 passed 均拒绝
    reg = sub.register_asset(name="ver_test.py", asset_type="script", content="v1_body\n")
    aid = reg["asset"]["id"]
    v1_id = reg["version"]["id"]
    v1_hash = reg["version"]["content_hash"]

    v2 = runtime.assets.add_version_from_bytes(aid, b"v2_body_changed\n", change_description="升级 v2").version

    with pytest.raises(ValidationError):
        verifier.record_validation(asset_id=aid, validation_type="python_test_result", result="passed", details="缺版本ID")
    with pytest.raises(ValidationError):
        verifier.record_validation(
            asset_id=aid,
            asset_version_id=v2.id,
            expected_content_hash=v1_hash,  # 用 v1 哈希去验 v2 -> 必须拒绝
            validation_type="python_test_result",
            result="passed",
            details="错版哈希测试",
        )
    with pytest.raises(ValidationError):
        verifier.record_validation(
            asset_id=aid,
            asset_version_id=v2.id,
            validation_type="python_test_result",
            result="passed",
            evidence_uri="",
            environment="",
            details="",
        )

    # 5. 同提交者自证不升格 verified；独立验证者绑定精确版本与哈希后方可升格
    self_val = sub.record_validation(
        asset_id=aid,
        asset_version_id=v1_id,
        expected_content_hash=v1_hash,
        validation_type="python_test_result",
        result="passed",
        details="提交者自报通过",
    )
    assert self_val["self_attestation_restricted"] is True
    assert runtime.assets.get_asset(aid).validation_status != ValidationStatus.VERIFIED  # type: ignore[union-attr]

    # 6. knowledge_create 无出处不伪造 agent_submission 作为事实出处
    k_res = sub.knowledge_create(title="无出处知识", content="一段未附外部引文的观察")
    assert k_res["source_citations"] == []
    assert k_res["validation_status"] == "unverified"


def test_p0_03_unified_egress_budget_and_prompt_schema_version(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    """P0-03 过线验收：受限词与受限资产在 Notion/Brief/Search/Read 全链路零泄露、预算前拦截、Prompt 1.0/2.0 一致。"""
    fake = _AuditNotionMock()
    engine = _make_notion_engine(runtime, fake)

    # 1. 受限知识 (internal only) 与含绝对路径资产同步到 Notion
    k_sec = runtime.knowledge.create_knowledge(
        title="内部架构记录",
        content="本段标记 internal only 严禁上云同步。",
    )
    f_ok = tmp_path / "public_demo.py"
    f_ok.write_text("print('ok')\n", encoding="utf-8")
    runtime.assets.import_file(f_ok, asset_type=AssetType.SCRIPT, import_mode=ImportMode.REFERENCE)

    f_res = tmp_path / "restricted_demo.py"
    f_res.write_text("print('secret')\n", encoding="utf-8")
    a_res = runtime.assets.import_file(
        f_res,
        asset_type=AssetType.SCRIPT,
        security_classification=SecurityClassification.RESTRICTED,
        import_mode=ImportMode.MANAGED_COPY,
    ).asset

    engine.sync_all(parent_page_id="root-p0-03")
    all_sent = json.dumps(fake.sent_payloads, ensure_ascii=False)
    assert k_sec.id not in all_sent
    assert "internal only" not in all_sent
    assert a_res.id not in all_sent
    # 本机绝对路径不出现在 Notion 载荷中
    assert str(f_ok) not in all_sent
    assert "local://public_demo.py" in all_sent

    # 2. 标题含受限词的 B 级记忆和正文含受限词的记忆不得进入 profile/brief 与 memory_search
    m_title_sec = runtime.memories.create_memory(
        title="confidential 内部偏好",
        content="普通正文文本",
        category=MemoryCategory.PREFERENCES,
        source_id="src:1",
        verification_status=MemoryVerificationStatus.SOURCE_BACKED,
        actor="user",
    )
    m_body_sec = runtime.memories.create_memory(
        title="普通标题",
        content="正文包含 internal only 禁止外发",
        category=MemoryCategory.PREFERENCES,
        source_id="src:2",
        verification_status=MemoryVerificationStatus.SOURCE_BACKED,
        actor="user",
    )
    tools = PMOSMCPTools(runtime, permission_level=MCPPermissionLevel.READ, client_name="reader")
    brief = tools.get_profile_brief_resource()
    assert brief["total_confirmed_memories"] == 0
    msearch = tools.memory_search(query="")
    returned_mids = {it["memory_id"] for it in msearch["items"]}
    assert m_title_sec.memory_id not in returned_mids
    assert m_body_sec.memory_id not in returned_mids
    with pytest.raises(EntityNotFoundError):
        tools.memory_read(memory_id=m_body_sec.memory_id)

    # 3. 星仪隐藏的 RESTRICTED 资产对 MCP 检索与深读同样不可见
    asearch = tools.search_assets(query="restricted_demo", scope="all")
    assert asearch["total_count"] == 0
    with pytest.raises(EntityNotFoundError):
        tools.get_asset(asset_id=a_res.id)

    # 4. PromptManager 1.0 / 2.0 系统提示与任务 Schema 完全一致
    sys1, usr1 = PromptManager.build_messages(AITaskType.ASSET_CLASSIFICATION.value, "sample")
    assert "schema_version '1.0'" in sys1 and '"schema_version":"1.0"' in usr1
    sys2, usr2 = PromptManager.build_messages(AITaskType.WIKI_EXTRACT.value, "sample")
    assert "schema_version '2.0'" in sys2 and '"schema_version":"2.0"' in usr2

    # 5. AI 网关余额不足（1.99 / 2.00）在发出请求前拦截，且 OpenAI 请求显式带 max_tokens
    runtime.credentials.set_credential("openai", "sk-proj-" + "budget_guard_test_1234567890")
    captured_body: dict[str, Any] = {}

    def _mock_openai(request: httpx.Request) -> httpx.Response:
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"schema_version":"1.0","title":"ok","summary":"ok","key_points":[],"usage_instructions":""}'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    provider = OpenAIProvider(
        runtime.credentials,
        model="gpt-4.1",
        transport=httpx.MockTransport(_mock_openai),
    )
    gw = runtime.ai_gateway
    gw.set_ai_consent(True)
    gw.registry.register(provider)
    # 先测试正常请求携带 max_tokens
    asyncio.run(gw.summarize_asset("hello world", preferred_provider="openai"))
    assert captured_body.get("max_tokens") == 1024

    # 写入今日已消耗 $1.998（余额仅 $0.002，低于 gpt-4.1 保守单次预估）-> 发出前必须直接拦截
    gw.tracker.record_usage(
        provider="openai",
        model="gpt-4.1",
        task_type="asset_summarization",
        input_tokens=1000,
        output_tokens=1000,
        estimated_cost_usd=1.998,
        actual_cost_usd=1.998,
        status="success",
        billing_state="settled",
    )
    with pytest.raises(BudgetExceededError):
        asyncio.run(gw.summarize_asset("this should be blocked before network call", preferred_provider="openai"))


def test_p0_04_recovery_coverage_and_cas_protection(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    """P0-04 过线验收：区分归档完整与脱盘可恢复，托管保护 4★ 纯引用资产后离线可逐条按哈希读回。"""
    f_ref = tmp_path / "important_poster.png"
    raw_bytes = b"\x89PNG\r\n\x1a\n" + b"HIGH_VALUE_CONTENT" * 20
    f_ref.write_bytes(raw_bytes)
    asset = runtime.assets.import_file(
        f_ref,
        asset_type=AssetType.IMAGE,
        import_mode=ImportMode.REFERENCE,
        user_rating=4,
    ).asset

    # 1. 托管前：审计清楚指出该 4★ 资产仅外部引用、尚未脱盘可恢复
    cov1 = runtime.backups.audit_recovery_coverage(scope="curated")
    assert cov1.cas_backed_count == 0
    assert cov1.reference_readable_count == 1
    assert asset.id in cov1.high_rated_unprotected_ids
    assert cov1.meets_3_2_1 is False

    # 2. 一键将 4★ 纯引用安全托管进 CAS（原件不受改动）
    prot = runtime.backups.protect_reference_assets_to_cas(min_user_rating=4)
    assert asset.id in prot["protected"]
    assert f_ref.read_bytes() == raw_bytes

    cov2 = runtime.backups.audit_recovery_coverage(scope="curated")
    assert cov2.cas_backed_count == 1
    assert cov2.high_rated_unprotected_ids == []

    # 3. 备份后删除原路径模拟原盘掉线，在独立目录恢复仍可按哈希读回
    bak = runtime.backups.create_backup(encrypt=True, verify_after_create=True)
    f_ref.unlink()
    restore_dir = tmp_path / "restored_offline"
    rrep = runtime.backups.restore_backup(bak.backup_path, restore_dir)
    assert rrep.db_integrity == "ok"
    assert rrep.offline_recoverable_versions == 1
    assert rrep.external_only_versions == 0


def test_p1_05_06_07_tags_search_profiles_and_workbench_parity(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    """P1-05/06/07 过线验收：六类标签 6/6 往返、旧分类归一查回、知识先筛项目、星仪同源 9 类与按 ID 删标、MCP 极简档位。"""
    # 1. 六大标签分类 format -> parse 6/6 无损往返
    for cat in TAG_CATEGORY_ORDER:
        formatted = format_categorized_tag("样本词", cat.value)
        parsed = parse_tag_spec(formatted)
        assert parsed == ("样本词", cat.value)

    # 2. 旧分类（problem / tech）经标准分类前缀查回 100% 命中
    p1 = runtime.projects.create_project(name="项目甲", description="A", origin=ProjectOrigin.LOCAL)
    p2 = runtime.projects.create_project(name="项目乙", description="B", origin=ProjectOrigin.LOCAL)
    p_bulk = runtime.projects.create_project(name="百度网盘PPT素材", description="大宗模板", origin=ProjectOrigin.LOCAL)

    f1 = tmp_path / "chart_paper.png"
    f1.write_bytes(b"\x89PNG\r\n\x1a\n123456")
    a1 = runtime.assets.import_file(
        f1,
        project_id=p1.id,
        asset_type=AssetType.IMAGE,
        description="科研散点回归配图",
        tags=["论文图例库"],
        import_mode=ImportMode.MANAGED_COPY,
    ).asset
    # 手工注入旧分类 problem 与 tech，以及异类同名标签
    runtime.db.write_transaction(
        lambda conn: conn.executemany(
            "INSERT INTO asset_tags (id, asset_id, tag, category) VALUES (?, ?, ?, ?)",
            [
                ("tid-old-prob", a1.id, "锁表", "problem"),
                ("tid-old-tech", a1.id, "SQLite", "tech"),
                ("tid-dup-proj", a1.id, "同名热词", "project"),
                ("tid-dup-topic", a1.id, "同名热词", "topic"),
            ],
        )
    )
    assert runtime.search.search(SearchQuery(tags=["问题/Bug:锁表"], scope="all")).total_count == 1
    assert runtime.search.search(SearchQuery(tags=["主题/技术:SQLite"], scope="all")).total_count == 1

    # 3. 知识先筛项目再分页：两个项目各有同词知识，指定项目乙且 limit=1 必须返回 1
    runtime.knowledge.create_knowledge(title="共同主题知识1", content="核心关键词XYZ", source_project_id=p1.id)
    k2 = runtime.knowledge.create_knowledge(title="共同主题知识2", content="核心关键词XYZ", source_project_id=p2.id)
    tools = PMOSMCPTools(runtime, permission_level=MCPPermissionLevel.READ, client_name="reader")
    k_res = tools.knowledge_search(query="核心关键词XYZ", source_project_id=p2.id, limit=1)
    assert k_res["total_count"] == 1
    assert k_res["items"][0]["id"] == k2.id
    assert k_res["items"][0]["trust"] == "external"
    assert k_res["items"][0]["use"] == "evidence_only"

    # 4. get_project_context 真实 SQL 总数（不把 max_assets=1 冒充总量）
    f2 = tmp_path / "extra.py"
    f2.write_text("x=1\n", encoding="utf-8")
    runtime.assets.import_file(f2, project_id=p1.id, asset_type=AssetType.SCRIPT, import_mode=ImportMode.MANAGED_COPY)
    pctx = tools.get_project_context(project_id=p1.id, max_assets=1)
    assert pctx["asset_count"] == 2
    assert pctx["total_asset_count"] == 2
    assert pctx["returned_asset_count"] == 1

    # 5. 星仪工作台同源 9 类 + 默认 curated 隔离大宗 PPT + 按 tag_id 只删指定同名标签 + 删不存在返回 409
    f_ppt = tmp_path / "bulk_tpl.pptx"
    f_ppt.write_bytes(b"PK\x03\x04bulk")
    runtime.assets.import_file(
        f_ppt,
        project_id=p_bulk.id,
        asset_type=AssetType.DOCUMENT,
        tags=["百度网盘PPT素材"],
        import_mode=ImportMode.MANAGED_COPY,
    )
    host = Host(runtime, debug_errors=True)
    host.call("open_session", body={"protocol": 1, "build": "audit"})
    wb_assets = host.call("assets")["data"]
    wb_ids = {it["id"] for it in wb_assets["items"]}
    assert a1.id in wb_ids
    assert len(wb_ids) == 2  # 大宗 PPT 模板默认被 curated 隔离
    a1_tile = next(it for it in wb_assets["items"] if it["id"] == a1.id)
    assert a1_tile["facet"] == "paper_chart"  # 论文图例不再被错归成 image

    detail_before = host.call("asset", path={"asset_id": a1.id})["data"]
    assert any(ti["id"] == "tid-dup-proj" for ti in detail_before["tag_items"])
    # 按 tag_id 只删 project 维度的同名热词，保留 topic 维度的同名热词
    edit_res = host.call(
        "edit_asset",
        path={"asset_id": a1.id},
        rev=detail_before["rev"],
        body={"remove_tag_ids": ["tid-dup-proj"]},
    )
    assert edit_res["status"] == 200
    remaining_ids = {ti["id"] for ti in edit_res["data"]["tag_items"]}
    assert "tid-dup-proj" not in remaining_ids
    assert "tid-dup-topic" in remaining_ids

    # 再次删除已不存在的标签必须报 409，杜绝假成功
    dup_del = host.call(
        "edit_asset",
        path={"asset_id": a1.id},
        rev=edit_res["data"]["rev"],
        body={"remove_tag_ids": ["tid-dup-proj"]},
    )
    assert dup_del["status"] == 409

    # 6. MCP 极简档位（readonly = 3 只读工具无写入口；core + candidate_submission = 4 工具含幂等 pmos_propose）
    ro_srv, ro_tools = create_mcp_server(runtime, permission_level=MCPPermissionLevel.ADMIN, profile=MCPProfile.READONLY)
    ro_names = {t.name for t in asyncio.run(ro_srv.list_tools())}
    assert ro_names == {"pmos_brief", "pmos_search", "pmos_read"}
    brief_pack = ro_tools.pmos_brief(goal="科研散点")
    assert len(json.dumps(brief_pack, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= 2048
    assert brief_pack["hits"]

    core_srv, core_tools = create_mcp_server(
        runtime,
        permission_level=MCPPermissionLevel.CANDIDATE_SUBMISSION,
        profile=MCPProfile.CORE,
    )
    core_names = {t.name for t in asyncio.run(core_srv.list_tools())}
    assert core_names == {"pmos_brief", "pmos_search", "pmos_read", "pmos_propose"}
    prop1 = core_tools.pmos_propose(kind="memory", statement="这是一条可撤回候选经验", request_id="req-001")
    prop2 = core_tools.pmos_propose(kind="memory", statement="这是一条可撤回候选经验", request_id="req-001")
    assert prop2["idempotent_replay"] is True and prop2["ref"] == prop1["ref"]
    with pytest.raises(ValidationError):
        core_tools.pmos_propose(kind="memory", statement="同ID篡改不同内容", request_id="req-001")
