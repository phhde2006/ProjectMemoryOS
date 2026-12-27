"""Milestone 8 加固测试套件：全链路端到端集成、安全攻防审计、性能基准与新装迁移验证（规范第 18 & 19 节）。

所有测试均在完全隔离的临时目录（tmp_path）下运行，绝不触碰用户真实私人项目或生产库。
"""

from __future__ import annotations

import json
import sqlite3
import tarfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.api.auth import LocalAPIAuthManager, validate_bind_host
from app.api.server import create_app
from app.backup.manager import BackupManager
from app.classification.pipeline import AdmissionOutcome, ValidationEvidenceInput
from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.cli import doctor_main, init_main
from app.core.container import MemoryOSRuntime
from app.core.exceptions import (
    IntegrityError,
    PermissionDeniedError,
    SecurityPolicyError,
    ValidationError,
)
from app.core.models import (
    AssetType,
    ImportMode,
    SearchQuery,
    SecurityClassification,
    ValidationStatus,
)
from app.desktop.service_bridge import DesktopServiceBridge
from app.mcp.permissions import FORBIDDEN_DESTRUCTIVE_KEYWORDS, TOOL_REQUIRED_PERMISSION
from app.mcp.tools import PMOSMCPTools
from app.notion.client import NotionAPIClient
from app.notion.sync_engine import NotionSyncEngine
from app.storage.hashing import compute_file_sha256
from tests.conftest import PROJECT_ROOT


class _InMemoryNotionMock:
    """进程内模拟 Notion REST API v1，用于端到端全链路与安全泄露验证。"""

    def __init__(self) -> None:
        self.db_counter = 0
        self.page_counter = 0
        self.databases: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, dict[str, Any]] = {}
        self.received_bodies: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("Authorization", "").startswith("Bearer "):
            return httpx.Response(401, json={"message": "Unauthorized"})
        raw_body = request.content.decode("utf-8") if request.content else ""
        if raw_body:
            self.received_bodies.append(raw_body)
        body = json.loads(raw_body) if raw_body else {}
        path = request.url.path

        if request.method == "POST" and path.endswith("/databases"):
            self.db_counter += 1
            db_id = f"mock-db-{self.db_counter:04d}"
            obj = {"id": db_id, "object": "database", "properties": body.get("properties", {})}
            self.databases[db_id] = obj
            return httpx.Response(200, json=obj)

        if request.method == "POST" and path.endswith("/pages"):
            self.page_counter += 1
            pid = f"mock-page-{self.page_counter:04d}"
            page = {
                "id": pid,
                "object": "page",
                "parent": body.get("parent", {}),
                "properties": body.get("properties", {}),
                "last_edited_time": f"2026-12-16T12:00:{self.page_counter:02d}.000Z",
            }
            self.pages[pid] = page
            return httpx.Response(200, json=page)

        if request.method == "GET" and "/pages/" in path:
            pid = path.rsplit("/pages/", 1)[-1]
            page = self.pages.get(pid)
            return httpx.Response(200, json=page) if page else httpx.Response(404, json={})

        if request.method == "PATCH" and "/pages/" in path:
            pid = path.rsplit("/pages/", 1)[-1]
            page = self.pages.get(pid)
            if page is None:
                return httpx.Response(404, json={})
            page["properties"] = body.get("properties", {})
            page["last_edited_time"] = "2026-12-16T12:30:00.000Z"
            return httpx.Response(200, json=page)

        return httpx.Response(404, json={"message": f"Unhandled {request.method} {path}"})


def _build_isolated_runtime(tmp_path: Path, name: str) -> MemoryOSRuntime:
    base = tmp_path / name
    env = {
        "PMOS_DATA_DIR": str(base / "data"),
        "PMOS_LOGS_DIR": str(base / "logs"),
        "PMOS_BACKUPS_DIR": str(base / "backups"),
        "PMOS_LOG_LEVEL": "INFO",
    }
    return MemoryOSRuntime.from_root(
        PROJECT_ROOT,
        env=env,
        start_jobs=False,
        logger_name=f"pmos.m8.{name}",
    )


