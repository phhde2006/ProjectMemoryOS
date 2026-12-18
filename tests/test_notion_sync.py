"""Milestone 7 测试：Notion 六库云端镜像同步、冲突保护、敏感拦截与失败重试（规范第 11 节）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.container import MemoryOSRuntime
from app.core.models import AssetType, ImportMode, SecurityClassification
from app.notion.client import NotionAPIClient, NotionAuthError
from app.notion.schemas import NotionEntityType
from app.notion.sync_engine import NotionSyncEngine


class _FakeNotionServer:
    """进程内模拟 Notion REST API v1 服务端（支持 6 库创建、页面 CRUD、冲突改写与故障注入）。"""

    def __init__(self) -> None:
        self.databases: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, dict[str, Any]] = {}
        self.db_counter = 0
        self.page_counter = 0
        self.fail_next_page_writes = 0
        self.received_payloads: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer ntn_"):
            return httpx.Response(401, json={"message": "Unauthorized"})

        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        # POST /v1/databases
        if request.method == "POST" and path.endswith("/databases"):
            self.db_counter += 1
            db_id = f"db-{self.db_counter:04d}"
            obj = {"id": db_id, "object": "database", "properties": body.get("properties", {})}
            self.databases[db_id] = obj
            return httpx.Response(200, json=obj)

        # POST /v1/pages
        if request.method == "POST" and path.endswith("/pages"):
            if self.fail_next_page_writes > 0:
                self.fail_next_page_writes -= 1
                return httpx.Response(503, json={"message": "Notion temporarily unavailable"})
            self.page_counter += 1
            pid = f"page-{self.page_counter:04d}"
            self.received_payloads.append(body)
            page = {
                "id": pid,
                "object": "page",
                "parent": body.get("parent", {}),
                "properties": body.get("properties", {}),
                "last_edited_time": f"2026-12-16T10:00:{self.page_counter:02d}.000Z",
            }
            self.pages[pid] = page
            return httpx.Response(200, json=page)

        # GET /v1/pages/{page_id}
        if request.method == "GET" and "/pages/" in path:
            pid = path.rsplit("/pages/", 1)[-1]
            page = self.pages.get(pid)
            if page is None:
                return httpx.Response(404, json={"message": "Not found"})
            return httpx.Response(200, json=page)

        # PATCH /v1/pages/{page_id}
        if request.method == "PATCH" and "/pages/" in path:
            if self.fail_next_page_writes > 0:
                self.fail_next_page_writes -= 1
                return httpx.Response(503, json={"message": "Notion temporarily unavailable"})
            pid = path.rsplit("/pages/", 1)[-1]
            page = self.pages.get(pid)
            if page is None:
                return httpx.Response(404, json={"message": "Not found"})
            self.received_payloads.append(body)
            page["properties"] = body.get("properties", {})
            page["last_edited_time"] = "2026-12-16T11:30:00.000Z"
            return httpx.Response(200, json=page)

        return httpx.Response(404, json={"message": f"Unhandled {request.method} {path}"})


def _make_mock_engine(
    runtime: MemoryOSRuntime, fake: _FakeNotionServer
) -> NotionSyncEngine:
    http_client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    notion_client = NotionAPIClient(
        runtime.credentials,
        config=runtime.config.settings.notion,
        http_client=http_client,
        retry_backoff_seconds=0.01,
    )
    return NotionSyncEngine(
        runtime.db,
        notion_client,
        runtime.screener,
        runtime.audit,
        config=runtime.config.settings.notion,
    )


def test_notion_missing_token_fails_cleanly_without_losing_local_data(
    runtime: MemoryOSRuntime,
) -> None:
    """未配置 Notion Token 时明确抛出外部授权异常，本地数据毫发无损。"""
    proj = runtime.projects.create_project(name="本地权威项目")
    fake = _FakeNotionServer()
    engine = _make_mock_engine(runtime, fake)

    with pytest.raises(NotionAuthError):
        engine.sync_all(parent_page_id="parent-root-001")

    assert runtime.projects.get_project(proj.id) is not None


def test_notion_six_databases_idempotent_sync_sensitive_filter_and_large_binary_policy(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    """验证 6 库自动初始化、全部 6 类实体幂等同步、二次增量跳过、敏感拦截与大二进制元数据策略。"""
    runtime.credentials.set_credential("notion", "ntn_" "mock_valid_token_1234567890")
    fake = _FakeNotionServer()
    engine = _make_mock_engine(runtime, fake)

    # 准备全部 6 类本地记录
    src = runtime.sources.register_directory(sample_workspace["root"])
    proj = runtime.projects.create_project(
        name="非遗视觉与脚本总库",
        description="用于验证 Notion 六库镜像同步",
        tech_stack=["Python", "Blender"],
    )
    # 合法资产
    good_imp = runtime.assets.import_file(
        sample_workspace["reconstruct_script"],
        project_id=proj.id,
        asset_type=AssetType.SCRIPT,
        description="可靠的 3D 角色重建管线脚本",
        usage_instructions="python reconstruct_3d_character.py",
        tags=["3d", "reliable"],
        import_mode=ImportMode.MANAGED_COPY,
    )
    runtime.validations.record_validation(
        asset_version_id=good_imp.version.id,
        validation_type=ValidationEvidenceType.PYTHON_TEST_RESULT,
        result=ValidationOutcome.PASSED,
        details="pytest passed",
    )
    # 敏感资产（必须被拦截，绝不能上传至 Notion）
    sensitive_imp = runtime.assets.import_bytes(
        b"normal bytes",
        name="production_db_credentials.env",
        project_id=proj.id,
        asset_type=AssetType.OTHER,
        description="包含 OPENAI_API_KEY=sk-proj-" "secret12345678901234567890",
        security_classification=SecurityClassification.SENSITIVE_EXCLUDED,
    )
    # 合法知识 + 敏感知识
    runtime.knowledge.create_knowledge(
        title="Blender 批量渲染内存控制",
        content="开启 persistent_data 并按帧释放显存可稳定完成 4K 批渲染。",
        source_project_id=proj.id,
        source_asset_ids=[good_imp.asset.id],
        applicable_conditions="RTX 显存 >= 12GB",
    )
    runtime.knowledge.create_knowledge(
        title="误录的私钥片段",
        content="-----BEGIN " "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEATestSecret",
        source_project_id=proj.id,
    )

    # 首次全量同步：应自动建立全部 6 个数据库，并同步所有合规记录、拦截敏感记录
    report1 = engine.sync_all(parent_page_id="root-page-999", actor="test")
    assert len(fake.databases) == 6
    assert report1.blocked_sensitive >= 3  # 敏感资产 + 其版本 + 敏感知识
    assert report1.synced_count >= 6     # 至少包含 1 project + 1 asset + 1 version + 1 knowledge + 1 validation + 1 source
    assert report1.conflict_count == 0
    assert report1.retry_queued_count == 0

    # 严查所有发往 Notion 的请求体中绝不包含任何敏感密钥内容
    all_sent = json.dumps(fake.received_payloads, ensure_ascii=False)
    assert "sk-proj-" "secret12345678901234567890" not in all_sent
    assert "BEGIN RSA PRIVATE KEY" not in all_sent
    assert sensitive_imp.asset.id not in all_sent

    # 二次增量同步：未修改的记录必须 100% 增量跳过（幂等不重复建页）
    pages_before = len(fake.pages)
    report2 = engine.sync_all(parent_page_id="root-page-999", actor="test")
    assert report2.synced_count == 0
    assert report2.skipped_unchanged >= 6
    assert len(fake.pages) == pages_before


def test_notion_conflict_detection_preserves_local_authority_and_retry_recovers(
    runtime: MemoryOSRuntime,
) -> None:
    """验证远端冲突检测（绝不静默覆盖本地权威）及断网后重试队列完整恢复。"""
    runtime.credentials.set_credential("notion", "ntn_" "mock_valid_token_abcdef1234")
    fake = _FakeNotionServer()
    engine = _make_mock_engine(runtime, fake)

    proj = runtime.projects.create_project(name="本地权威项目A", description="本地原始说明")
    first = engine.sync_all(parent_page_id="root-page-001")
    assert first.synced_count == 1

    mapping = engine.list_mappings(entity_type=NotionEntityType.PROJECTS)[0]
    remote_pid = mapping.remote_page_id
    assert remote_pid in fake.pages

    # 模拟用户在 Notion 网页端手动修改了该页面，导致 last_edited_time 前进
    fake.pages[remote_pid]["last_edited_time"] = "2026-12-16T15:59:59.000Z"
    # 同时本地也更新了项目说明（本地为权威源）
    runtime.projects.update_project(proj.id, description="本地最新权威说明")

    # 正常增量同步必须检测到冲突，标记 conflict，绝不静默覆盖
    conflict_report = engine.sync_all(parent_page_id="root-page-001")
    assert conflict_report.conflict_count == 1
    c_map = engine.list_mappings(entity_type=NotionEntityType.PROJECTS)[0]
    assert c_map.sync_status == "conflict"
    # 确认本地 SQLite 权威数据完全未被远端污染
    local_proj = runtime.projects.get_project(proj.id)
    assert local_proj is not None and local_proj.description == "本地最新权威说明"

    # 显式以本地权威强制同步后解决冲突
    resolved = engine.sync_all(parent_page_id="root-page-001", force_local_authoritative=True)
    assert resolved.synced_count == 1
    assert resolved.conflict_count == 0

    # 故障恢复测试：新建资产并注入 503 服务端不可用，确认进入 pending_retry，恢复后重试成功
    runtime.assets.import_bytes(
        b"reusable script body",
        name="retry_test_asset.py",
        project_id=proj.id,
        asset_type=AssetType.SCRIPT,
    )
    # 连续返回 503（超过客户端单次调用重试次数）
    fake.fail_next_page_writes = 20
    fail_report = engine.sync_all(parent_page_id="root-page-001")
    assert fail_report.retry_queued_count >= 1
    pending = engine.list_mappings(sync_status="pending_retry")
    assert len(pending) >= 1

    # 模拟 Notion 恢复正常，调用 retry_failed_syncs() 自动补同步
    fake.fail_next_page_writes = 0
    rec_report = engine.retry_failed_syncs()
    assert rec_report.synced_count == len(pending)
    assert rec_report.retry_queued_count == 0
    assert engine.list_mappings(sync_status="pending_retry") == []


def test_notion_older_truncated_remote_timestamp_does_not_trigger_false_conflict(
    runtime: MemoryOSRuntime,
) -> None:
    """回归验证：当历史基准写入本地微秒时间且晚于 Notion 整分钟截断时间时，不误报假性冲突。"""
    runtime.credentials.set_credential("notion", "ntn_" "mock_valid_token_timefix01")
    fake = _FakeNotionServer()
    engine = _make_mock_engine(runtime, fake)

    proj = runtime.projects.create_project(name="时间戳兼容测试项目", description="初版说明")
    first = engine.sync_all(parent_page_id="root-page-001")
    assert first.synced_count == 1

    mapping = engine.list_mappings(entity_type=NotionEntityType.PROJECTS)[0]
    remote_pid = mapping.remote_page_id
    # 模拟远端返回整分钟截断时间（早于本地历史微秒基准）
    fake.pages[remote_pid]["last_edited_time"] = "2026-12-16T09:46:00.000Z"
    runtime.db.write_transaction(
        lambda conn: conn.execute(
            """
            UPDATE notion_sync_mappings
            SET remote_last_edited_time = '2026-12-16T09:48:47.972509+00:00',
                local_fingerprint = '',
                sync_status = 'conflict'
            WHERE id = ?
            """,
            (mapping.id,),
        )
    )

    rep = engine.sync_all(parent_page_id="root-page-001")
    assert rep.conflict_count == 0
    assert rep.synced_count == 1
    refreshed = engine.list_mappings(entity_type=NotionEntityType.PROJECTS)[0]
    assert refreshed.sync_status == "synced"
    assert refreshed.last_error == ""
