"""Project Memory OS Windows 桌面端服务桥接层（DesktopServiceBridge）。

架构红线（规范第 14 节）：
- 所有 PySide6 桌面视图必须通过本桥接层调用核心应用服务，严禁在 UI 层直接编写 SQL 或修改数据表。
- 所有凭据状态一律脱敏返回（仅 masked_preview），严禁向界面层暴露任何明文 API Key 或 Token。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai_gateway.cost_control import UsageSummary
from app.api.auth import LocalAPIAuthManager
from app.automation.scheduler import AutomationRuleRecord
from app.classification.knowledge_manager import (
    KnowledgeConflictRecord,
    KnowledgeRecord,
    KnowledgeRelationRecord,
)
from app.classification.validation_manager import (
    ValidationEvidenceType,
    ValidationOutcome,
    ValidationRecord,
)
from app.core.config import suggest_default_data_dir
from app.core.container import MemoryOSRuntime
from app.core.diagnostics import SystemHealthReport
from app.core.exceptions import EntityNotFoundError, SecurityPolicyError, ValidationError
from app.core.facets import AssetScope, compute_asset_taxonomy, parse_facet, parse_scope
from app.core.job_manager import JobRecord, JobStatus, JobType
from app.core.models import (
    Asset,
    AssetType,
    AssetVersion,
    AuditLogEntry,
    ImportMode,
    Project,
    ProjectOrigin,
    ProjectStatus,
    RelatedAssetInfo,
    SearchQuery,
    SearchResponse,
    SourceType,
    ValidationStatus,
)
from app.discovery.candidate_queue import CandidateStatus, DiscoveryCandidate
from app.discovery.source_manager import RegisteredSource
from app.github.client import GitHubRepoRecord
from app.graph.knowledge_graph import GraphSnapshot
from app.mcp.permissions import TOOL_REQUIRED_PERMISSION
from app.memory.people_manager import (
    PersonInteractionRecord,
    PersonRecord,
    PersonStatus,
    RelationshipType,
)
from app.memory.models import (
    MemoryCategory,
    MemoryExpirationStatus,
    MemoryProvenanceBundle,
    MemoryUpdateResult,
    MemoryVerificationStatus,
    PendingApprovalRecord,
    PersonalMemoryRecord,
    ReviewReportRecord,
)
from app.vault.vault_manager import VaultStatus
from app.wiki.engine import WikiIngestResult


class DashboardSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_count: int
    asset_count: int
    verified_asset_count: int
    unverified_asset_count: int
    knowledge_count: int
    pending_candidate_count: int
    active_job_count: int
    failed_job_count: int
    recent_discoveries: list[DiscoveryCandidate] = Field(default_factory=list)
    recent_assets: list[Asset] = Field(default_factory=list)
    usage: UsageSummary
    github_repo_count: int
    github_status_text: str
    notion_status_text: str
    backup_health_text: str
    last_backup_at: str | None = None
    # v2.0 认知与记忆扩展指标
    memory_count: int = 0
    open_conflict_count: int = 0
    pending_approval_count: int = 0
    graph_edge_count: int = 0
    vault_status_text: str = ""
    inbox_pending_count: int = 0
    people_count: int = 0
    interaction_count: int = 0
    notion_synced_count: int = 0
    notion_conflict_count: int = 0
    notion_configured: bool = False


class AssetDetailBundle(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset: Asset
    project: Project | None = None
    versions: list[AssetVersion] = Field(default_factory=list)
    validations: list[ValidationRecord] = Field(default_factory=list)
    related_assets: list[RelatedAssetInfo] = Field(default_factory=list)
    source_file_exists: bool = False


class AssetBrowsePage(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[Asset] = Field(default_factory=list)
    total_count: int = 0
    offset: int = 0
    limit: int = 60
    scope: str = "curated"
    scope_counts: dict[str, int] = Field(default_factory=dict)
    facet_counts: dict[str, int] = Field(default_factory=dict)
    sub_tags: list[dict[str, Any]] = Field(default_factory=list)


class ProjectDetailBundle(BaseModel):
    model_config = ConfigDict(frozen=True)

    project: Project
    assets: list[Asset] = Field(default_factory=list)
    knowledge: list[KnowledgeRecord] = Field(default_factory=list)
    github_repos: list[GitHubRepoRecord] = Field(default_factory=list)
    migration_status: str = ""


class BackupPointInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    filename: str
    full_path: str
    size_bytes: int
    modified_at: str
    integrity_status: str


class BackupOverview(BaseModel):
    model_config = ConfigDict(frozen=True)

    backup_dir: str
    last_backup_at: str | None = None
    last_backup_file: str | None = None
    verification_result: str
    restore_points: list[BackupPointInfo] = Field(default_factory=list)
    failed_jobs: list[JobRecord] = Field(default_factory=list)


class AIProviderOverview(BaseModel):
    model_config = ConfigDict(frozen=True)

    providers: list[dict[str, Any]] = Field(default_factory=list)
    task_routing: dict[str, str] = Field(default_factory=dict)
    usage: UsageSummary
    per_task_max_tokens: int
    allow_silent_paid_fallback: bool
    recent_failures: list[dict[str, Any]] = Field(default_factory=list)


class NotionSyncOverview(BaseModel):
    model_config = ConfigDict(frozen=True)

    credential_status: dict[str, Any]
    module_status: str
    total_records: int
    by_status: dict[str, int] = Field(default_factory=dict)
    last_synced_at: str | None = None
    recent_sync_jobs: list[JobRecord] = Field(default_factory=list)


class SystemSettingsSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_name: str
    version: str
    environment: str
    data_dir: str
    db_path: str
    cas_dir: str
    logs_dir: str
    backups_dir: str
    suggested_non_system_dir: str
    api_host: str
    api_port: int
    api_require_auth: bool
    api_token_status: dict[str, Any]
    applied_migrations: list[str]
    job_worker_running: bool
    file_monitor_running: bool
    audit_logs: list[AuditLogEntry] = Field(default_factory=list)


class DesktopServiceBridge:
    """桌面端与底层核心服务之间的受控统一接口。"""

    ACTOR = "desktop_ui"

    def __init__(self, runtime: MemoryOSRuntime) -> None:
        self._runtime = runtime

    @property
    def app_name(self) -> str:
        return self._runtime.config.settings.app_name

    @property
    def app_version(self) -> str:
        return self._runtime.config.settings.version

    # ------------------------------------------------------------------
    # 1. Dashboard 仪表盘
    # ------------------------------------------------------------------
    def get_dashboard_snapshot(self) -> DashboardSnapshot:
        projects = self._runtime.projects.list_projects(limit=5000)
        assets = self._runtime.assets.list_assets(limit=10000)
        verified_cnt = sum(1 for a in assets if a.validation_status == ValidationStatus.VERIFIED)
        unverified_cnt = sum(
            1
            for a in assets
            if a.validation_status in (ValidationStatus.UNVERIFIED, ValidationStatus.CANDIDATE)
        )
        knowledge_items = self._runtime.knowledge.list_knowledge(limit=5000)
        pending_candidates = self._runtime.candidates.list_candidates(
            status=CandidateStatus.PENDING, limit=50
        )
        all_jobs = self._runtime.jobs.list_jobs(limit=200)
        active_jobs = [
            j
            for j in all_jobs
            if j.status in (JobStatus.PENDING, JobStatus.RUNNING, JobStatus.RETRY_SCHEDULED)
        ]
        failed_jobs = [j for j in all_jobs if j.status == JobStatus.FAILED]
        usage = self._runtime.cost_controller.get_usage_summary()

        github_repos = self._runtime.github.list_repositories()
        gh_cred = self._runtime.credentials.has_credential("github")
        if github_repos:
            gh_text = f"已索引 {len(github_repos)} 个仓库（{'已配置 Token' if gh_cred else '公开只读/未配 Token'}）"
        else:
            gh_text = "已配置 Token，待注册仓库" if gh_cred else "未配置 GitHub Token（受外部授权待配置）"

        notion_summary = self._runtime.notion_sync.get_sync_summary()
        if not notion_summary["notion_credential_configured"]:
            notion_text = "尚未配置 Notion Token（受外部授权阻塞）"
        else:
            dbs_cnt = int(notion_summary["databases_configured"])
            by_st = notion_summary["by_status"]
            notion_text = (
                f"已配置 Token（已建库 {dbs_cnt}/6 | 已同步 {by_st.get('synced', 0)} "
                f"| 冲突 {by_st.get('conflict', 0)} | 待重试 {by_st.get('pending_retry', 0)}）"
            )

        backup_info = self.get_backup_overview(verify_latest=False)
        if backup_info.restore_points:
            backup_text = f"正常（共 {len(backup_info.restore_points)} 个本地快照）"
        else:
            backup_text = "尚未执行首次备份（建议在备份中心立即创建）"

        mems = self._runtime.memories.list_memories(include_inactive=False, limit=5000)
        conflicts = self._runtime.knowledge.list_conflicts(status="open", limit=200)
        approvals = self._runtime.memories.list_pending_approvals(status="pending", limit=200)
        graph_snap = self._runtime.graph.build_graph(
            include_projects=True, include_memories=True, include_sources=False, max_nodes=300
        )
        v_status = self._runtime.vault.get_vault_status()
        if v_status.initialized:
            vault_text = (
                f"已就绪（{v_status.total_markdown_notes} 篇笔记 | "
                f"待整理 Inbox {len(v_status.inbox_pending_files)} 份 | 冲突 {v_status.sync_conflicts}）"
            )
        else:
            vault_text = f"待初始化（路径：{v_status.vault_dir}）"

        people_stats = self._runtime.people.get_stats()
        notion_by_st = notion_summary.get("by_status") or {}

        return DashboardSnapshot(
            project_count=len(projects),
            asset_count=len(assets),
            verified_asset_count=verified_cnt,
            unverified_asset_count=unverified_cnt,
            knowledge_count=len(knowledge_items),
            pending_candidate_count=len(pending_candidates),
            active_job_count=len(active_jobs),
            failed_job_count=len(failed_jobs),
            recent_discoveries=pending_candidates[:12],
            recent_assets=assets[:12],
            usage=usage,
            github_repo_count=len(github_repos),
            github_status_text=gh_text,
            notion_status_text=notion_text,
            backup_health_text=backup_text,
            last_backup_at=backup_info.last_backup_at,
            memory_count=len(mems),
            open_conflict_count=len(conflicts),
            pending_approval_count=len(approvals),
            graph_edge_count=graph_snap.health.total_edges,
            vault_status_text=vault_text,
            inbox_pending_count=len(v_status.inbox_pending_files),
            people_count=int(people_stats.get("total_active", 0)),
            interaction_count=int(people_stats.get("total_interactions", 0)),
            notion_synced_count=int(notion_by_st.get("synced", 0)),
            notion_conflict_count=int(notion_by_st.get("conflict", 0)),
            notion_configured=bool(notion_summary.get("notion_credential_configured")),
        )

    # ------------------------------------------------------------------
    # 2. Projects 项目库
    # ------------------------------------------------------------------
    def list_projects(self, *, query: str = "", status: ProjectStatus | None = None) -> list[Project]:
        if query.strip():
            items = self._runtime.projects.search_projects(query.strip(), limit=200)
            if status is not None:
                items = [p for p in items if p.status == status]
            return items
        return self._runtime.projects.list_projects(status=status, limit=500)

    def create_project(
        self,
        *,
        name: str,
        description: str = "",
        project_type: str = "general",
        tech_stack: list[str] | None = None,
        origin: ProjectOrigin = ProjectOrigin.MANUAL,
    ) -> Project:
        return self._runtime.projects.create_project(
            name=name,
            description=description,
            project_type=project_type,
            tech_stack=tech_stack or [],
            origin=origin,
            actor=self.ACTOR,
        )

    def get_project_detail(self, project_id: str) -> ProjectDetailBundle:
        project = self._runtime.projects.get_project(project_id)
        if project is None:
            raise EntityNotFoundError(f"项目不存在: {project_id}")
        assets = self._runtime.assets.list_assets(project_id=project_id, limit=500)
        knowledge = self._runtime.knowledge.list_knowledge(source_project_id=project_id, limit=200)
        repos = [
            r for r in self._runtime.github.list_repositories() if r.local_project_id == project_id
        ]
        if assets:
            verified = sum(1 for a in assets if a.validation_status == ValidationStatus.VERIFIED)
            mig_status = f"已归档 {len(assets)} 条资产（其中 {verified} 条已验证）"
        else:
            mig_status = "尚未关联历史或新建资产"
        return ProjectDetailBundle(
            project=project,
            assets=assets,
            knowledge=knowledge,
            github_repos=repos,
            migration_status=mig_status,
        )

    # ------------------------------------------------------------------
    # 3. Asset Library 资产库
    # ------------------------------------------------------------------
    def browse_assets(
        self,
        *,
        query: str = "",
        scope: str = "curated",
        facet: str | None = None,
        asset_type: AssetType | str | None = None,
        validation_status: ValidationStatus | str | None = None,
        tag: str | None = None,
        min_reusability_score: float | None = None,
        min_user_rating: int | None = None,
        only_rated: bool = False,
        unassigned_only: bool = False,
        sort_by: str = "updated",
        limit: int = 60,
        offset: int = 0,
    ) -> AssetBrowsePage:
        parsed_type = (
            AssetType(asset_type)
            if isinstance(asset_type, str) and asset_type
            else (asset_type if isinstance(asset_type, AssetType) else None)
        )
        parsed_status = (
            ValidationStatus(validation_status)
            if isinstance(validation_status, str) and validation_status
            else (validation_status if isinstance(validation_status, ValidationStatus) else None)
        )
        parsed_scope = parse_scope(scope, default=AssetScope.CURATED)
        parsed_facet = parse_facet(facet)

        taxonomy = compute_asset_taxonomy(
            self._runtime.db,
            scope=parsed_scope,
            facet=parsed_facet,
            top_tag_limit=10,
        )

        effective_limit = max(1, min(500, int(limit)))
        effective_offset = max(0, int(offset))
        tags_filter = [tag.strip()] if tag and tag.strip() else []

        sq = SearchQuery(
            text=query.strip() or None,
            tags=tags_filter,
            asset_type=parsed_type,
            validation_status=parsed_status,
            min_reusability_score=min_reusability_score,
            min_user_rating=min_user_rating,
            only_rated=only_rated,
            scope=parsed_scope.value,
            facet=parsed_facet.value if parsed_facet else None,
            sort_by="relevance" if query.strip() and sort_by == "updated" else sort_by,
            limit=500 if unassigned_only else effective_limit,
            offset=0 if unassigned_only else effective_offset,
        )
        resp = self._runtime.search.search(sq)

        loaded: list[Asset] = []
        for item in resp.items:
            asset = self._runtime.assets.get_asset(item.asset_id)
            if asset is None:
                continue
            if unassigned_only and asset.project_id is not None:
                continue
            loaded.append(asset)

        if unassigned_only:
            total_count = len(loaded)
            loaded = loaded[effective_offset : effective_offset + effective_limit]
        else:
            total_count = resp.total_count

        return AssetBrowsePage(
            items=loaded,
            total_count=total_count,
            offset=effective_offset,
            limit=effective_limit,
            scope=parsed_scope.value,
            scope_counts=taxonomy["scope_counts"],
            facet_counts=resp.facet_counts or taxonomy["facet_counts"],
            sub_tags=resp.top_tags or taxonomy["sub_tags"],
        )

    def list_assets(
        self,
        *,
        query: str = "",
        project_id: str | None = None,
        asset_type: AssetType | str | None = None,
        validation_status: ValidationStatus | str | None = None,
        limit: int = 300,
    ) -> list[Asset]:
        parsed_type = AssetType(asset_type) if isinstance(asset_type, str) and asset_type else (
            asset_type if isinstance(asset_type, AssetType) else None
        )
        parsed_status = (
            ValidationStatus(validation_status)
            if isinstance(validation_status, str) and validation_status
            else (validation_status if isinstance(validation_status, ValidationStatus) else None)
        )
        if query.strip():
            res = self._runtime.search.search(
                SearchQuery(
                    text=query.strip(),
                    project_id=project_id,
                    asset_type=parsed_type,
                    validation_status=parsed_status,
                    limit=limit,
                )
            )
            loaded: list[Asset] = []
            for item in res.items:
                asset = self._runtime.assets.get_asset(item.asset_id)
                if asset is not None:
                    loaded.append(asset)
            return loaded
        return self._runtime.assets.list_assets(
            project_id=project_id,
            asset_type=parsed_type,
            validation_status=parsed_status,
            limit=limit,
        )

    def get_asset_detail(self, asset_id: str) -> AssetDetailBundle:
        asset = self._runtime.assets.get_asset(asset_id)
        if asset is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        project = (
            self._runtime.projects.get_project(asset.project_id)
            if asset.project_id is not None
            else None
        )
        versions = self._runtime.versions.list_versions(asset_id)
        validations = self._runtime.validations.list_for_asset(asset_id)
        related = self._runtime.assets.get_related_assets(asset_id)
        source_exists = bool(asset.source_location and Path(asset.source_location).is_file())
        return AssetDetailBundle(
            asset=asset,
            project=project,
            versions=versions,
            validations=validations,
            related_assets=related,
            source_file_exists=source_exists,
        )

    def import_asset_file(
        self,
        file_path: str,
        *,
        project_id: str | None = None,
        asset_type: AssetType = AssetType.OTHER,
        description: str = "",
        usage_instructions: str = "",
        tags: list[str] | None = None,
        import_mode: ImportMode = ImportMode.REFERENCE,
    ) -> Asset:
        target = Path(file_path).expanduser()
        screen = self._runtime.screener.screen_file(target)
        if screen.is_blocked:
            self._runtime.audit.record(
                actor=self.ACTOR,
                action="desktop.import_asset.blocked_sensitive",
                target_type="path",
                target_id=str(target),
                details={"findings": screen.findings},
            )
            raise SecurityPolicyError(
                f"检测到敏感文件或凭据特征，已阻止导入: {', '.join(screen.findings)}"
            )
        imp = self._runtime.assets.import_file(
            target,
            project_id=project_id,
            asset_type=asset_type,
            description=description,
            source_type=SourceType.MANUAL_IMPORT,
            import_mode=import_mode,
            validation_status=ValidationStatus.UNVERIFIED,
            usage_instructions=usage_instructions,
            tags=tags,
            actor=self.ACTOR,
        )
        return imp.asset

    def rate_asset(
        self,
        *,
        asset_id: str,
        user_rating: int | None = None,
        user_attitude_note: str | None = None,
        clear_rating: bool = False,
    ) -> Asset:
        if user_attitude_note and user_attitude_note.strip():
            screen = self._runtime.screener.screen_text(user_attitude_note)
            if screen.is_blocked:
                self._runtime.audit.record(
                    actor=self.ACTOR,
                    action="desktop.rate_asset.blocked_sensitive",
                    target_type="asset",
                    target_id=asset_id,
                    details={"findings": screen.findings},
                )
                raise SecurityPolicyError(
                    f"态度评语中包含敏感凭据特征，已拒绝保存: {', '.join(screen.findings)}"
                )
        return self._runtime.assets.rate_asset(
            asset_id,
            user_rating=user_rating,
            user_attitude_note=user_attitude_note,
            clear_rating=clear_rating,
            actor=self.ACTOR,
        )

    def add_asset_tags(
        self,
        *,
        asset_id: str,
        tags: list[str],
        default_category: str = "general",
    ) -> Asset:
        cleaned = [t.strip() for t in tags if t and t.strip()]
        if cleaned:
            screen = self._runtime.screener.screen_text("\n".join(cleaned))
            if screen.is_blocked:
                self._runtime.audit.record(
                    actor=self.ACTOR,
                    action="desktop.tags_add.blocked_sensitive",
                    target_type="asset",
                    target_id=asset_id,
                    details={"findings": screen.findings},
                )
                raise SecurityPolicyError(
                    f"标签中包含敏感凭据特征，已拒绝保存: {', '.join(screen.findings)}"
                )
            self._runtime.assets.add_tags(
                asset_id,
                cleaned,
                default_category=default_category,
                actor=self.ACTOR,
            )
        refreshed = self._runtime.assets.get_asset(asset_id)
        if refreshed is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        return refreshed

    def remove_asset_tags(
        self,
        *,
        asset_id: str,
        tags: list[tuple[str, str] | str],
    ) -> Asset:
        self._runtime.assets.remove_tags(asset_id, tags, actor=self.ACTOR)
        refreshed = self._runtime.assets.get_asset(asset_id)
        if refreshed is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        return refreshed

    def replace_asset_tags(
        self,
        *,
        asset_id: str,
        tags: list[str],
        default_category: str = "general",
    ) -> Asset:
        cleaned = [t.strip() for t in tags if t and t.strip()]
        if cleaned:
            screen = self._runtime.screener.screen_text("\n".join(cleaned))
            if screen.is_blocked:
                raise SecurityPolicyError(
                    f"标签中包含敏感凭据特征，已拒绝保存: {', '.join(screen.findings)}"
                )
        self._runtime.assets.set_tags(
            asset_id,
            cleaned,
            default_category=default_category,
            actor=self.ACTOR,
        )
        refreshed = self._runtime.assets.get_asset(asset_id)
        if refreshed is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        return refreshed

    def list_tag_catalog(
        self,
        *,
        category: str | None = None,
        limit: int = 120,
    ) -> list[dict[str, Any]]:
        return self._runtime.assets.list_tag_catalog(category=category, limit=limit)

    def record_validation(
        self,
        *,
        asset_id: str,
        validation_type: ValidationEvidenceType | str,
        result: ValidationOutcome | str,
        evidence_uri: str = "",
        environment: str = "Windows 11 Desktop",
        details: str = "",
    ) -> tuple[ValidationRecord, ValidationStatus]:
        latest = self._runtime.versions.get_latest_version(asset_id)
        if latest is None:
            raise EntityNotFoundError(f"资产缺少版本记录: {asset_id}")
        parsed_vtype = (
            ValidationEvidenceType(validation_type)
            if isinstance(validation_type, str)
            else validation_type
        )
        parsed_outcome = (
            ValidationOutcome(result) if isinstance(result, str) else result
        )
        return self._runtime.validations.record_validation(
            asset_version_id=latest.id,
            validation_type=parsed_vtype,
            result=parsed_outcome,
            evidence_uri=evidence_uri,
            environment=environment,
            details=details,
            actor=self.ACTOR,
        )

    def read_safe_text_preview(self, asset: Asset, *, max_bytes: int = 12288) -> str | None:
        """安全读取文本类资产片段（绝不展示包含私钥/密钥特征的敏感内容）。"""
        text_exts = {
            ".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml",
            ".sql", ".js", ".ts", ".html", ".css", ".ps1", ".sh", ".xml", ".svg",
        }
        loc = Path(asset.source_location) if asset.source_location else None
        raw_bytes: bytes | None = None
        if loc is not None and loc.is_file() and loc.suffix.lower() in text_exts:
            try:
                with loc.open("rb") as fh:
                    raw_bytes = fh.read(max_bytes)
            except OSError:
                raw_bytes = None
        elif asset.storage_location.startswith("cas://sha256/"):
            latest = self._runtime.versions.get_latest_version(asset.id)
            if latest is not None and latest.file_size <= 256 * 1024:
                try:
                    raw_bytes = self._runtime.versions.recover_version_content(latest.id)[:max_bytes]
                except Exception:  # noqa: BLE001
                    raw_bytes = None

        if raw_bytes is None:
            return None
        text = raw_bytes.decode("utf-8", errors="replace")
        screen = self._runtime.screener.screen_text(text)
        if screen.is_blocked:
            return "[安全策略保护] 检测到潜在敏感密钥或凭据特征，已屏蔽界面明文预览。"
        return text

    # ------------------------------------------------------------------
    # 4. Knowledge Base 知识库
    # ------------------------------------------------------------------
    def search_knowledge(self, query: str = "") -> list[KnowledgeRecord]:
        if query.strip():
            return self._runtime.knowledge.search_knowledge(query.strip(), limit=200)
        return self._runtime.knowledge.list_knowledge(limit=200)

    def create_knowledge(
        self,
        *,
        title: str,
        content: str,
        source_project_id: str | None = None,
        confidence: float = 0.7,
        applicable_conditions: str = "",
        limitations: str = "",
    ) -> KnowledgeRecord:
        screen = self._runtime.screener.screen_text(f"{title}\n{content}")
        if screen.is_blocked:
            raise SecurityPolicyError(f"检测到敏感凭据特征，已阻止保存知识: {', '.join(screen.findings)}")
        return self._runtime.knowledge.create_knowledge(
            title=title,
            content=content,
            source_project_id=source_project_id,
            confidence=confidence,
            validation_status=ValidationStatus.UNVERIFIED,
            applicable_conditions=applicable_conditions,
            limitations=limitations,
            ai_generated=False,
            actor=self.ACTOR,
        )

    # ------------------------------------------------------------------
    # 5. Intelligent Search 智能检索
    # ------------------------------------------------------------------
    def intelligent_search(self, query: SearchQuery) -> SearchResponse:
        return self._runtime.search.search(query)

    # ------------------------------------------------------------------
    # 6. GitHub Sources & Registered Local Sources 数据源管理
    # ------------------------------------------------------------------
    def list_registered_sources(self) -> list[RegisteredSource]:
        return self._runtime.sources.list_sources(enabled_only=False)

    def register_local_directory(self, directory: str) -> RegisteredSource:
        return self._runtime.sources.register_directory(directory, actor=self.ACTOR)

    def register_github_source(self, repo_full_name: str) -> RegisteredSource:
        return self._runtime.sources.register_github_source(repo_full_name, actor=self.ACTOR)

    def list_github_repositories(self) -> list[GitHubRepoRecord]:
        return self._runtime.github.list_repositories()

    def trigger_source_scan(self, source_id: str | None = None, *, incremental: bool = True) -> JobRecord:
        job_type = JobType.INCREMENTAL_SCAN if incremental else JobType.INITIAL_DIRECTORY_SCAN
        return self._runtime.jobs.submit_job(
            job_type,
            payload={"source_id": source_id, "actor": self.ACTOR},
            actor=self.ACTOR,
        )

    # ------------------------------------------------------------------
    # 7. Task Center 任务中心
    # ------------------------------------------------------------------
    def list_jobs(self, *, status: JobStatus | str | None = None, limit: int = 200) -> list[JobRecord]:
        parsed_status = (
            JobStatus(status)
            if isinstance(status, str) and status
            else (status if isinstance(status, JobStatus) else None)
        )
        return self._runtime.jobs.list_jobs(status=parsed_status, limit=limit)

    def retry_job(self, job_id: str) -> JobRecord:
        old = self._runtime.jobs.get_job(job_id)
        if old is None:
            raise EntityNotFoundError(f"任务不存在: {job_id}")
        return self._runtime.jobs.submit_job(
            old.job_type,
            payload=dict(old.payload),
            max_retries=old.max_retries,
            actor=self.ACTOR,
        )

    def cancel_job(self, job_id: str) -> JobRecord:
        return self._runtime.jobs.cancel_job(job_id, actor=self.ACTOR)

    # ------------------------------------------------------------------
    # 8. AI Provider Management 模型与预算管理（永不暴露明文密钥）
    # ------------------------------------------------------------------
    def get_ai_provider_overview(self) -> AIProviderOverview:
        routing = self._runtime.config.ai_routing
        providers_info: list[dict[str, Any]] = []
        for name in ("openai", "gemini"):
            cfg = routing.providers.get(name)
            cred = self._runtime.credentials.get_status(name)
            providers_info.append(
                {
                    "provider": name,
                    "enabled": bool(cfg.enabled) if cfg else False,
                    "default_model": cfg.default_model if cfg else "",
                    "embedding_model": cfg.embedding_model if cfg else "",
                    "configured": cred["configured"],
                    "credential_source": cred["source"],
                    "masked_preview": cred["masked_preview"],
                    "connection_state": (
                        "凭据已就绪（待联调）" if cred["configured"] else "未配置 API Key（受外部授权阻塞）"
                    ),
                }
            )
        failures = [f.model_dump() for f in self._runtime.ai_gateway.list_failed_analyses(limit=30)]
        return AIProviderOverview(
            providers=providers_info,
            task_routing=dict(routing.task_routing),
            usage=self._runtime.cost_controller.get_usage_summary(),
            per_task_max_tokens=routing.budget.per_task_max_tokens,
            allow_silent_paid_fallback=routing.budget.allow_silent_paid_fallback,
            recent_failures=failures,
        )

    def save_provider_credential(self, provider: str, secret: str) -> dict[str, Any]:
        """将用户显式输入的 API Key 加密写入 Windows DPAPI 凭据库，返回脱敏状态。"""
        cleaned_provider = provider.strip().lower()
        if cleaned_provider not in {"openai", "gemini", "github", "notion", "local_api"}:
            raise ValidationError(f"不支持的凭据提供商: {provider}")
        self._runtime.credentials.set_credential(cleaned_provider, secret)
        self._runtime.audit.record(
            actor=self.ACTOR,
            action="credential.updated",
            target_type="provider",
            target_id=cleaned_provider,
            details={"storage": "windows_dpapi"},
        )
        return self._runtime.credentials.get_status(cleaned_provider)

    def delete_provider_credential(self, provider: str) -> dict[str, Any]:
        cleaned_provider = provider.strip().lower()
        self._runtime.credentials.delete_credential(cleaned_provider)
        self._runtime.audit.record(
            actor=self.ACTOR,
            action="credential.deleted",
            target_type="provider",
            target_id=cleaned_provider,
            details={},
        )
        return self._runtime.credentials.get_status(cleaned_provider)

    def update_ai_budget_limits(
        self,
        *,
        daily_limit_usd: float,
        monthly_limit_usd: float,
        per_task_max_tokens: int,
    ) -> UsageSummary:
        self._runtime.cost_controller.update_limits(
            daily_limit_usd=daily_limit_usd,
            monthly_limit_usd=monthly_limit_usd,
            per_task_max_tokens=per_task_max_tokens,
            explicit_user_change=True,
        )
        self._runtime.audit.record(
            actor=self.ACTOR,
            action="ai.budget.updated",
            target_type="budget",
            target_id="global",
            details={
                "daily_limit_usd": daily_limit_usd,
                "monthly_limit_usd": monthly_limit_usd,
                "per_task_max_tokens": per_task_max_tokens,
            },
        )
        return self._runtime.cost_controller.get_usage_summary()

    # ------------------------------------------------------------------
    # 9. Notion Synchronization 同步视图
    # ------------------------------------------------------------------
    def get_notion_overview(self) -> NotionSyncOverview:
        cred = self._runtime.credentials.get_status("notion")
        summary = self._runtime.notion_sync.get_sync_summary()
        jobs = self._runtime.jobs.list_jobs(job_type=JobType.NOTION_SYNC, limit=20)
        dbs_cnt = int(summary["databases_configured"])
        if not cred["configured"]:
            module_status = "受外部授权阻塞（请先配置 Notion Integration Token）"
        elif dbs_cnt >= 6:
            module_status = "已就绪（全部 6 个 Notion 镜像数据库已登记）"
        else:
            module_status = f"凭据已配置（待初始化 Notion 六库：{dbs_cnt}/6）"
        return NotionSyncOverview(
            credential_status=cred,
            module_status=module_status,
            total_records=int(summary["total_records"]),
            by_status=dict(summary["by_status"]),
            last_synced_at=summary["last_synced_at"],
            recent_sync_jobs=jobs,
        )

    def trigger_notion_sync(
        self, *, full_sync: bool = False, retry_failed_only: bool = False
    ) -> JobRecord:
        return self._runtime.jobs.submit_job(
            JobType.NOTION_SYNC,
            payload={
                "full_sync": full_sync,
                "retry_failed_only": retry_failed_only,
                "actor": self.ACTOR,
            },
            actor=self.ACTOR,
        )

    # ------------------------------------------------------------------
    # 10. Backup Center 备份中心
    # ------------------------------------------------------------------
    def verify_backup_target(self, target_path: Path) -> str:
        """兼容校验新式加密/tar 备份包与旧式单独 .db 热备快照。"""
        if target_path.suffix.lower() == ".db":
            return self.verify_sqlite_snapshot(target_path)
        rep = self._runtime.backups.verify_backup(target_path)
        if rep.valid:
            enc_tag = "AES-256-GCM" if rep.encrypted else "未加密"
            return f"校验通过 ({enc_tag}, {rep.files_verified} 文件, db={rep.db_integrity})"
        return f"校验失败: {'; '.join(rep.errors)}"

    @staticmethod
    def verify_sqlite_snapshot(path: Path) -> str:
        """以只读方式校验 SQLite 备份快照完整性。"""
        if not path.is_file():
            return "文件缺失"
        try:
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                res = conn.execute("PRAGMA integrity_check").fetchone()
                return "校验通过 (ok)" if (res and res[0] == "ok") else f"校验异常: {res}"
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return f"校验失败: {exc}"

    def get_backup_overview(self, *, verify_latest: bool = True) -> BackupOverview:
        bdir = self._runtime.config.backups_dir
        bdir.mkdir(parents=True, exist_ok=True)

        # 优先汇总持久化 backup_records 表记录，并兼容扫盘补充独立 .db 快照
        records = self._runtime.backups.list_backups(limit=40)
        points: list[BackupPointInfo] = []
        seen_paths: set[str] = set()
        for rec in records:
            if rec.status != "completed" or not rec.backup_path:
                continue
            p = Path(rec.backup_path)
            seen_paths.add(str(p.resolve()) if p.exists() else rec.backup_path)
            status_txt = (
                f"校验通过 ({'加密' if rec.encrypted else '明文'}, {rec.verification_details})"
                if rec.verification_status == "verified"
                else (rec.verification_details or rec.verification_status)
            )
            points.append(
                BackupPointInfo(
                    filename=p.name,
                    full_path=rec.backup_path,
                    size_bytes=rec.total_size_bytes,
                    modified_at=rec.created_at,
                    integrity_status=status_txt,
                )
            )

        legacy_files = sorted(
            [
                p
                for p in bdir.iterdir()
                if p.is_file()
                and (p.suffix.lower() == ".db" or p.name.endswith(".pmosbak.enc") or p.name.endswith(".tar.gz"))
            ],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for idx, fpath in enumerate(legacy_files[:30]):
            resolved_str = str(fpath.resolve())
            if resolved_str in seen_paths:
                continue
            st = fpath.stat()
            mod_iso = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
            integrity = (
                self.verify_backup_target(fpath) if (verify_latest and not points and idx == 0) else "待按需校验"
            )
            points.append(
                BackupPointInfo(
                    filename=fpath.name,
                    full_path=str(fpath),
                    size_bytes=st.st_size,
                    modified_at=mod_iso,
                    integrity_status=integrity,
                )
            )

        failed_jobs = [
            j
            for j in self._runtime.jobs.list_jobs(job_type=JobType.BACKUP, limit=20)
            if j.status == JobStatus.FAILED
        ]
        last_at = points[0].modified_at if points else None
        last_file = points[0].filename if points else None
        ver_result = points[0].integrity_status if points else "尚无备份快照"
        return BackupOverview(
            backup_dir=str(bdir),
            last_backup_at=last_at,
            last_backup_file=last_file,
            verification_result=ver_result,
            restore_points=points,
            failed_jobs=failed_jobs,
        )

    def set_default_backup_dir(
        self,
        directory: str,
        *,
        persist_to_settings: bool = True,
    ) -> str:
        """修改并可选持久化默认备份存放目录（默认 D 盘）。"""
        updated = self._runtime.backups.set_default_backup_dir(
            directory,
            persist_to_settings=persist_to_settings,
            actor=self.ACTOR,
        )
        return str(updated)

    def trigger_backup_job(
        self, *, target_dir: str | None = None, include_inbox: bool | None = None
    ) -> JobRecord:
        payload: dict[str, Any] = {"actor": self.ACTOR, "encrypt": True}
        if include_inbox is not None:
            payload["include_inbox"] = include_inbox
        if target_dir and target_dir.strip():
            payload["target_dir"] = target_dir.strip()
        return self._runtime.jobs.submit_job(
            JobType.BACKUP,
            payload=payload,
            actor=self.ACTOR,
        )

    def trigger_integrity_check_job(self) -> JobRecord:
        return self._runtime.jobs.submit_job(
            JobType.INTEGRITY_VERIFICATION,
            payload={"actor": self.ACTOR},
            actor=self.ACTOR,
        )

    # ------------------------------------------------------------------
    # 11. System Settings 系统设置
    # ------------------------------------------------------------------
    def get_system_settings_snapshot(self) -> SystemSettingsSnapshot:
        cfg = self._runtime.config
        mig_rows = self._runtime.db.query_all(
            "SELECT version FROM schema_migrations ORDER BY version ASC"
        )
        migrations = [str(r["version"]) for r in mig_rows]
        audits = self._runtime.audit.list_logs(limit=50)
        return SystemSettingsSnapshot(
            app_name=cfg.settings.app_name,
            version=cfg.settings.version,
            environment=cfg.settings.environment,
            data_dir=str(cfg.data_dir),
            db_path=str(cfg.db_path),
            cas_dir=str(cfg.cas_dir),
            logs_dir=str(cfg.logs_dir),
            backups_dir=str(cfg.backups_dir),
            suggested_non_system_dir=str(suggest_default_data_dir(cfg.project_root)),
            api_host=cfg.settings.api.host,
            api_port=cfg.settings.api.port,
            api_require_auth=cfg.settings.api.require_auth,
            api_token_status=self._runtime.credentials.get_status("local_api"),
            applied_migrations=migrations,
            job_worker_running=self._runtime.jobs.is_running,
            file_monitor_running=self._runtime.monitor.is_running,
            audit_logs=audits,
        )

    def generate_local_api_token(self) -> dict[str, Any]:
        """在 Windows DPAPI 中安全生成/轮换本地 API Token，仅返回脱敏状态。"""
        import secrets

        # 与本机 API 的首次生成规则一致。加密成功后由凭据库替换文件，失败时不预先删除旧值。
        self._runtime.credentials.set_credential(
            LocalAPIAuthManager.PROVIDER_KEY, f"pmos_{secrets.token_urlsafe(32)}"
        )
        self._runtime.audit.record(
            actor=self.ACTOR,
            action="local_api_token.rotated",
            target_type="credential",
            target_id="local_api",
            details={"storage": "windows_dpapi"},
        )
        return self._runtime.credentials.get_status("local_api")

    def get_health_report(self, *, check_db_integrity: bool = True) -> SystemHealthReport:
        """获取系统健康与 12 步首次运行就绪诊断报告（全脱敏）。"""
        return self._runtime.diagnostics.collect_health_report(
            check_db_integrity=check_db_integrity
        )

    def export_diagnostic_bundle(self, output_path: Path | str | None = None) -> Path:
        """导出全脱敏系统诊断报告 JSON。"""
        return self._runtime.diagnostics.export_diagnostic_bundle(
            output_path=output_path,
            actor=self.ACTOR,
        )

    # ------------------------------------------------------------------
    # 12. Personal Memory Center 个人记忆中心 (v2.0)
    # ------------------------------------------------------------------
    def search_memories(
        self,
        *,
        query: str = "",
        category: str | None = None,
        verification_status: str | None = None,
        include_inactive: bool = False,
        limit: int = 200,
    ) -> list[PersonalMemoryRecord]:
        return self._runtime.memories.search_memories(
            query=query,
            category=category,
            verification_status=verification_status,
            include_inactive=include_inactive,
            limit=limit,
        )

    def create_memory(
        self,
        *,
        title: str,
        content: str,
        category: MemoryCategory | str,
        verification_status: MemoryVerificationStatus | str = MemoryVerificationStatus.USER_STATED,
        confidence: float = 0.9,
        source_id: str = "",
        tags: list[str] | None = None,
    ) -> PersonalMemoryRecord:
        rec = self._runtime.memories.create_memory(
            title=title,
            content=content,
            category=category,
            verification_status=verification_status,
            confidence=confidence,
            source_id=source_id,
            tags=tags,
            explicit_user_confirmation=True,
            actor="user",
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(rec)
            self._runtime.vault.refresh_homepage()
        return rec

    def confirm_memory(self, memory_id: str) -> MemoryUpdateResult:
        res = self._runtime.memories.confirm_memory(memory_id, actor="user")
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
        return res

    def update_memory(
        self,
        memory_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        reason: str = "桌面端用户编辑记忆",
    ) -> MemoryUpdateResult:
        res = self._runtime.memories.update_memory(
            memory_id,
            title=title,
            content=content,
            change_reason=reason,
            explicit_user_confirmation=True,
            actor="user",
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
        return res

    def archive_memory(
        self,
        memory_id: str,
        *,
        mode: MemoryExpirationStatus | str = MemoryExpirationStatus.ARCHIVED,
        reason: str = "桌面端用户归档/标记状态",
    ) -> MemoryUpdateResult:
        res = self._runtime.memories.archive_memory(
            memory_id,
            mode=mode,
            reason=reason,
            explicit_user_confirmation=True,
            actor="user",
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
        return res

    def rollback_memory(self, memory_id: str, target_revision: int) -> MemoryUpdateResult:
        res = self._runtime.memories.rollback_memory(memory_id, target_revision, actor="user")
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
        return res

    def trace_memory_provenance(self, memory_id: str) -> MemoryProvenanceBundle:
        return self._runtime.memories.trace_provenance(memory_id)

    def list_pending_approvals(self, *, status: str | None = "pending") -> list[PendingApprovalRecord]:
        return self._runtime.memories.list_pending_approvals(status=status)

    def decide_approval(self, approval_id: str, *, decision: str, note: str = "") -> PendingApprovalRecord:
        return self._runtime.memories.decide_approval(
            approval_id, decision=decision, note=note, actor="user"
        )

    # ------------------------------------------------------------------
    # 13. Knowledge Graph, LLM Wiki & Obsidian Vault (v2.0)
    # ------------------------------------------------------------------
    def get_knowledge_graph(
        self,
        *,
        include_projects: bool = True,
        include_memories: bool = True,
        include_sources: bool = False,
        relation_types: list[str] | None = None,
        max_nodes: int = 120,
    ) -> GraphSnapshot:
        return self._runtime.graph.build_graph(
            include_projects=include_projects,
            include_memories=include_memories,
            include_sources=include_sources,
            relation_types=relation_types,
            max_nodes=max_nodes,
        )

    def render_graph_mermaid(self, snap: GraphSnapshot) -> str:
        return self._runtime.graph.render_mermaid(snap)

    def list_knowledge_relations(self, knowledge_id: str | None = None) -> list[KnowledgeRelationRecord]:
        return self._runtime.knowledge.list_relations(knowledge_id=knowledge_id)

    def list_conflicts(self, *, status: str | None = "open") -> list[KnowledgeConflictRecord]:
        return self._runtime.knowledge.list_conflicts(status=status)

    def resolve_conflict(self, conflict_id: str, *, resolution_note: str) -> KnowledgeConflictRecord:
        return self._runtime.knowledge.resolve_conflict(
            conflict_id, resolution_note=resolution_note, status="resolved", actor="user"
        )

    def ingest_wiki_text(self, *, title: str, text: str, use_ai: bool = True) -> WikiIngestResult:
        return self._runtime.wiki.ingest_text(
            title=title, text=text, use_ai=use_ai, actor=self.ACTOR
        )

    def ingest_wiki_file(self, file_path: str, *, use_ai: bool = True) -> WikiIngestResult:
        return self._runtime.wiki.ingest_file(file_path, use_ai=use_ai, actor=self.ACTOR)

    def process_vault_inbox(self, *, use_ai: bool = True) -> dict[str, Any]:
        return self._runtime.wiki.process_inbox(use_ai=use_ai, actor=self.ACTOR)

    def get_vault_status(self) -> VaultStatus:
        return self._runtime.vault.get_vault_status()

    def sync_vault(self) -> dict[str, Any]:
        imp = self._runtime.vault.sync_from_vault(actor="obsidian_sync")
        exp = self._runtime.vault.sync_all_to_vault()
        return {
            "imported_from_vault": imp.imported_from_vault,
            "conflicts_detected": imp.conflicts_detected,
            "exported_knowledge": exp.exported_knowledge,
            "exported_memories": exp.exported_memories,
            "exported_projects": exp.exported_projects,
            "vault_dir": str(self._runtime.vault.vault_dir),
        }

    # ------------------------------------------------------------------
    # 14. Agents, MCP Status, Reviews, Automation, Notion Pull & Logs (v2.0)
    # ------------------------------------------------------------------
    def get_mcp_tools_overview(self) -> list[dict[str, str]]:
        return [
            {"tool": name, "min_permission": level.value}
            for name, level in TOOL_REQUIRED_PERMISSION.items()
        ]

    def list_agent_sessions(self, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._runtime.db.query_all(
            "SELECT * FROM agent_sessions ORDER BY started_at DESC LIMIT ?", (limit,)
        )
        return [dict(r) for r in rows]

    def list_reviews(self, *, limit: int = 30) -> list[ReviewReportRecord]:
        return self._runtime.reviews.list_reports(limit=limit)

    def generate_daily_summary(self) -> ReviewReportRecord:
        rep = self._runtime.reviews.generate_daily_summary(actor=self.ACTOR)
        vpath = self._runtime.vault.write_review_note(rep)
        return rep.model_copy(update={"vault_note_path": vpath})

    def generate_weekly_review(self, *, days: int = 7) -> ReviewReportRecord:
        rep = self._runtime.reviews.generate_weekly_review(days=days, actor=self.ACTOR)
        vpath = self._runtime.vault.write_review_note(rep)
        return rep.model_copy(update={"vault_note_path": vpath})

    def list_automation_rules(self) -> list[AutomationRuleRecord]:
        return self._runtime.automation.list_rules()

    def toggle_automation_rule(self, rule_id: str, enabled: bool) -> AutomationRuleRecord:
        return self._runtime.automation.set_rule_enabled(rule_id, enabled, actor="user")

    def run_automation_tick(self, *, force_all: bool = False) -> dict[str, Any]:
        return self._runtime.automation.run_due_rules(force_all=force_all, actor=self.ACTOR).model_dump()

    def get_auto_sync_suite(self) -> dict[str, Any]:
        """获取 Obsidian + Notion + D 盘加密备份三端自动同步与灾备状态。"""
        suite = self._runtime.automation.get_sync_backup_suite()
        # 经典版仅回显原有勾选值，不据此添加渠道、恢复授权或启动任务。
        raw = {r.rule_id: r.enabled for r in self._runtime.automation.list_rules()}
        for item in suite["items"]:
            if not item["added"]:
                item["enabled"] = raw.get(item["rule_id"], False)
        suite["any_enabled"] = any(item["enabled"] for item in suite["items"])
        return suite

    def update_auto_sync_rule(
        self,
        rule_id: str,
        *,
        enabled: bool | None = None,
        interval_minutes: int | None = None,
    ) -> AutomationRuleRecord:
        return self._runtime.automation.update_rule_schedule(
            rule_id,
            enabled=enabled,
            interval_minutes=interval_minutes,
            actor="user",
        )

    def trigger_auto_sync_suite(
        self,
        *,
        include_obsidian: bool = True,
        include_notion: bool = True,
        include_backup: bool = True,
        via_job_queue: bool = True,
    ) -> dict[str, Any]:
        return self._runtime.automation.run_sync_backup_suite(
            include_obsidian=include_obsidian,
            include_notion=include_notion,
            include_backup=include_backup,
            via_job_queue=via_job_queue,
            actor=self.ACTOR,
        )

    def poll_due_sync_and_backup(self) -> dict[str, Any]:
        return self._runtime.automation.poll_due_sync_and_backup(actor="desktop_auto").model_dump()

    def get_sidebar_badges(self) -> dict[str, Any]:
        """返回侧栏待处理徽章与底部备份健康摘要。"""
        approvals = len(self._runtime.memories.list_pending_approvals(status="pending", limit=200))
        notion_sum = self._runtime.notion_sync.get_sync_summary()
        notion_conflicts = int((notion_sum.get("by_status") or {}).get("conflict", 0))
        bk = self.get_backup_overview(verify_latest=False)
        return {
            "memories": approvals,
            "notion": notion_conflicts,
            "last_backup_at": bk.last_backup_at,
            "has_backup": bool(bk.restore_points),
        }

    def switch_ai_model(self, provider: str, model: str) -> dict[str, Any]:
        return self._runtime.ai_gateway.switch_provider_model(provider, model, actor="user")

    def pull_notion_changes(self) -> dict[str, Any]:
        return self._runtime.notion_sync.pull_remote_changes(actor=self.ACTOR).model_dump()

    def read_recent_runtime_logs(self, *, max_lines: int = 120) -> list[str]:
        """安全读取近期脱敏运行日志（绝不包含未脱敏明文密钥）。"""
        log_path = self._runtime.config.log_file_path
        if not log_path.is_file():
            return []
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            return lines[-max_lines:]
        except OSError:
            return []

    # ------------------------------------------------------------------
    # People CRM 人际关系表
    # ------------------------------------------------------------------
    def get_people_stats(self) -> dict[str, int]:
        return self._runtime.people.get_stats()

    def search_people(
        self,
        query: str = "",
        *,
        relationship_type: str | None = None,
        min_closeness: int | None = None,
        include_archived: bool = False,
        limit: int = 300,
    ) -> list[PersonRecord]:
        return self._runtime.people.search_people(
            query,
            relationship_type=relationship_type or None,
            min_closeness=min_closeness,
            include_archived=include_archived,
            limit=limit,
        )

    def get_person(self, person_id: str) -> PersonRecord | None:
        return self._runtime.people.get_person(person_id)

    def create_person(self, **kwargs: Any) -> PersonRecord:
        created = self._runtime.people.create_person(**kwargs, actor=self.ACTOR)
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_person_note(created)
            self._runtime.vault.refresh_knowledge_map()
            self._runtime.vault.refresh_homepage()
            refreshed = self._runtime.people.get_person(created.id)
            if refreshed is not None:
                return refreshed
        return created

    def update_person(self, person_id: str, **kwargs: Any) -> PersonRecord:
        updated = self._runtime.people.update_person(person_id, **kwargs, actor=self.ACTOR)
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_person_note(updated)
            self._runtime.vault.refresh_knowledge_map()
            self._runtime.vault.refresh_homepage()
            refreshed = self._runtime.people.get_person(updated.id)
            if refreshed is not None:
                return refreshed
        return updated

    def archive_person(self, person_id: str, *, archived: bool = True) -> PersonRecord:
        updated = self._runtime.people.archive_person(person_id, archived=archived, actor=self.ACTOR)
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_person_note(updated)
            self._runtime.vault.refresh_knowledge_map()
            self._runtime.vault.refresh_homepage()
        return updated

    def sync_person_to_vault(self, person_id: str) -> str:
        person = self._runtime.people.get_person(person_id)
        if person is None:
            raise EntityNotFoundError(f"未找到人物记录: {person_id}")
        rel = self._runtime.vault.write_person_note(person)
        self._runtime.vault.refresh_knowledge_map()
        self._runtime.vault.refresh_homepage()
        return rel

    def list_person_interactions(self, person_id: str, *, limit: int = 100) -> list[PersonInteractionRecord]:
        return self._runtime.people.list_interactions(person_id, limit=limit)

    def add_person_interaction(
        self,
        *,
        person_id: str,
        summary: str,
        interaction_date: str | None = None,
        channel: str = "线下见面",
        follow_up: str = "",
        mood: str = "",
    ) -> PersonInteractionRecord:
        rec = self._runtime.people.add_interaction(
            person_id=person_id,
            summary=summary,
            interaction_date=interaction_date,
            channel=channel,
            follow_up=follow_up,
            mood=mood,
            actor=self.ACTOR,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            person = self._runtime.people.get_person(person_id)
            if person is not None:
                self._runtime.vault.write_person_note(person)
        return rec

    def delete_person_interaction(self, interaction_id: str) -> bool:
        return self._runtime.people.delete_interaction(interaction_id, actor=self.ACTOR)