def test_end_to_end_full_lifecycle_integration(tmp_path: Path) -> None:
    """端到端集成测试：发现扫描 -> 准入评估与版本隔离 -> 双 MCP 协作 -> REST API -> 桌面桥接 -> Notion Mock -> 3-2-1 加密备份与灾难恢复。"""
    # 1. 构造隔离的模拟私人项目目录（含可复用代码、文档、排除目录与敏感 .env）
    workspace = tmp_path / "user_project_alpha"
    (workspace / "src").mkdir(parents=True)
    (workspace / "node_modules" / "pkg").mkdir(parents=True)
    reusable_py = workspace / "src" / "retry_backoff.py"
    reusable_py.write_text(
        '"""带抖动与熔断阈值的通用指数退避重试工具模块。\n\n'
        "适用于所有 HTTPX / FastAPI / 第三方云端接口的弹性调用场景，可直接跨项目复用。\n"
        '"""\n\n'
        "from __future__ import annotations\n\n"
        "from dataclasses import dataclass\n"
        "from typing import Callable, TypeVar\n\n"
        'T = TypeVar("T")\n\n\n'
        "@dataclass(frozen=True)\n"
        "class RetryPolicy:\n"
        '    """可复用的指数退避策略配置。"""\n\n'
        "    max_attempts: int = 4\n"
        "    base_delay_seconds: float = 0.5\n"
        "    max_delay_seconds: float = 30.0\n\n"
        "    def compute_delay(self, attempt: int) -> float:\n"
        '        """按尝试次数计算有界指数退避时长（秒）。"""\n'
        "        exponent = max(0, attempt)\n"
        "        return min(self.max_delay_seconds, self.base_delay_seconds * (2 ** exponent))\n\n\n"
        "def execute_with_retry(\n"
        "    operation: Callable[[], T],\n"
        "    *,\n"
        "    policy: RetryPolicy | None = None,\n"
        "    on_error: Callable[[int, Exception], None] | None = None,\n"
        ") -> T:\n"
        '    """执行带异常回调与退避上限的可复用重试封装。"""\n'
        "    cfg = policy or RetryPolicy()\n"
        "    last_err: Exception | None = None\n"
        "    for attempt in range(cfg.max_attempts):\n"
        "        try:\n"
        "            return operation()\n"
        "        except Exception as exc:\n"
        "            last_err = exc\n"
        "            if on_error is not None:\n"
        "                on_error(attempt, exc)\n"
        "    assert last_err is not None\n"
        "    raise last_err\n",
        encoding="utf-8",
    )
    guide_md = workspace / "README.md"
    guide_md.write_text(
        "# Alpha 架构设计说明\n记录跨服务指数退避重试与熔断最佳实践。\n",
        encoding="utf-8",
    )
    env_file = workspace / ".env"
    env_file.write_text("OPENAI_API_KEY=sk-proj-" "fake1234567890abcdef\n", encoding="utf-8")
    nm_file = workspace / "node_modules" / "pkg" / "index.js"
    nm_file.write_text("module.exports = {};\n", encoding="utf-8")

    orig_py_hash = compute_file_sha256(reusable_py)
    orig_env_hash = compute_file_sha256(env_file)

    with _build_isolated_runtime(tmp_path, "e2e_primary") as rt:
        # 2. 注册受信任目录并执行只读初始扫描
        src = rt.sources.register_directory(workspace)
        scan_result = rt.scanner.scan_source(src.id, incremental=False)
        assert scan_result.candidates_created >= 2
        assert scan_result.files_excluded >= 2  # .env 与 node_modules 均被安全排除

        # 确认原始项目文件 100% 未被改动
        assert compute_file_sha256(reusable_py) == orig_py_hash
        assert compute_file_sha256(env_file) == orig_env_hash

        # 3. 候选队列 -> 7 阶段自动准入流水线 + 版本级验证隔离
        candidates = rt.candidates.list_candidates()
        candidate_paths = {Path(c.file_path).resolve() for c in candidates}
        assert reusable_py.resolve() in candidate_paths
        assert env_file.resolve() not in candidate_paths

        py_cand = next(c for c in candidates if Path(c.file_path).resolve() == reusable_py.resolve())
        proj = rt.projects.create_project(
            name="星辰分布式基础库",
            description="沉淀高复用 Python 重试与容错组件",
            tech_stack=["Python", "HTTPX"],
        )
        admit = rt.admission.process_candidate(
            py_cand.id,
            project_id=proj.id,
            validation_evidences=[
                ValidationEvidenceInput(
                    validation_type=ValidationEvidenceType.PYTHON_TEST_RESULT,
                    result=ValidationOutcome.PASSED,
                    details="pytest 边界延迟测试通过",
                )
            ],
        )
        assert admit.outcome == AdmissionOutcome.AUTO_ARCHIVED_VERIFIED
        assert admit.asset is not None
        admitted_asset = rt.assets.get_asset(admit.asset.id)
        assert admitted_asset is not None
        assert admitted_asset.validation_status == ValidationStatus.VERIFIED

        # 升级 V2 版本后，V2 必须重置为 unverified，V1 验证历史独立保留
        reusable_py_v2 = tmp_path / "retry_backoff_v2.py"
        reusable_py_v2.write_text(
            reusable_py.read_text(encoding="utf-8") + "\n# v2 jitter support\n",
            encoding="utf-8",
        )
        v2_res = rt.assets.add_version_from_file(
            admitted_asset.id,
            reusable_py_v2,
            change_description="新增随机抖动参数",
            import_mode=ImportMode.MANAGED_COPY,
        )
        assert v2_res.version.version_number == 2
        reloaded = rt.assets.get_asset(admitted_asset.id)
        assert reloaded is not None
        assert reloaded.validation_status == ValidationStatus.UNVERIFIED
        assert len(rt.versions.list_versions(admitted_asset.id)) == 2

        # 4. 双独立 MCP 客户端协作（codex 提交新资产与知识，antigravity 检索并复用）
        codex_mcp = PMOSMCPTools(rt, permission_level="candidate_submission", client_name="codex")
        agy_mcp = PMOSMCPTools(rt, permission_level="read", client_name="antigravity")

        submitted = codex_mcp.register_asset(
            name="星辰主题角色立绘色板规范.md",
            content="# 视觉规范\n主色调：银白与冰蓝渐变，适用于国风角色海报。\n",
            project_id=proj.id,
            asset_type="ai_prompt",
            description="国风星辰主题视觉设定提示词与配色规范",
            reusability_score=92.0,
            tags=["星辰主题", "视觉规范"],
        )
        assert submitted["asset"]["validation_status"] == "candidate"

        kn = codex_mcp.register_knowledge(
            title="退避重试防雪崩经验",
            content="所有重试必须引入上限退避与抖动，避免惊群效应。",
            source_project_id=proj.id,
        )
        assert kn["title"] == "退避重试防雪崩经验"
        assert kn["validation_status"] == "unverified"

        mcp_hits = agy_mcp.search_assets(query="星辰主题")
        assert mcp_hits["total_count"] >= 1
        assert any("星辰主题" in item["asset_name"] for item in mcp_hits["items"])

        # 5. 本地受控 REST API 鉴权验证与健康诊断导出
        api_token = LocalAPIAuthManager(rt.credentials).get_active_token(auto_generate=True)
        assert api_token is not None
        app = create_app(rt, require_auth=True)
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {api_token}"}

        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/projects").status_code == 401
        assert client.get("/api/v1/projects", headers=headers).json()["total_count"] == 1

        diag_resp = client.get("/api/v1/system/diagnostics", headers=headers)
        assert diag_resp.status_code == 200
        diag_json = diag_resp.json()
        assert diag_json["db_integrity"] == "ok"
        assert len(diag_json["first_run_checklist"]) == 12

        exp_resp = client.post("/api/v1/system/diagnostics/export", headers=headers)
        assert exp_resp.status_code == 200
        exported_diag = Path(exp_resp.json()["exported_path"])
        assert exported_diag.is_file()

        # 6. 桌面端 ServiceBridge 视图快照验证（零直写 DB）
        bridge = DesktopServiceBridge(rt)
        dash = bridge.get_dashboard_snapshot()
        assert dash.project_count == 1
        assert dash.asset_count == 2
        assert dash.knowledge_count == 1

        # 7. Notion Mock 六库云端镜像同步（仅安全数据外发，本地权威不变）
        rt.credentials.set_credential("notion", "ntn_" "mock_e2e_token_1234567890abcd")
        notion_mock = _InMemoryNotionMock()
        mock_http = httpx.Client(transport=httpx.MockTransport(notion_mock.handler))
        try:
            mock_client = NotionAPIClient(
                rt.credentials, config=rt.config.settings.notion, http_client=mock_http
            )
            sync_engine = NotionSyncEngine(
                rt.db, mock_client, rt.screener, rt.audit, config=rt.config.settings.notion
            )
            created_dbs = sync_engine.setup_databases(parent_page_id="parent-e2e-root")
            assert len(created_dbs) == 6
            sync_report = sync_engine.sync_all(full_sync=True, actor="e2e_test")
            assert sync_report.synced_count >= 4
            assert sync_report.retry_queued_count == 0
            assert not sync_report.errors
        finally:
            mock_http.close()

        # 8. 3-2-1 AES-256-GCM 加密备份 + 独立密钥导出 + 深度校验
        secondary_dir = tmp_path / "disk_d_secondary"
        offsite_dir = tmp_path / "cloud_offsite_encrypted"
        offline_key = tmp_path / "usb_offline_vault" / "pmos_master.key"
        key_fp = rt.backups.crypto.export_key_to_separate_file(
            offline_key,
            forbidden_backup_dirs=[rt.config.backups_dir, secondary_dir, offsite_dir],
        )
        assert offline_key.is_file()

        backup_rec = rt.backups.create_backup(
            encrypt=True,
            secondary_dir=secondary_dir,
            offsite_dir=offsite_dir,
            verify_after_create=True,
            actor="e2e_test",
        )
        assert backup_rec.verification_status == "verified"
        assert backup_rec.key_fingerprint == key_fp
        assert Path(backup_rec.secondary_path).is_file()
        assert Path(backup_rec.offsite_path).is_file()

        # 9. 在完全空白的新机器目录中仅凭异地加密备份 + 离线密钥文件完整恢复
        restored_data = tmp_path / "restored_machine" / "data"
        restored_cfg = tmp_path / "restored_machine" / "config"
        restore_rep = rt.backups.restore_backup(
            backup_rec.offsite_path,
            restored_data,
            target_config_dir=restored_cfg,
            key_file=offline_key,
            actor="e2e_disaster_recovery",
        )
        assert restore_rep.db_integrity == "ok"
        assert restore_rep.restored_cas_files >= 2

    # 10. 启动恢复后的新运行时实例，核验全量业务数据、版本与中文检索 100% 完好
    with MemoryOSRuntime.from_root(
        PROJECT_ROOT,
        config_dir=restored_cfg,
        env={
            "PMOS_DATA_DIR": str(restored_data),
            "PMOS_LOGS_DIR": str(tmp_path / "restored_machine" / "logs"),
            "PMOS_BACKUPS_DIR": str(tmp_path / "restored_machine" / "backups"),
        },
        logger_name="pmos.m8.restored",
    ) as restored_rt:
        assert len(restored_rt.projects.list_projects()) == 1
        hits = restored_rt.search.search(SearchQuery(text="星辰主题"))
        assert hits.total_count == 1
        assert restored_rt.knowledge.list_knowledge()[0].title == "退避重试防雪崩经验"
        all_assets = restored_rt.assets.list_assets()
        assert len(all_assets) == 2
        retry_asset = next(a for a in all_assets if "retry_backoff" in a.name)
        assert len(restored_rt.versions.list_versions(retry_asset.id)) == 2


