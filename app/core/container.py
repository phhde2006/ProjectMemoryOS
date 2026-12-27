"""Project Memory OS 运行时装配容器（Application Container）。

集中装配配置、日志、数据库、迁移引擎、内容寻址仓库与核心业务服务，
确保启动幂等、关闭彻底（释放 Windows 文件锁），便于重启持久化验证与后续接入 API / MCP / UI。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from app.ai_gateway.cost_control import CostController, TokenTracker
from app.ai_gateway.gateway import AIGateway
from app.ai_gateway.gemini_provider import GeminiProvider
from app.ai_gateway.openai_provider import OpenAIProvider
from app.ai_gateway.retry import RetryManager
from app.ai_gateway.router import ModelRouter, ProviderRegistry
from app.automation.scheduler import AutomationManager
from app.backup import optional_channels as channels
from app.backup.manager import BackupManager
from app.classification.evaluator import AssetValueEvaluator
from app.classification.knowledge_manager import KnowledgeManager
from app.classification.pipeline import AssetAdmissionPipeline
from app.classification.validation_manager import ValidationManager
from app.core.asset_manager import AssetManager
from app.core.audit import AuditManager
from app.core.config import AppConfig, ConfigManager
from app.core.diagnostics import DiagnosticService
from app.core.job_manager import (
    BackgroundJobManager,
    JobCancelledError,
    JobContext,
    JobType,
    NonRetryableJobError,
)
from app.core.logging_config import close_logger_handlers, configure_logging
from app.core.models import SourceType
from app.core.project_manager import ProjectManager
from app.core.version_manager import VersionManager
from app.discovery.candidate_queue import CandidateQueue
from app.discovery.exclusions import ExclusionEngine
from app.discovery.monitor import FileMonitorService
from app.discovery.scanner import LocalDirectoryScanner
from app.discovery.source_manager import SourceRegistryManager
from app.discovery.visual_curator import VisualAssetCurator
from app.github.client import GitHubDiscoveryService
from app.graph.knowledge_graph import KnowledgeGraphEngine
from app.ingestion.project_importer import HistoricalProjectImporter
from app.memory.memory_manager import MemoryManager
from app.memory.people_manager import PeopleManager
from app.memory.reviews import ReviewService
from app.notion.client import NotionAPIClient, NotionAuthError
from app.notion.sync_engine import NotionSyncEngine
from app.retrieval.search_engine import SearchEngine
from app.security.credentials import CredentialManager
from app.security.screening import SensitiveContentScreener
from app.storage.cas import ContentAddressedStorage
from app.storage.database import DatabaseManager
from app.storage.migrations import AppliedMigration, MigrationRunner
from app.vault.vault_manager import VaultManager
from app.wiki.engine import LLMWikiEngine


class MemoryOSRuntime:
    """Milestone 1 核心服务装配与生命周期管理入口。"""

    def __init__(
        self,
        config: AppConfig,
        *,
        auto_migrate: bool = True,
        start_jobs: bool = False,
        logger_name: str = "pmos",
    ) -> None:
        self.config = config
        self.config.ensure_runtime_directories()

        self.logger: logging.Logger = configure_logging(self.config, logger_name=logger_name)
        self.db = DatabaseManager(
            self.config.db_path,
            wal_mode=self.config.settings.database.wal_mode,
            foreign_keys=self.config.settings.database.foreign_keys,
            busy_timeout_ms=self.config.settings.database.busy_timeout_ms,
            synchronous=self.config.settings.database.synchronous,
            logger=self.logger.getChild("database"),
        )
        self.migrations = MigrationRunner(
            self.db,
            self.config.migrations_dir,
            logger=self.logger.getChild("migrations"),
        )
        self.applied_migrations: list[AppliedMigration] = []
        if auto_migrate:
            self.applied_migrations = self.migrations.apply_pending()

        self.cas = ContentAddressedStorage(
            self.config.cas_dir,
            chunk_size=self.config.settings.storage.hash_chunk_size_bytes,
        )
        self.audit = AuditManager(self.db, logger=self.logger.getChild("audit"))
        self.projects = ProjectManager(
            self.db,
            self.audit,
            logger=self.logger.getChild("projects"),
        )
        self.versions = VersionManager(
            self.db,
            self.cas,
            logger=self.logger.getChild("versions"),
        )
        self.assets = AssetManager(
            self.config,
            self.db,
            self.cas,
            self.versions,
            self.audit,
            logger=self.logger.getChild("assets"),
        )
        self.search = SearchEngine(self.db, logger=self.logger.getChild("retrieval"))

        # Milestone 2: 发现、排除规则、目录注册、扫描、实时监控与 GitHub 选择性分析
        self.exclusions = ExclusionEngine(self.config.exclusions)
        self.sources = SourceRegistryManager(
            self.db, self.audit, logger=self.logger.getChild("sources")
        )
        self.candidates = CandidateQueue(self.db)
        self.scanner = LocalDirectoryScanner(
            self.config,
            self.db,
            self.sources,
            self.exclusions,
            self.candidates,
            self.audit,
            logger=self.logger.getChild("scanner"),
        )
        self.monitor = FileMonitorService(
            self.config,
            self.db,
            self.sources,
            self.exclusions,
            self.candidates,
            logger=self.logger.getChild("monitor"),
        )
        # Milestone 3: 安全凭据隔离、敏感内容筛查与统一 AI Provider 网关
        self.credentials = CredentialManager(
            vault_path=self.config.data_dir / "security" / "credentials.dpapi.json"
        )
        self.github = GitHubDiscoveryService(
            self.db,
            self.sources,
            self.audit,
            credentials=self.credentials,
            logger=self.logger.getChild("github"),
        )
        self.curator = VisualAssetCurator(
            projects=self.projects,
            assets=self.assets,
            logger=self.logger.getChild("curator"),
        )
        self.screener = SensitiveContentScreener(self.exclusions)
        self.ai_registry = ProviderRegistry()
        openai_cfg = self.config.ai_routing.providers.get("openai")
        gemini_cfg = self.config.ai_routing.providers.get("gemini")
        self.ai_registry.register(
            OpenAIProvider(
                self.credentials,
                model=(openai_cfg.default_model if openai_cfg and openai_cfg.default_model else "gpt-4.1-mini"),
                embedding_model=(
                    openai_cfg.embedding_model if openai_cfg and openai_cfg.embedding_model else "text-embedding-3-small"
                ),
            )
        )
        self.ai_registry.register(
            GeminiProvider(
                self.credentials,
                model=(gemini_cfg.default_model if gemini_cfg and gemini_cfg.default_model else "gemini-2.5-flash"),
                embedding_model=(
                    gemini_cfg.embedding_model if gemini_cfg and gemini_cfg.embedding_model else "text-embedding-004"
                ),
            )
        )
        self.ai_router = ModelRouter(self.config.ai_routing, self.ai_registry)
        self.token_tracker = TokenTracker(self.db)
        self.cost_controller = CostController(
            self.config.ai_routing.budget,
            self.token_tracker,
            logger=self.logger.getChild("cost"),
        )
        self.retry_manager = RetryManager(logger=self.logger.getChild("ai_retry"))
        self.ai_gateway = AIGateway(
            self.db,
            self.ai_registry,
            self.ai_router,
            self.token_tracker,
            self.cost_controller,
            self.retry_manager,
            self.screener,
            self.audit,
            logger=self.logger.getChild("ai_gateway"),
        )

        # Milestone 4: 6 维价值评估、版本级验证证据、知识库与自动归档准入流水线
        self.evaluator = AssetValueEvaluator()
        self.validations = ValidationManager(
            self.db,
            self.audit,
            logger=self.logger.getChild("validation"),
        )
        self.knowledge = KnowledgeManager(
            self.db,
            self.audit,
            logger=self.logger.getChild("knowledge"),
        )
        self.admission = AssetAdmissionPipeline(
            self.config,
            self.screener,
            self.evaluator,
            self.assets,
            self.validations,
            self.candidates,
            self.audit,
            logger=self.logger.getChild("admission"),
        )

        # Milestone 5: 持久化后台任务队列管理器与内置处理器注册
        # Milestone 7: Notion 六库云端镜像同步与 3-2-1 加密备份恢复引擎
        self.notion_client = NotionAPIClient(
            self.credentials,
            config=self.config.settings.notion,
            logger=self.logger.getChild("notion.client"),
        )
        self.notion_sync = NotionSyncEngine(
            self.db,
            self.notion_client,
            self.screener,
            self.audit,
            config=self.config.settings.notion,
            logger=self.logger.getChild("notion.sync"),
        )
        self.backups = BackupManager(
            self.config,
            self.db,
            self.credentials,
            self.audit,
            logger=self.logger.getChild("backup"),
        )

        self.jobs = BackgroundJobManager(
            self.db,
            self.audit,
            config=self.config.settings.jobs,
            logger=self.logger.getChild("jobs"),
        )

        # v2.0 Personal Memory OS 核心层：知识图谱、个人长期记忆、复盘、Obsidian Vault、LLM Wiki 与自动化
        self.graph = KnowledgeGraphEngine(self.db)
        self.memories = MemoryManager(
            self.db,
            self.audit,
            self.screener,
            require_confirmation_for_user_stated=self.config.settings.memory.require_confirmation_for_user_stated_edits,
            logger=self.logger.getChild("memory"),
        )
        self.people = PeopleManager(
            self.db,
            self.audit,
            self.screener,
            logger=self.logger.getChild("people"),
        )
        self.reviews = ReviewService(
            self.db,
            self.audit,
            logger=self.logger.getChild("reviews"),
        )
        self.project_importer = HistoricalProjectImporter(
            self.projects,
            self.exclusions,
            self.screener,
        )
        self.vault = VaultManager(
            self.config.vault_dir,
            self.db,
            self.knowledge,
            self.memories,
            self.projects,
            self.graph,
            self.audit,
            people=self.people,
            logger=self.logger.getChild("vault"),
            screener=self.screener,
        )
        self.memories.check_mirror_proposal = self.vault.versions.approval_current
        self.wiki = LLMWikiEngine(
            self.db,
            self.ai_gateway,
            self.knowledge,
            self.memories,
            self.vault,
            self.screener,
            self.project_importer,
            self.audit,
            logger=self.logger.getChild("wiki"),
        )
        self.automation = AutomationManager(
            self.config.settings.automation,
            self.db,
            self.wiki,
            self.vault,
            self.reviews,
            self.jobs,
            self.credentials,
            self.audit,
            logger=self.logger.getChild("automation"),
            drive_runtime=self,
        )

        self._register_default_job_handlers()
        self.diagnostics = DiagnosticService(self)
        if start_jobs:
            self.jobs.start()
        self._closed = False

        self.logger.info(
            "Project Memory OS 运行时启动完成",
            extra={
                "db_path": str(self.config.db_path),
                "cas_dir": str(self.config.cas_dir),
                "newly_applied_migrations": [m.version for m in self.applied_migrations],
            },
        )

    def _register_default_job_handlers(self) -> None:
        """为规范后台任务类型绑定本地真实执行处理器。"""

        def _handle_directory_scan(
            payload: dict[str, Any], ctx: JobContext, *, incremental: bool
        ) -> dict[str, Any]:
            source_id = payload.get("source_id")
            actor = str(payload.get("actor", "job_worker"))
            runs: list[dict[str, Any]] = []

            if source_id:
                target_sources = [self.sources.get_source(str(source_id))]
                if target_sources[0] is None:
                    raise NonRetryableJobError(f"数据源不存在: {source_id}")
            else:
                target_sources = [
                    s
                    for s in self.sources.list_sources(enabled_only=True)
                    if s.source_type == SourceType.LOCAL_DIRECTORY
                ]

            if not target_sources:
                ctx.report_progress(1.0, "暂无可扫描的已启用本地目录数据源")
                return {"runs": [], "total_candidates": 0}

            total_sources = len(target_sources)
            total_candidates = 0
            for idx, src in enumerate(target_sources):
                assert src is not None
                ctx.raise_if_cancelled()
                ctx.report_progress(
                    idx / total_sources,
                    f"正在扫描目录 ({idx + 1}/{total_sources}): {src.source_location}",
                )
                run = self.scanner.scan_source(
                    src.id,
                    incremental=incremental,
                    actor=actor,
                )
                runs.append(run.model_dump())
                total_candidates += run.candidates_created

            ctx.report_progress(1.0, f"扫描完成，共发现 {total_candidates} 条候选变更")
            return {"runs": runs, "total_candidates": total_candidates}

        def _handle_asset_classification(
            payload: dict[str, Any], ctx: JobContext
        ) -> dict[str, Any]:
            from app.discovery.candidate_queue import CandidateStatus

            actor = str(payload.get("actor", "job_worker"))
            limit = int(payload.get("limit", 50))
            project_id = payload.get("project_id")
            candidate_ids = payload.get("candidate_ids")
            if candidate_ids:
                ids_to_process = [str(cid) for cid in candidate_ids]
            else:
                pending = self.candidates.list_candidates(
                    status=CandidateStatus.PENDING, limit=limit
                )
                ids_to_process = [c.id for c in pending]

            processed: list[dict[str, Any]] = []
            total = max(len(ids_to_process), 1)
            for idx, cid in enumerate(ids_to_process):
                ctx.raise_if_cancelled()
                ctx.report_progress(idx / total, f"正在评估候选资产 ({idx + 1}/{len(ids_to_process)})")
                res = self.admission.process_candidate(
                    cid, project_id=project_id, actor=actor
                )
                processed.append(
                    {
                        "candidate_id": cid,
                        "outcome": res.outcome.value,
                        "asset_id": res.asset.id if res.asset else None,
                    }
                )
            ctx.report_progress(1.0, f"共处理 {len(processed)} 条候选资产")
            return {"processed_count": len(processed), "items": processed}

        def _handle_integrity_verification(
            payload: dict[str, Any], ctx: JobContext
        ) -> dict[str, Any]:
            ctx.report_progress(0.1, "开始检查资产路径与内容完整性")
            target_asset_id = payload.get("asset_id")
            reports = self.assets.check_source_paths(
                asset_id=str(target_asset_id) if target_asset_id else None
            )
            broken = [r.model_dump() for r in reports if r.is_broken]
            drifted = [r.model_dump() for r in reports if r.hash_matches_current is False]
            ctx.report_progress(1.0, f"完整性检查完成，共核验 {len(reports)} 条资产")
            return {
                "total_checked": len(reports),
                "broken_count": len(broken),
                "drifted_count": len(drifted),
                "broken_assets": broken[:50],
                "drifted_assets": drifted[:50],
            }

        def _handle_notion_sync(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
            channels.check_job(self, channels.NOTION, payload, ctx)
            optional = payload.get("rule_id") == channels.NOTION
            plan_id = payload.get("desktop_plan_id")
            if not self.credentials.has_credential("notion"):
                msg = "Blocked by external authorization: 尚未在 DPAPI 凭据库配置 notion 凭据，无法执行 Notion 云端同步"
                self.automation.mark_notion_unavailable(plan_id, "skipped_no_token", msg)
                raise NonRetryableJobError(msg)
            if payload.get("resolution"):
                self.notion_sync.resolve_conflict(**payload,actor="desktop_ui")
                return {"resolved": True}
            if payload.get("pull_only"):
                return self.notion_sync.pull_remote_changes(actor="desktop_ui").model_dump()
            ctx.report_progress(0.15, "开始执行 Notion 六库云端镜像同步")
            if optional:
                channels.check_job(self, channels.NOTION, payload, ctx)
                if not channels.notion_databases_ready(self):
                    msg = "Notion 六库登记不完整，请先在设置中完成初始化"
                    self.automation.mark_notion_unavailable(plan_id, "error", msg)
                    raise NonRetryableJobError(msg)
            try:
                if payload.get("retry_failed_only"):
                    report = self.notion_sync.retry_failed_syncs(
                        force_local_authoritative=bool(payload.get("force_local_authoritative", False)),
                        actor=str(payload.get("actor", "job_worker")),
                    )
                else:
                    report = self.notion_sync.sync_all(
                        full_sync=bool(payload.get("full_sync", False)),
                        force_local_authoritative=bool(payload.get("force_local_authoritative", False)),
                        parent_page_id=payload.get("parent_page_id"),
                        actor=str(payload.get("actor", "job_worker")),
                        **({"create_missing": False} if optional else {}),
                    )
            except JobCancelledError:
                raise
            except NotionAuthError as exc:
                msg = "请检查 Notion 凭据、页面授权与六库登记" if optional else str(exc)
                self.automation.mark_notion_unavailable(plan_id, "error", msg)
                raise NonRetryableJobError(msg) from None
            except Exception as exc:
                if optional:
                    msg = "Notion 同步未完成，请检查连接和配置"
                    self.automation.mark_rule_outcome(channels.NOTION, "error", msg)
                    raise NonRetryableJobError(msg) from None
                self.automation.mark_rule_outcome("rule-notion-sync", "error", str(exc))
                raise
            status_tag = "warn_conflict" if report.conflict_count > 0 else "ok"
            err_note = f"存在 {report.conflict_count} 条冲突待裁决" if report.conflict_count > 0 else ""
            self.automation.mark_rule_outcome("rule-notion-sync", status_tag, err_note)
            ctx.report_progress(
                1.0,
                f"Notion 同步完成：已同步 {report.synced_count}，跳过 {report.skipped_unchanged}，冲突 {report.conflict_count}",
            )
            return report.model_dump()

        def _handle_backup(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
            from app.backup.drive_workflow import run_drive_backup
            if payload.get("destination") == "google_drive":
                return run_drive_backup(self, payload, ctx)
            channels.check_job(self, channels.LOCAL, payload, ctx)
            if payload.get("verify_only"):
                row = self.db.query_one("SELECT backup_path FROM backup_records WHERE id=? AND encrypted=1",
                                        (payload["verify_only"],))
                if not row:
                    raise NonRetryableJobError("找不到加密备份")
                rep = self.backups.verify_backup(Path(row["backup_path"]))
                self.db.write_transaction(lambda conn: conn.execute(
                    "UPDATE backup_records SET verification_status=?, verified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                    ("verified" if rep.valid else "failed", payload["verify_only"])))
                if not rep.valid:
                    raise NonRetryableJobError("备份没有通过校验")
                return {"verified":True}
            local = channels.is_local_backup(payload)
            # 经典版另有单次明确选择目标目录的入口，也只写这一个主目录。
            primary = local or payload.get("actor") == "desktop_ui"
            ctx.report_progress(0.2, "正在创建并校验本机加密归档" if primary else "正在执行 SQLite 一致性在线热备与 3-2-1 加密归档")
            if payload.get("automatic"):
                channels.check_job(self, channels.LOCAL, payload, ctx)
            try:
                rec = self.backups.create_backup(
                    target_dir=None if local else payload.get("target_dir"),
                    encrypt=True if primary else payload.get("encrypt"),
                    include_cas=payload.get("include_cas"),
                    include_configs=False if primary else payload.get("include_configs"),
                    include_inbox=payload.get("include_inbox"),
                    expected_private_identity=payload.get("include_private_identity", False) if local else None,
                    secondary_dir=None if primary else payload.get("secondary_dir"),
                    offsite_dir=None if primary else payload.get("offsite_dir"),
                    primary_only=primary,
                    verify_after_create=primary or bool(payload.get("verify_after_create", True)),
                    actor=str(payload.get("actor", "job_worker")),
                )
                if (rec.verification_status == "failed" or
                        (primary and (not rec.encrypted or rec.status != "completed" or rec.verification_status != "verified"))):
                    raise NonRetryableJobError("生成的恢复点没有通过校验")
            except Exception as exc:
                self.automation.mark_rule_outcome("rule-encrypted-backup", "error", str(exc))
                raise
            self.automation.mark_rule_outcome("rule-encrypted-backup", "ok", "")
            ctx.report_progress(
                1.0,
                f"加密备份与完整性核验完成 ({rec.verification_status}): {Path(rec.backup_path).name}",
            )
            return rec.model_dump()

        self.jobs.register_handler(
            JobType.INITIAL_DIRECTORY_SCAN,
            lambda payload, ctx: _handle_directory_scan(payload, ctx, incremental=False),
        )
        self.jobs.register_handler(
            JobType.INCREMENTAL_SCAN,
            lambda payload, ctx: _handle_directory_scan(payload, ctx, incremental=True),
        )
        self.jobs.register_handler(
            JobType.ASSET_CLASSIFICATION,
            _handle_asset_classification,
        )
        self.jobs.register_handler(
            JobType.INTEGRITY_VERIFICATION,
            _handle_integrity_verification,
        )
        self.jobs.register_handler(
            JobType.NOTION_SYNC,
            _handle_notion_sync,
        )
        def _handle_inbox_process(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
            ctx.report_progress(0.2, "正在扫描 Obsidian 00-Inbox/ 并执行 LLM Wiki 自动整理")
            res = self.wiki.process_inbox(
                use_ai=bool(payload.get("use_ai", True)),
                preferred_provider=payload.get("preferred_provider"),
                actor=str(payload.get("actor", "job_worker")),
            )
            ctx.report_progress(1.0, f"Inbox 整理完成：处理 {res['processed_count']} 份，失败 {res['failed_count']} 份")
            return res

        def _handle_vault_sync(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
            channels.check_job(self, channels.VAULT, payload, ctx)
            if "sync_id" in payload:
                ctx.report_progress(0.3, "正在重新核对本机与 Obsidian 对照")
                result = self.vault.versions.resolve(**payload)
                ctx.report_progress(
                    1.0, "已提交本人审批" if result["decision"] == "request_approval" else "已处理这份镜像"
                )
                return result
            ctx.report_progress(0.3, "正在执行 SQLite <-> Obsidian Vault 双向同步")
            try:
                if payload.get("automatic"):
                    channels.check_job(self, channels.VAULT, payload, ctx)
                imp = self.vault.sync_from_vault(actor=str(payload.get("actor", "obsidian_sync")))
                if payload.get("automatic"):
                    channels.check_job(self, channels.VAULT, payload, ctx)
                exp = self.vault.sync_all_to_vault()
            except JobCancelledError:
                raise
            except Exception as exc:
                self.automation.mark_rule_outcome("rule-vault-sync", "error", str(exc))
                raise
            conflicts = len(set(imp.conflict_paths) | set(exp.conflict_paths))
            self.automation.mark_rule_outcome("rule-vault-sync", "warn_conflict" if conflicts else "ok", "")
            ctx.report_progress(1.0, "Obsidian Vault 同步与主页刷新完成")
            return {
                "imported_from_vault": imp.imported_from_vault,
                "conflicts_detected": conflicts,
                "exported_knowledge": exp.exported_knowledge,
                "exported_memories": exp.exported_memories,
                "exported_projects": exp.exported_projects,
                "exported_people": exp.exported_people,
            }

        def _handle_periodic_review(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
            rtype = str(payload.get("review_type", "daily"))
            ctx.report_progress(0.3, f"正在生成 {rtype} 复盘报告")
            rep = (
                self.reviews.generate_weekly_review(
                    end_date=payload.get("end_date"),
                    days=int(payload.get("days", 7)),
                    actor=str(payload.get("actor", "job_worker")),
                )
                if rtype == "weekly"
                else self.reviews.generate_daily_summary(
                    target_date=payload.get("target_date"),
                    actor=str(payload.get("actor", "job_worker")),
                )
            )
            vpath = self.vault.write_review_note(rep)
            ctx.report_progress(1.0, f"复盘报告已生成并同步至 {vpath}")
            return {**rep.model_dump(), "vault_note_path": vpath}

        def _handle_automation_tick(payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
            ctx.report_progress(0.2, "正在检查到期低风险自动化规则")
            rep = self.automation.run_due_rules(
                force_all=bool(payload.get("force_all", False)),
                actor=str(payload.get("actor", "automation")),
            )
            ctx.report_progress(1.0, f"自动化巡检完成：执行 {len(rep.executed_rules)} 条")
            return rep.model_dump()

        self.jobs.register_handler(
            JobType.BACKUP,
            _handle_backup,
        )
        from app.workbench.steps import process
        self.jobs.register_handler(JobType.WIKI_INGEST, lambda payload, ctx: process(self, payload, ctx))
        self.jobs.register_handler(
            JobType.INBOX_PROCESS,
            _handle_inbox_process,
        )
        self.jobs.register_handler(
            JobType.VAULT_SYNC,
            _handle_vault_sync,
        )
        self.jobs.register_handler(
            JobType.PERIODIC_REVIEW,
            _handle_periodic_review,
        )
        self.jobs.register_handler(
            JobType.AUTOMATION_TICK,
            _handle_automation_tick,
        )

    @classmethod
    def from_root(
        cls,
        project_root: Path | str | None = None,
        *,
        config_dir: Path | str | None = None,
        env: dict[str, str] | None = None,
        auto_migrate: bool = True,
        start_jobs: bool = False,
        logger_name: str = "pmos",
    ) -> MemoryOSRuntime:
        config = ConfigManager.load(
            project_root=project_root,
            config_dir=config_dir,
            env=env,
        )
        return cls(
            config,
            auto_migrate=auto_migrate,
            start_jobs=start_jobs,
            logger_name=logger_name,
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.jobs.is_running:
                self.jobs.stop()
            if self.monitor.is_running:
                self.monitor.stop()
            self.logger.info("Project Memory OS 运行时正在关闭")
        finally:
            self.db.close()
            close_logger_handlers(self.logger)

    def __enter__(self) -> MemoryOSRuntime:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