def test_security_hardening_no_secret_leak_and_attack_blocking(tmp_path: Path) -> None:
    """安全专项测试：全介质零凭据泄露扫描、路径穿越防御、回环与鉴权边界、AI 预算锁与 MCP 权限边界。"""
    test_secrets = {
        "openai": "sk-proj-" "ULTRASECRET001122334455667788",
        "gemini": "AIzaSy" "ULTRASECRETKEY998877665544332211",
        "github": "ghp_" "ULTRASECRETGITHUBTOKEN112233445566",
        "notion": "ntn_" "ULTRASECRETNOTIONTOKEN112233445566",
    }

    with _build_isolated_runtime(tmp_path, "security_audit") as rt:
        for provider, secret in test_secrets.items():
            rt.credentials.set_credential(provider, secret)
        local_token = LocalAPIAuthManager(rt.credentials).get_active_token(auto_generate=True)
        assert local_token is not None
        all_secret_values = [*test_secrets.values(), local_token]

        # 刻意触发日志记录（包含混入敏感字样的错误文本）
        rt.logger.warning(
            "模拟错误日志携带敏感字样 %s %s %s %s token=%s",
            test_secrets["openai"],
            test_secrets["gemini"],
            test_secrets["github"],
            test_secrets["notion"],
            local_token,
            extra={"api_key": test_secrets["openai"], "authorization": f"Bearer {local_token}"},
        )

        # 尝试提交包含密钥的敏感资产，验证被安全策略拦截
        sensitive_file = tmp_path / "leak_attempt.py"
        sensitive_file.write_text(
            f'API_KEY = "{test_secrets["openai"]}"\nPRIVATE_KEY = "-----BEGIN " "RSA PRIVATE KEY-----"\n',
            encoding="utf-8",
        )
        screen_res = rt.screener.screen_file(sensitive_file)
        assert screen_res.is_blocked is True
        assert screen_res.classification == SecurityClassification.SENSITIVE_EXCLUDED
        admit_blocked = rt.admission.admit_file(sensitive_file)
        assert admit_blocked.outcome == AdmissionOutcome.BLOCKED_SENSITIVE
        assert admit_blocked.asset is None

        # 尝试将显式标记为 SENSITIVE_EXCLUDED 的资产同步到 Notion，确认绝不外发
        normal_file = tmp_path / "restricted_note.md"
        normal_file.write_text("# 内部备忘\n常规业务说明。\n", encoding="utf-8")
        sens_imp = rt.assets.import_file(
            normal_file,
            security_classification=SecurityClassification.SENSITIVE_EXCLUDED,
        )
        sens_asset = sens_imp.asset
        notion_mock = _InMemoryNotionMock()
        mock_http = httpx.Client(transport=httpx.MockTransport(notion_mock.handler))
        try:
            mock_client = NotionAPIClient(
                rt.credentials, config=rt.config.settings.notion, http_client=mock_http
            )
            sync_engine = NotionSyncEngine(
                rt.db, mock_client, rt.screener, rt.audit, config=rt.config.settings.notion
            )
            sync_engine.setup_databases(parent_page_id="sec-parent")
            srep = sync_engine.sync_all(full_sync=True)
            assert srep.blocked_sensitive >= 1
            for raw_req in notion_mock.received_bodies:
                assert sens_asset.name not in raw_req
                for secret in all_secret_values:
                    assert secret not in raw_req
        finally:
            mock_http.close()

        # 导出脱敏诊断包 + 加密备份
        diag_path = rt.diagnostics.export_diagnostic_bundle(actor="security_test")
        backup_rec = rt.backups.create_backup(encrypt=True, verify_after_create=True)

        # 检查 REST API 鉴权、回环保护与响应脱敏
        with pytest.raises(SecurityPolicyError):
            validate_bind_host("0.0.0.0", allow_non_loopback=False)
        with pytest.raises(SecurityPolicyError):
            validate_bind_host("192.168.1.88", allow_non_loopback=False)

        client = TestClient(create_app(rt, require_auth=True))
        assert client.get("/api/v1/system/status").status_code == 401
        assert (
            client.get("/api/v1/system/status", headers={"Authorization": "Bearer wrong-token"}).status_code
            == 401
        )
        ok_headers = {"Authorization": f"Bearer {local_token}"}
        api_texts = [
            client.get("/api/v1/health").text,
            client.get("/api/v1/system/status", headers=ok_headers).text,
            client.get("/api/v1/system/diagnostics", headers=ok_headers).text,
        ]

        # 检查 MCP 只读越权拦截与零破坏性删除工具
        read_mcp = PMOSMCPTools(rt, permission_level="read", client_name="sec_probe")
        with pytest.raises(PermissionDeniedError):
            read_mcp.register_asset(name="unauth.py", content="x=1")
        for tool_name in TOOL_REQUIRED_PERMISSION:
            for kw in FORBIDDEN_DESTRUCTIVE_KEYWORDS:
                assert kw not in tool_name.lower()

        # 检查 AI 成本控制器严禁未授权自动提高预算且禁止静默付费回退
        assert rt.config.ai_routing.budget.allow_silent_paid_fallback is False
        with pytest.raises((ValidationError, SecurityPolicyError)):
            rt.cost_controller.update_limits(
                monthly_limit_usd=500.0,
                explicit_user_change=False,
            )

        # 检查恶意路径穿越 TAR 包被安全拒绝，绝不向目标目录外写入任何文件
        evil_tar = tmp_path / "evil_traversal.tar.gz"
        escape_marker = tmp_path / "escaped_pwned.txt"
        payload_src = tmp_path / "evil_payload.txt"
        payload_src.write_text("pwned", encoding="utf-8")
        with tarfile.open(evil_tar, "w:gz") as tf:
            tf.add(payload_src, arcname="../../escaped_pwned.txt")

        verify_evil = rt.backups.verify_backup(evil_tar)
        assert verify_evil.valid is False
        assert not escape_marker.exists()
        with pytest.raises((IntegrityError, ValidationError)):
            rt.backups.restore_backup(evil_tar, tmp_path / "restore_evil_target")
        assert not escape_marker.exists()

        # ---- 全介质明文凭据零泄露扫描 ----
        # 1) 诊断包 + 备份清单 + 日志文件 + REST API 响应
        texts_to_scan: list[tuple[str, str]] = [
            ("diagnostics_bundle", diag_path.read_text(encoding="utf-8")),
            ("backup_manifest", Path(backup_rec.manifest_path).read_text(encoding="utf-8")),
            *[(f"api_resp_{i}", t) for i, t in enumerate(api_texts)],
        ]
        for log_file in rt.config.logs_dir.glob("*.jsonl*"):
            if log_file.is_file():
                texts_to_scan.append((log_file.name, log_file.read_text(encoding="utf-8", errors="replace")))

        # 确认诊断包内结构化非敏感字段未被过度脱敏误伤，且所有明文凭据 100% 不存在
        diag_parsed = json.loads(diag_path.read_text(encoding="utf-8"))
        assert isinstance(diag_parsed["health_report"]["credentials_status"], dict)
        assert isinstance(diag_parsed["health_report"]["ai_budget"]["per_task_max_tokens"], int)

        for source_label, content in texts_to_scan:
            for secret in all_secret_values:
                assert secret not in content, f"在 {source_label} 中检测到明文凭据泄露！"

        # 2) 全量扫描 SQLite 数据库原始字节（确认无任何凭据明文写入表或 FTS 索引）
        db_bytes = rt.config.db_path.read_bytes()
        for secret in all_secret_values:
            assert secret.encode("utf-8") not in db_bytes, "在 SQLite 数据库中检测到明文凭据！"


def test_performance_benchmark_batch_index_and_search(tmp_path: Path) -> None:
    """性能基准测试：批量构建 500 条跨项目中英混合资产并验证高频检索引擎响应延迟。"""
    asset_count = 500
    src_dir = tmp_path / "perf_corpus"
    src_dir.mkdir()

    with _build_isolated_runtime(tmp_path, "perf_bench") as rt:
        projects = [
            rt.projects.create_project(
                name=f"性能测试专题_{i:02d}",
                description=f"第 {i} 号多模态工程与视觉素材仓库",
                tech_stack=["Python", "PySide6", "SQLite"],
            )
            for i in range(10)
        ]

        t0 = time.perf_counter()
        for idx in range(asset_count):
            fpath = src_dir / f"module_{idx:04d}.py"
            keyword_cn = "星辰主题海报" if idx % 50 == 0 else "自动化数据流水线"
            keyword_en = "RetryCircuitBreaker" if idx % 40 == 0 else "BatchWorkerHelper"
            fpath.write_text(f"# {keyword_cn} {keyword_en} #{idx}\nVALUE = {idx}\n", encoding="utf-8")
            rt.assets.import_file(
                fpath,
                project_id=projects[idx % len(projects)].id,
                name=f"{keyword_cn}_组件_{idx:04d}.py",
                asset_type=AssetType.REUSABLE_COMPONENT,
                description=f"用于 {keyword_cn} 与 {keyword_en} 的标准可复用组件 {idx}",
                tags=["高复用" if idx % 5 == 0 else "常规", f"批次{idx % 10}"],
                import_mode=ImportMode.REFERENCE,
                reusability_score=85.0 if idx % 5 == 0 else 60.0,
            )
        ingest_elapsed = time.perf_counter() - t0

        # 验证 30 次混合查询（中文无空格 4+ 字词组、英文 FTS5 词条、标签组合过滤）响应延迟
        queries = [
            SearchQuery(text="星辰主题海报", limit=20),
            SearchQuery(text="RetryCircuitBreaker", limit=20),
            SearchQuery(text="数据流水线", tags=["高复用"], limit=20),
            SearchQuery(project_name="性能测试专题_03", limit=50),
            SearchQuery(filename="module_0250", limit=10),
        ]
        latencies_ms: list[float] = []
        for round_idx in range(6):
            for q in queries:
                qs = time.perf_counter()
                res = rt.search.search(q)
                latencies_ms.append((time.perf_counter() - qs) * 1000.0)
                assert res.total_count >= 1
                if round_idx == 0 and q.text == "星辰主题海报":
                    assert res.total_count == asset_count // 50
                if round_idx == 0 and q.text == "RetryCircuitBreaker":
                    assert res.total_count == (asset_count + 39) // 40

        avg_ms = sum(latencies_ms) / len(latencies_ms)
        max_ms = max(latencies_ms)
        # 500 条文件哈希+事务+FTS5同步批量建库应在合理时间内完成，单次检索平均 < 100ms
        assert ingest_elapsed < 60.0, f"500 条资产入库耗时过高: {ingest_elapsed:.2f}s"
        assert avg_ms < 100.0, f"平均检索延迟超标: avg={avg_ms:.2f}ms, max={max_ms:.2f}ms"


def test_fresh_install_migration_idempotency_and_cli_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """验收测试：模拟全新空环境安装初始化（pmos-init）、迁移幂等性与 pmos-doctor 诊断导出。"""
    fresh_data = tmp_path / "fresh_env" / "data"
    fresh_logs = tmp_path / "fresh_env" / "logs"
    fresh_backups = tmp_path / "fresh_env" / "backups"
    diag_out = tmp_path / "fresh_env" / "exported_diag.json"

    monkeypatch.setenv("PMOS_PROJECT_ROOT", str(PROJECT_ROOT))
    monkeypatch.setenv("PMOS_DATA_DIR", str(fresh_data))
    monkeypatch.setenv("PMOS_LOGS_DIR", str(fresh_logs))
    monkeypatch.setenv("PMOS_BACKUPS_DIR", str(fresh_backups))

    # 1. 首次全新初始化
    rc1 = init_main([])
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["version"] == __version__
    assert [m["version"] for m in out1["applied_migrations"]] == [
        "001",
        "002",
        "003",
        "004",
        "005",
        "006",
        "007",
        "008",
        "009",
        "010",
        "011",
        "012",
        "013",
        "014",
        "015",
        "016",
        "017",
    ]
    assert out1["pragmas"]["journal_mode"].lower() == "wal"
    assert int(out1["pragmas"]["foreign_keys"]) == 1

    # 2. 再次执行初始化验证 100% 幂等
    rc2 = init_main([])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert [m["version"] for m in out2["applied_migrations"]] == [
        "001",
        "002",
        "003",
        "004",
        "005",
        "006",
        "007",
        "008",
        "009",
        "010",
        "011",
        "012",
        "013",
        "014",
        "015",
        "016",
        "017",
    ]

    # 3. 执行 pmos-doctor --json --export 验证健康报告与脱敏导出
    rc3 = doctor_main(["--json", "--export", "--output", str(diag_out)])
    assert rc3 == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["db_integrity"] == "ok"
    assert doc["security_posture"]["local_llm_enabled"] is False
    assert len(doc["first_run_checklist"]) == 12
    assert diag_out.is_file()
    exported_payload = json.loads(diag_out.read_text(encoding="utf-8"))
    assert exported_payload["health_report"]["version"] == __version__
