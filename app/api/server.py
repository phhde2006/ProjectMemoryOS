"""Project Memory OS 本地 REST API 服务（FastAPI `/api/v1`，规范第 13 节）。

职责边界：
- 仅作为协议与输入输出校验层，全部业务逻辑委托给 MemoryOSRuntime 中的应用服务。
- 除 `GET /api/v1/health` 仅暴露最小健康状态外，其余所有接口默认强制本地 Bearer/API-Key 鉴权。
- 严禁向任何客户端暴露明文凭据，所有写入操作经由敏感内容筛查与领域校验并写入审计日志。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai_gateway.cost_control import UsageSummary
from app.api.auth import LocalAPIAuthManager
from app.api.schemas import (
    ApprovalDecisionRequest,
    ArchiveMemoryRequest,
    AssetCreateResponse,
    AssetListResponse,
    CreateAssetRequest,
    CreateKnowledgeRequest,
    CreateMemoryRequest,
    CreateProjectRequest,
    HealthResponse,
    JobListResponse,
    JobSubmitResponse,
    LinkKnowledgeRequest,
    MergeMemoriesRequest,
    NotionSyncRequest,
    ProjectListResponse,
    RateAssetRequest,
    RecordValidationRequest,
    ResolveConflictRequest,
    ReviewGenerateRequest,
    RollbackRequest,
    SearchAPIResponse,
    SourceScanRequest,
    SwitchModelRequest,
    SyncStatusResponse,
    SystemStatusResponse,
    UpdateAssetMetadataRequest,
    UpdateAssetTagsRequest,
    UpdateKnowledgeRequest,
    UpdateMemoryRequest,
    UpdateProjectRequest,
    ValidationSubmitResponse,
    VersionListResponse,
    WikiIngestRequest,
)
from app.core.container import MemoryOSRuntime
from app.core.diagnostics import SystemHealthReport
from app.core.exceptions import (
    AuthenticationError,
    DuplicateEntityError,
    EntityNotFoundError,
    MemoryOSError,
    PermissionDeniedError,
    SecurityPolicyError,
    SourceNotFoundError,
    ValidationError,
)
from app.core.job_manager import JobRecord, JobStatus, JobType
from app.core.models import (
    Asset,
    AssetType,
    Project,
    ProjectStatus,
    SearchQuery,
    SecurityClassification,
    ValidationStatus,
)
from app.discovery.candidate_queue import CandidateStatus


def create_app(
    runtime: MemoryOSRuntime,
    *,
    api_token: str | None = None,
    require_auth: bool | None = None,
    auto_generate_token: bool = False,
) -> FastAPI:
    """构建绑定指定 MemoryOSRuntime 的 FastAPI 应用实例。"""
    auth_required = (
        runtime.config.settings.api.require_auth if require_auth is None else bool(require_auth)
    )
    auth_manager = LocalAPIAuthManager(runtime.credentials, explicit_token=api_token)
    if auth_required and auto_generate_token:
        auth_manager.get_active_token(auto_generate=True)

    app = FastAPI(
        title=f"{runtime.config.settings.app_name} Local REST API",
        version=runtime.config.settings.version,
        description="Project Memory OS 本地只回环受控 REST API（/api/v1）",
        docs_url=None, redoc_url=None, openapi_url=None,
    )
    app.state.runtime = runtime
    app.state.auth_manager = auth_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "X-API-Key", "Content-Type"],
    )

    @app.middleware("http")
    async def _local_only(request: Request, call_next):
        peer = request.client.host if request.client else ""
        test = peer == "testclient" and request.url.hostname == "testserver"
        if "origin" in request.headers or (not test and (
            peer != "127.0.0.1" or request.url.hostname != "127.0.0.1"
            or request.url.port != request.scope["server"][1]
        )):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    # ---- 统一领域异常映射 ----
    @app.exception_handler(ValidationError)
    async def _handle_validation_error(_: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": "validation_error", "detail": str(exc)})

    @app.exception_handler(EntityNotFoundError)
    async def _handle_not_found(_: Request, exc: EntityNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": "not_found", "detail": str(exc)})

    @app.exception_handler(SourceNotFoundError)
    async def _handle_source_not_found(_: Request, exc: SourceNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": "source_not_found", "detail": str(exc)})

    @app.exception_handler(DuplicateEntityError)
    async def _handle_duplicate(_: Request, exc: DuplicateEntityError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error": "duplicate_entity", "detail": str(exc)})

    @app.exception_handler(SecurityPolicyError)
    async def _handle_security(_: Request, exc: SecurityPolicyError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"error": "security_policy_blocked", "detail": str(exc)})

    @app.exception_handler(PermissionDeniedError)
    async def _handle_permission(_: Request, exc: PermissionDeniedError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"error": "permission_denied", "detail": str(exc)})

    @app.exception_handler(AuthenticationError)
    async def _handle_auth(_: Request, exc: AuthenticationError) -> JSONResponse:
        return JSONResponse(status_code=401, content={"error": "unauthorized", "detail": str(exc)})

    @app.exception_handler(MemoryOSError)
    async def _handle_memoryos_error(_: Request, exc: MemoryOSError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": "application_error", "detail": str(exc)})

    # ---- 本地鉴权依赖 ----
    def _verify_auth(
        authorization: str | None = Header(default=None),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> None:
        if not auth_required:
            return
        if not auth_manager.verify_headers(authorization=authorization, x_api_key=x_api_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="缺少或无效的本地 API 鉴权凭据（请通过 Authorization: Bearer <token> 或 X-API-Key 提供）",
                headers={"WWW-Authenticate": "Bearer"},
            )

    auth_dep = [Depends(_verify_auth)]

    # ---- Health ----
    @app.get("/api/v1/health", response_model=HealthResponse, tags=["system"])
    def get_health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            app_name=runtime.config.settings.app_name,
            version=runtime.config.settings.version,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    # ---- Projects ----
    @app.get("/api/v1/projects", response_model=ProjectListResponse, dependencies=auth_dep, tags=["projects"])
    def list_projects(
        project_status: ProjectStatus | None = Query(default=None, alias="status"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> ProjectListResponse:
        items = runtime.projects.list_projects(status=project_status, limit=limit)
        return ProjectListResponse(total_count=len(items), items=items)

    @app.post(
        "/api/v1/projects",
        response_model=Project,
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_dep,
        tags=["projects"],
    )
    def create_project(req: CreateProjectRequest) -> Project:
        return runtime.projects.create_project(
            name=req.name,
            description=req.description,
            project_type=req.project_type,
            tech_stack=req.tech_stack,
            status=req.status,
            origin=req.origin,
            actor=req.actor,
        )

    @app.get("/api/v1/projects/{project_id}", response_model=Project, dependencies=auth_dep, tags=["projects"])
    def get_project(project_id: str) -> Project:
        project = runtime.projects.get_project(project_id)
        if project is None:
            raise EntityNotFoundError(f"项目不存在: {project_id}")
        return project

    # ---- Assets ----
    @app.get("/api/v1/assets", response_model=AssetListResponse, dependencies=auth_dep, tags=["assets"])
    def list_assets(
        project_id: str | None = Query(default=None),
        asset_type: AssetType | None = Query(default=None),
        validation_status: ValidationStatus | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> AssetListResponse:
        items = runtime.assets.list_assets(
            project_id=project_id,
            asset_type=asset_type,
            validation_status=validation_status,
            limit=limit,
        )
        return AssetListResponse(total_count=len(items), items=items)

    @app.post(
        "/api/v1/assets",
        response_model=AssetCreateResponse,
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_dep,
        tags=["assets"],
    )
    def create_asset(req: CreateAssetRequest) -> AssetCreateResponse:
        if req.user_attitude_note and req.user_attitude_note.strip():
            note_screen = runtime.screener.screen_text(req.user_attitude_note)
            if note_screen.is_blocked:
                raise SecurityPolicyError(
                    f"态度评语包含敏感凭据，已拒绝录入资产库: {', '.join(note_screen.findings)}"
                )
        # 强制安全筛查：拦截私钥、API Key 等敏感凭据写入资产库
        if req.file_path:
            target = Path(req.file_path).expanduser()
            screen = runtime.screener.screen_file(target)
            if screen.is_blocked:
                runtime.audit.record(
                    actor=req.actor,
                    action="api.asset.blocked_sensitive",
                    target_type="path",
                    target_id=str(target),
                    details={"findings": screen.findings},
                )
                raise SecurityPolicyError(
                    f"检测到敏感文件或凭据内容，已拒绝录入资产库: {', '.join(screen.findings)}"
                )
            effective_sec = (
                screen.classification
                if screen.classification == SecurityClassification.RESTRICTED
                else req.security_classification
            )
            result = runtime.assets.import_file(
                target,
                name=req.name,
                project_id=req.project_id,
                asset_type=req.asset_type,
                description=req.description,
                source_type=req.source_type,
                import_mode=req.import_mode,
                validation_status=ValidationStatus.UNVERIFIED,
                reusability_score=req.reusability_score,
                user_rating=req.user_rating,
                user_attitude_note=req.user_attitude_note,
                security_classification=effective_sec,
                usage_instructions=req.usage_instructions,
                tags=req.tags,
                change_description=req.change_description,
                actor=req.actor,
            )
        else:
            assert req.content is not None and req.name is not None
            screen = runtime.screener.screen_text(req.content)
            if screen.is_blocked:
                runtime.audit.record(
                    actor=req.actor,
                    action="api.asset.blocked_sensitive",
                    target_type="inline_content",
                    target_id=req.name,
                    details={"findings": screen.findings},
                )
                raise SecurityPolicyError(
                    f"检测到敏感凭据或密钥内容，已拒绝录入资产库: {', '.join(screen.findings)}"
                )
            effective_sec = (
                screen.classification
                if screen.classification == SecurityClassification.RESTRICTED
                else req.security_classification
            )
            result = runtime.assets.import_bytes(
                req.content.encode("utf-8"),
                name=req.name,
                project_id=req.project_id,
                asset_type=req.asset_type,
                description=req.description,
                source_type=req.source_type,
                source_location=req.source_location,
                validation_status=ValidationStatus.UNVERIFIED,
                reusability_score=req.reusability_score,
                user_rating=req.user_rating,
                user_attitude_note=req.user_attitude_note,
                security_classification=effective_sec,
                usage_instructions=req.usage_instructions,
                tags=req.tags,
                change_description=req.change_description,
                actor=req.actor,
            )

        return AssetCreateResponse(
            asset=result.asset,
            version=result.version,
            is_duplicate_content=result.is_duplicate_content,
            duplicate_asset_ids=result.duplicate_asset_ids,
            stored_in_cas=result.stored_in_cas,
            cas_deduplicated=result.cas_deduplicated,
        )

    @app.get("/api/v1/assets/{asset_id}", response_model=Asset, dependencies=auth_dep, tags=["assets"])
    def get_asset(asset_id: str) -> Asset:
        asset = runtime.assets.get_asset(asset_id)
        if asset is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        return asset

    @app.patch("/api/v1/assets/{asset_id}", response_model=Asset, dependencies=auth_dep, tags=["assets"])
    def update_asset_metadata(asset_id: str, req: UpdateAssetMetadataRequest) -> Asset:
        if req.user_attitude_note and req.user_attitude_note.strip():
            note_screen = runtime.screener.screen_text(req.user_attitude_note)
            if note_screen.is_blocked:
                raise SecurityPolicyError(
                    f"态度评语包含敏感凭据，已拒绝写入: {', '.join(note_screen.findings)}"
                )
        if req.add_tags:
            tag_screen = runtime.screener.screen_text("\n".join(req.add_tags))
            if tag_screen.is_blocked:
                raise SecurityPolicyError(
                    f"标签包含敏感凭据，已拒绝写入: {', '.join(tag_screen.findings)}"
                )
        if req.replace_tags:
            tag_screen = runtime.screener.screen_text("\n".join(req.replace_tags))
            if tag_screen.is_blocked:
                raise SecurityPolicyError(
                    f"标签包含敏感凭据，已拒绝写入: {', '.join(tag_screen.findings)}"
                )
        updated = runtime.assets.update_metadata(
            asset_id,
            name=req.name,
            description=req.description,
            project_id=req.project_id,
            asset_type=req.asset_type,
            reusability_score=req.reusability_score,
            user_rating=req.user_rating,
            user_attitude_note=req.user_attitude_note,
            clear_user_rating=req.clear_user_rating,
            security_classification=req.security_classification,
            usage_instructions=req.usage_instructions,
            actor=req.actor,
        )
        tags_changed = False
        if req.replace_tags is not None:
            runtime.assets.set_tags(asset_id, req.replace_tags, actor=req.actor)
            tags_changed = True
        else:
            if req.remove_tags:
                runtime.assets.remove_tags(asset_id, req.remove_tags, actor=req.actor)
                tags_changed = True
            if req.add_tags:
                runtime.assets.add_tags(asset_id, req.add_tags, actor=req.actor)
                tags_changed = True
        if tags_changed:
            refreshed = runtime.assets.get_asset(asset_id)
            assert refreshed is not None
            return refreshed
        return updated

    @app.post("/api/v1/assets/{asset_id}/tags", response_model=Asset, dependencies=auth_dep, tags=["assets"])
    def update_asset_tags(asset_id: str, req: UpdateAssetTagsRequest) -> Asset:
        to_screen = [*(req.add_tags or []), *(req.replace_tags or [])]
        if to_screen:
            tag_screen = runtime.screener.screen_text("\n".join(to_screen))
            if tag_screen.is_blocked:
                raise SecurityPolicyError(
                    f"标签包含敏感凭据，已拒绝写入: {', '.join(tag_screen.findings)}"
                )
        if req.replace_tags is not None:
            runtime.assets.set_tags(
                asset_id,
                req.replace_tags,
                default_category=req.default_category,
                actor=req.actor,
            )
        else:
            if req.remove_tags:
                runtime.assets.remove_tags(asset_id, req.remove_tags, actor=req.actor)
            if req.add_tags:
                runtime.assets.add_tags(
                    asset_id,
                    req.add_tags,
                    default_category=req.default_category,
                    actor=req.actor,
                )
        refreshed = runtime.assets.get_asset(asset_id)
        if refreshed is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        return refreshed

    @app.get("/api/v1/tags/catalog", dependencies=auth_dep, tags=["assets"])
    def get_tag_catalog(
        category: str | None = Query(default=None),
        limit: int = Query(default=80, ge=1, le=500),
    ) -> dict[str, Any]:
        items = runtime.assets.list_tag_catalog(category=category, limit=limit)
        return {"total_count": len(items), "items": items}

    @app.post("/api/v1/assets/{asset_id}/rating", response_model=Asset, dependencies=auth_dep, tags=["assets"])
    def rate_asset(asset_id: str, req: RateAssetRequest) -> Asset:
        if req.user_attitude_note and req.user_attitude_note.strip():
            note_screen = runtime.screener.screen_text(req.user_attitude_note)
            if note_screen.is_blocked:
                raise SecurityPolicyError(
                    f"态度评语包含敏感凭据，已拒绝写入: {', '.join(note_screen.findings)}"
                )
        return runtime.assets.rate_asset(
            asset_id,
            user_rating=req.user_rating,
            user_attitude_note=req.user_attitude_note,
            clear_rating=req.clear_rating,
            actor=req.actor,
        )

    @app.post(
        "/api/v1/assets/{asset_id}/validate",
        response_model=ValidationSubmitResponse,
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_dep,
        tags=["assets"],
    )
    def validate_asset(asset_id: str, req: RecordValidationRequest) -> ValidationSubmitResponse:
        asset = runtime.assets.get_asset(asset_id)
        if asset is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")

        if req.asset_version_id:
            ver = runtime.versions.get_version_by_id(req.asset_version_id)
            if ver is None or ver.asset_id != asset_id:
                raise EntityNotFoundError(
                    f"资产 {asset_id} 下不存在指定版本: {req.asset_version_id}"
                )
            target_version_id = ver.id
        else:
            latest = runtime.versions.get_latest_version(asset_id)
            if latest is None:
                raise EntityNotFoundError(f"资产 {asset_id} 没有任何版本记录")
            target_version_id = latest.id

        record, computed = runtime.validations.record_validation(
            asset_version_id=target_version_id,
            validation_type=req.validation_type,
            result=req.result,
            evidence_uri=req.evidence_uri,
            environment=req.environment,
            details=req.details,
            actor=req.actor,
        )
        return ValidationSubmitResponse(
            record=record,
            asset_id=asset_id,
            asset_version_id=target_version_id,
            computed_status=computed,
        )

    @app.get(
        "/api/v1/assets/{asset_id}/versions",
        response_model=VersionListResponse,
        dependencies=auth_dep,
        tags=["assets"],
    )
    def list_asset_versions(asset_id: str) -> VersionListResponse:
        if runtime.assets.get_asset(asset_id) is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        versions = runtime.versions.list_versions(asset_id)
        return VersionListResponse(asset_id=asset_id, versions=versions)

    # ---- Search ----
    @app.post("/api/v1/search", response_model=SearchAPIResponse, dependencies=auth_dep, tags=["search"])
    def search_assets(query: SearchQuery) -> SearchAPIResponse:
        res = runtime.search.search(query)
        return SearchAPIResponse(total_count=res.total_count, items=res.items, query=res.query)

    # ---- Sources & Jobs ----
    @app.post(
        "/api/v1/sources/scan",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=auth_dep,
        tags=["sources"],
    )
    def trigger_source_scan(req: SourceScanRequest) -> JobSubmitResponse:
        if req.source_id is not None:
            src = runtime.sources.get_source(req.source_id)
            if src is None:
                raise EntityNotFoundError(f"未找到已注册数据源，拒绝扫描: {req.source_id}")
            if not src.enabled:
                raise ValidationError(f"数据源已暂停，无法扫描: {src.source_location}")

        job_type = (
            JobType.INCREMENTAL_SCAN if req.incremental else JobType.INITIAL_DIRECTORY_SCAN
        )
        job = runtime.jobs.submit_job(
            job_type,
            payload={"source_id": req.source_id, "actor": req.actor},
            idempotency_key=req.idempotency_key,
            actor=req.actor,
        )
        return JobSubmitResponse(
            job_id=job.id,
            job_type=job.job_type,
            status=job.status.value,
            job=job,
        )

    @app.get("/api/v1/jobs", response_model=JobListResponse, dependencies=auth_dep, tags=["jobs"])
    def list_jobs(
        job_status: JobStatus | None = Query(default=None, alias="status"),
        job_type: JobType | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> JobListResponse:
        items = runtime.jobs.list_jobs(status=job_status, job_type=job_type, limit=limit)
        return JobListResponse(total_count=len(items), items=items)

    @app.get("/api/v1/jobs/{job_id}", response_model=JobRecord, dependencies=auth_dep, tags=["jobs"])
    def get_job(job_id: str) -> JobRecord:
        job = runtime.jobs.get_job(job_id)
        if job is None:
            raise EntityNotFoundError(f"后台任务不存在: {job_id}")
        return job

    @app.post("/api/v1/jobs/{job_id}/cancel", response_model=JobRecord, dependencies=auth_dep, tags=["jobs"])
    def cancel_job(job_id: str, actor: str = Query(default="api_client")) -> JobRecord:
        return runtime.jobs.cancel_job(job_id, actor=actor)

    # ---- Sync ----
    @app.post(
        "/api/v1/sync/notion",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        dependencies=auth_dep,
        tags=["sync"],
    )
    def trigger_notion_sync(req: NotionSyncRequest) -> JobSubmitResponse:
        job = runtime.jobs.submit_job(
            JobType.NOTION_SYNC,
            payload={"full_sync": req.full_sync, "actor": req.actor},
            idempotency_key=req.idempotency_key,
            actor=req.actor,
        )
        return JobSubmitResponse(
            job_id=job.id,
            job_type=job.job_type,
            status=job.status.value,
            job=job,
        )

    @app.get("/api/v1/sync/status", response_model=SyncStatusResponse, dependencies=auth_dep, tags=["sync"])
    def get_sync_status() -> SyncStatusResponse:
        summary = runtime.notion_sync.get_sync_summary()
        notion_ready = bool(summary["notion_credential_configured"])
        dbs_ready = int(summary["databases_configured"])
        if not notion_ready:
            module_status = "blocked_by_external_authorization"
        elif dbs_ready >= 6:
            module_status = "ready_all_6_databases"
        else:
            module_status = f"databases_not_yet_initialized ({dbs_ready}/6)"
        return SyncStatusResponse(
            notion_credential_configured=notion_ready,
            notion_sync_module_status=module_status,
            total_sync_records=int(summary["total_records"]),
            by_status=dict(summary["by_status"]),
            last_synced_at=summary["last_synced_at"],
        )

    @app.post("/api/v1/sync/notion/pull", dependencies=auth_dep, tags=["sync"])
    def pull_notion_remote_changes() -> dict[str, Any]:
        return runtime.notion_sync.pull_remote_changes(actor="api_client").model_dump()

    # ---- System Status & Usage ----
    @app.get("/api/v1/system/status", response_model=SystemStatusResponse, dependencies=auth_dep, tags=["system"])
    def get_system_status() -> SystemStatusResponse:
        with runtime.db.read_connection() as conn:
            project_count = int(conn.execute("SELECT COUNT(*) AS c FROM projects").fetchone()["c"])
            asset_count = int(conn.execute("SELECT COUNT(*) AS c FROM assets").fetchone()["c"])
            verified_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM assets WHERE validation_status = ?",
                    (ValidationStatus.VERIFIED.value,),
                ).fetchone()["c"]
            )
            unverified_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM assets WHERE validation_status IN (?, ?)",
                    (ValidationStatus.UNVERIFIED.value, ValidationStatus.CANDIDATE.value),
                ).fetchone()["c"]
            )
            knowledge_count = int(conn.execute("SELECT COUNT(*) AS c FROM knowledge").fetchone()["c"])
            source_count = int(conn.execute("SELECT COUNT(*) AS c FROM source_registry").fetchone()["c"])
            active_jobs = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM jobs WHERE status IN (?, ?, ?)",
                    (
                        JobStatus.PENDING.value,
                        JobStatus.RUNNING.value,
                        JobStatus.RETRY_SCHEDULED.value,
                    ),
                ).fetchone()["c"]
            )
            pending_candidates = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM discovery_candidates WHERE status = ?",
                    (CandidateStatus.PENDING.value,),
                ).fetchone()["c"]
            )
            mig_rows = conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version ASC"
            ).fetchall()
            migrations = [str(r["version"]) for r in mig_rows]

        creds: dict[str, dict[str, Any]] = {
            provider: runtime.credentials.get_status(provider)
            for provider in ("openai", "gemini", "github", "notion", "local_api")
        }

        return SystemStatusResponse(
            app_name=runtime.config.settings.app_name,
            version=runtime.config.settings.version,
            environment=runtime.config.settings.environment,
            project_count=project_count,
            asset_count=asset_count,
            verified_asset_count=verified_count,
            unverified_asset_count=unverified_count,
            knowledge_count=knowledge_count,
            registered_source_count=source_count,
            active_job_count=active_jobs,
            pending_candidate_count=pending_candidates,
            applied_migrations=migrations,
            credentials_status=creds,
            job_worker_running=runtime.jobs.is_running,
            file_monitor_running=runtime.monitor.is_running,
        )

    @app.get("/api/v1/system/usage", response_model=UsageSummary, dependencies=auth_dep, tags=["system"])
    def get_system_usage() -> UsageSummary:
        return runtime.cost_controller.get_usage_summary()

    @app.get(
        "/api/v1/system/diagnostics",
        response_model=SystemHealthReport,
        dependencies=auth_dep,
        tags=["system"],
    )
    def get_system_diagnostics(check_db_integrity: bool = Query(default=True)) -> SystemHealthReport:
        return runtime.diagnostics.collect_health_report(check_db_integrity=check_db_integrity)

    @app.post("/api/v1/system/diagnostics/export", dependencies=auth_dep, tags=["system"])
    def export_system_diagnostics() -> dict[str, Any]:
        out = runtime.diagnostics.export_diagnostic_bundle(actor="rest_api")
        return {
            "exported_path": str(out),
            "filename": out.name,
            "size_bytes": out.stat().st_size,
            "exported_at": datetime.now(timezone.utc).isoformat(),
        }

    # =========================================================================
    # v2.0 Personal Memory OS Unified REST API Endpoints
    # =========================================================================

    @app.patch("/api/v1/projects/{project_id}", response_model=Project, dependencies=auth_dep, tags=["projects"])
    def update_project(project_id: str, req: UpdateProjectRequest) -> Project:
        updated = runtime.projects.update_project(
            project_id,
            name=req.name,
            description=req.description,
            project_type=req.project_type,
            tech_stack=req.tech_stack,
            status=req.status,
            goals=req.goals,
            plan_summary=req.plan_summary,
            progress_summary=req.progress_summary,
            technical_notes=req.technical_notes,
            retrospective=req.retrospective,
            actor=req.actor,
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_project_note(updated)
        return updated

    # ---- Personal Memories ----
    @app.get("/api/v1/memories", dependencies=auth_dep, tags=["memories"])
    def list_or_search_memories(
        query: str = Query(default=""),
        category: str | None = Query(default=None),
        verification_status: str | None = Query(default=None),
        expiration_status: str | None = Query(default=None),
        min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
        include_inactive: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        items = runtime.memories.search_memories(
            query=query,
            category=category,
            verification_status=verification_status,
            expiration_status=expiration_status,
            min_confidence=min_confidence,
            include_inactive=include_inactive,
            limit=limit,
        )
        return {
            "total_count": len(items),
            "items": [{**m.model_dump(), "verification_grade": m.verification_grade} for m in items],
        }

    @app.post(
        "/api/v1/memories",
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_dep,
        tags=["memories"],
    )
    def create_memory(req: CreateMemoryRequest) -> dict[str, Any]:
        rec = runtime.memories.create_memory(
            title=req.title,
            content=req.content,
            category=req.category,
            source_id=req.source_id,
            confidence=req.confidence,
            verification_status=req.verification_status,
            related_memory_ids=req.related_memory_ids,
            tags=req.tags,
            expires_at=req.expires_at,
            explicit_user_confirmation=False,
            actor="api_client",
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_memory_note(rec)
            runtime.vault.refresh_homepage()
        return {**rec.model_dump(), "verification_grade": rec.verification_grade}

    @app.get("/api/v1/memories/{memory_id}", dependencies=auth_dep, tags=["memories"])
    def get_memory(memory_id: str) -> dict[str, Any]:
        bundle = runtime.memories.trace_provenance(memory_id)
        out = bundle.model_dump()
        out["memory"]["verification_grade"] = bundle.memory.verification_grade
        return out

    @app.patch("/api/v1/memories/{memory_id}", dependencies=auth_dep, tags=["memories"])
    def update_memory(memory_id: str, req: UpdateMemoryRequest) -> dict[str, Any]:
        res = runtime.memories.update_memory(
            memory_id,
            title=req.title,
            content=req.content,
            category=req.category,
            confidence=req.confidence,
            verification_status=req.verification_status,
            expiration_status=req.expiration_status,
            related_memory_ids=req.related_memory_ids,
            tags=req.tags,
            change_reason=req.change_reason,
            explicit_user_confirmation=False,
            queue_approval_if_protected=True,
            actor="api_client",
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_memory_note(res.memory)
        return res.model_dump()

    @app.post("/api/v1/memories/{memory_id}/archive", dependencies=auth_dep, tags=["memories"])
    def archive_memory(memory_id: str, req: ArchiveMemoryRequest) -> dict[str, Any]:
        res = runtime.memories.archive_memory(
            memory_id,
            mode=req.mode,
            reason=req.reason,
            explicit_user_confirmation=False,
            queue_approval_if_protected=True,
            actor="api_client",
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_memory_note(res.memory)
        return res.model_dump()

    @app.post("/api/v1/memories/{memory_id}/rollback", dependencies=auth_dep, tags=["memories"])
    def rollback_memory(memory_id: str, req: RollbackRequest) -> dict[str, Any]:
        res = runtime.memories.rollback_memory(memory_id, req.target_revision, actor="api_client")
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_memory_note(res.memory)
        return res.model_dump()

    @app.post("/api/v1/memories/merge", dependencies=auth_dep, tags=["memories"])
    def merge_memories(req: MergeMemoriesRequest) -> dict[str, Any]:
        raise PermissionDeniedError("合并记忆需在本人桌面确认")

    # ---- Knowledge, Relations, Graph & Conflicts ----
    @app.get("/api/v1/knowledge", dependencies=auth_dep, tags=["knowledge"])
    def list_or_search_knowledge(
        query: str = Query(default=""),
        source_project_id: str | None = Query(default=None),
        knowledge_type: str | None = Query(default=None),
        validation_status: ValidationStatus | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        if query.strip():
            items = runtime.knowledge.search_knowledge(query.strip(), limit=limit)
            if source_project_id:
                items = [k for k in items if k.source_project_id == source_project_id]
            if knowledge_type:
                items = [k for k in items if k.knowledge_type == knowledge_type]
            if validation_status is not None:
                items = [k for k in items if k.validation_status == validation_status]
        else:
            items = runtime.knowledge.list_knowledge(
                source_project_id=source_project_id,
                knowledge_type=knowledge_type,
                validation_status=validation_status,
                limit=limit,
            )
        return {"total_count": len(items), "items": [k.model_dump() for k in items]}

    @app.post(
        "/api/v1/knowledge",
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_dep,
        tags=["knowledge"],
    )
    def create_knowledge(req: CreateKnowledgeRequest) -> dict[str, Any]:
        screen = runtime.screener.screen_text(f"{req.title}\n{req.content}")
        if screen.is_blocked:
            raise SecurityPolicyError(f"检测到敏感凭据特征，拒绝写入知识库: {', '.join(screen.findings)}")
        rec = runtime.knowledge.create_knowledge(
            title=req.title,
            content=req.content,
            knowledge_type=req.knowledge_type,
            source_project_id=req.source_project_id,
            source_asset_ids=req.source_asset_ids,
            source_citations=req.source_citations or [f"api:{req.actor}"],
            core_concepts=req.core_concepts,
            applicable_conditions=req.applicable_conditions,
            limitations=req.limitations,
            confidence=req.confidence,
            validation_status=ValidationStatus.UNVERIFIED,
            actor=req.actor,
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_knowledge_note(rec)
            runtime.vault.refresh_knowledge_map()
        return rec.model_dump()

    @app.get("/api/v1/knowledge/{knowledge_id}", dependencies=auth_dep, tags=["knowledge"])
    def get_knowledge(knowledge_id: str) -> dict[str, Any]:
        rec = runtime.knowledge.get_knowledge(knowledge_id)
        if rec is None:
            raise EntityNotFoundError(f"知识条目不存在: {knowledge_id}")
        return {
            "knowledge": rec.model_dump(),
            "relations": [r.model_dump() for r in runtime.knowledge.list_relations(knowledge_id=knowledge_id)],
            "revisions": [rv.model_dump() for rv in runtime.knowledge.list_revisions(knowledge_id)],
        }

    @app.patch("/api/v1/knowledge/{knowledge_id}", dependencies=auth_dep, tags=["knowledge"])
    def update_knowledge(knowledge_id: str, req: UpdateKnowledgeRequest) -> dict[str, Any]:
        rec = runtime.knowledge.update_knowledge(
            knowledge_id,
            title=req.title,
            content=req.content,
            knowledge_type=req.knowledge_type,
            source_citations=req.source_citations,
            core_concepts=req.core_concepts,
            applicable_conditions=req.applicable_conditions,
            limitations=req.limitations,
            confidence=req.confidence,
            validation_status=req.validation_status,
            change_reason=req.change_reason,
            actor=req.actor,
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_knowledge_note(rec)
        return rec.model_dump()

    @app.post("/api/v1/knowledge/{knowledge_id}/rollback", dependencies=auth_dep, tags=["knowledge"])
    def rollback_knowledge(knowledge_id: str, req: RollbackRequest) -> dict[str, Any]:
        rec = runtime.knowledge.rollback_knowledge(knowledge_id, req.target_revision, actor=req.actor)
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.write_knowledge_note(rec)
        return rec.model_dump()

    @app.post(
        "/api/v1/knowledge/links",
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_dep,
        tags=["knowledge"],
    )
    def create_knowledge_link(req: LinkKnowledgeRequest) -> dict[str, Any]:
        rel = runtime.knowledge.link_knowledge(
            source_knowledge_id=req.source_knowledge_id,
            target_knowledge_id=req.target_knowledge_id,
            relation_type=req.relation_type,
            evidence=req.evidence,
            confidence=req.confidence,
            actor=req.actor,
        )
        if runtime.config.settings.obsidian.auto_sync_on_write:
            runtime.vault.refresh_knowledge_map()
        return rel.model_dump()

    @app.get("/api/v1/graph", dependencies=auth_dep, tags=["graph"])
    def get_knowledge_graph(
        center_id: str | None = Query(default=None),
        depth: int = Query(default=2, ge=1, le=5),
        include_projects: bool = Query(default=True),
        include_memories: bool = Query(default=True),
        include_sources: bool = Query(default=False),
        max_nodes: int = Query(default=150, ge=10, le=500),
    ) -> dict[str, Any]:
        snap = runtime.graph.build_graph(
            center_id=center_id,
            depth=depth,
            include_projects=include_projects,
            include_memories=include_memories,
            include_sources=include_sources,
            max_nodes=max_nodes,
        )
        return {**snap.model_dump(), "mermaid": runtime.graph.render_mermaid(snap)}

    @app.get("/api/v1/conflicts", dependencies=auth_dep, tags=["graph"])
    def list_conflicts(
        conflict_status: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = runtime.knowledge.list_conflicts(status=conflict_status, limit=limit)
        return {"total_count": len(items), "items": [c.model_dump() for c in items]}

    @app.post("/api/v1/conflicts/{conflict_id}/resolve", dependencies=auth_dep, tags=["graph"])
    def resolve_conflict(conflict_id: str, req: ResolveConflictRequest) -> dict[str, Any]:
        rec = runtime.knowledge.resolve_conflict(
            conflict_id,
            resolution_note=req.resolution_note,
            status=req.status,
            actor=req.actor,
        )
        return rec.model_dump()

    # ---- LLM Wiki & Vault ----
    @app.post("/api/v1/wiki/ingest", dependencies=auth_dep, tags=["wiki"])
    def wiki_ingest(req: WikiIngestRequest) -> dict[str, Any]:
        if req.project_dir:
            return runtime.wiki.ingest_project_directory(
                req.project_dir,
                project_name=req.title,
                use_ai=req.use_ai,
                preferred_provider=req.preferred_provider,
                actor=req.actor,
            )
        if req.chat_file_path:
            results = runtime.wiki.ingest_chat_file(
                req.chat_file_path,
                project_id=req.project_id,
                use_ai=req.use_ai,
                preferred_provider=req.preferred_provider,
                extract_memories=req.extract_memories,
                actor=req.actor,
            )
            return {"count": len(results), "items": [r.model_dump() for r in results]}
        if req.file_path:
            res = runtime.wiki.ingest_file(
                req.file_path,
                project_id=req.project_id,
                use_ai=req.use_ai,
                preferred_provider=req.preferred_provider,
                extract_memories=req.extract_memories,
                actor=req.actor,
            )
            return res.model_dump()
        if req.html_content:
            res = runtime.wiki.ingest_html(
                req.html_content,
                url=req.url or "",
                title=req.title or "Web Clip",
                project_id=req.project_id,
                use_ai=req.use_ai,
                preferred_provider=req.preferred_provider,
                extract_memories=req.extract_memories,
                actor=req.actor,
            )
            return res.model_dump()
        if req.url:
            res = runtime.wiki.ingest_url(
                req.url,
                project_id=req.project_id,
                use_ai=req.use_ai,
                preferred_provider=req.preferred_provider,
                extract_memories=req.extract_memories,
                actor=req.actor,
            )
            return res.model_dump()
        if req.text:
            res = runtime.wiki.ingest_text(
                title=req.title or "未命名笔记",
                text=req.text,
                project_id=req.project_id,
                use_ai=req.use_ai,
                preferred_provider=req.preferred_provider,
                extract_memories=req.extract_memories,
                actor=req.actor,
            )
            return res.model_dump()
        raise ValidationError("wiki/ingest 必须提供 text、file_path、url、html_content、chat_file_path 或 project_dir 之一")

    @app.post("/api/v1/wiki/process-inbox", dependencies=auth_dep, tags=["wiki"])
    def wiki_process_inbox(use_ai: bool = Query(default=True)) -> dict[str, Any]:
        return runtime.wiki.process_inbox(use_ai=use_ai, actor="api_client")

    @app.get("/api/v1/sources/materials", dependencies=auth_dep, tags=["wiki"])
    def list_source_materials(
        material_status: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = runtime.wiki.list_source_materials(status=material_status, limit=limit)
        return {"total_count": len(items), "items": [s.model_dump() for s in items]}

    @app.get("/api/v1/vault/status", dependencies=auth_dep, tags=["vault"])
    def get_vault_status() -> dict[str, Any]:
        return runtime.vault.get_vault_status().model_dump()

    @app.post("/api/v1/vault/sync", dependencies=auth_dep, tags=["vault"])
    def sync_vault() -> dict[str, Any]:
        imp = runtime.vault.sync_from_vault(actor="obsidian_sync")
        exp = runtime.vault.sync_all_to_vault()
        return {
            "imported_from_vault": imp.imported_from_vault,
            "conflicts_detected": imp.conflicts_detected,
            "conflict_paths": imp.conflict_paths,
            "exported_knowledge": exp.exported_knowledge,
            "exported_memories": exp.exported_memories,
            "exported_projects": exp.exported_projects,
        }

    # ---- Reviews, Agents, Approvals, Automation & AI Model Switching ----
    @app.post("/api/v1/reviews/daily", dependencies=auth_dep, tags=["reviews"])
    def generate_daily_review(req: ReviewGenerateRequest) -> dict[str, Any]:
        rep = runtime.reviews.generate_daily_summary(target_date=req.target_date, actor=req.actor)
        vpath = runtime.vault.write_review_note(rep) if req.save_to_vault else ""
        return {**rep.model_dump(), "vault_note_path": vpath or rep.vault_note_path}

    @app.post("/api/v1/reviews/weekly", dependencies=auth_dep, tags=["reviews"])
    def generate_weekly_review(req: ReviewGenerateRequest) -> dict[str, Any]:
        rep = runtime.reviews.generate_weekly_review(end_date=req.end_date, days=req.days, actor=req.actor)
        vpath = runtime.vault.write_review_note(rep) if req.save_to_vault else ""
        return {**rep.model_dump(), "vault_note_path": vpath or rep.vault_note_path}

    @app.get("/api/v1/reviews", dependencies=auth_dep, tags=["reviews"])
    def list_reviews(
        review_type: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        items = runtime.reviews.list_reports(review_type=review_type, limit=limit)
        return {"total_count": len(items), "items": [r.model_dump() for r in items]}

    @app.get("/api/v1/agents/sessions", dependencies=auth_dep, tags=["agents"])
    def list_agent_sessions(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        rows = runtime.db.query_all(
            "SELECT * FROM agent_sessions ORDER BY started_at DESC LIMIT ?", (limit,)
        )
        return {"total_count": len(rows), "items": [dict(r) for r in rows]}

    @app.get("/api/v1/approvals", dependencies=auth_dep, tags=["approvals"])
    def list_approvals(
        approval_status: str | None = Query(default="pending", alias="status"),
    ) -> dict[str, Any]:
        items = runtime.memories.list_pending_approvals(status=approval_status)
        return {"total_count": len(items), "items": [a.model_dump() for a in items]}

    @app.post("/api/v1/approvals/{approval_id}/decide", dependencies=auth_dep, tags=["approvals"])
    def decide_approval(approval_id: str, req: ApprovalDecisionRequest) -> dict[str, Any]:
        rec = runtime.memories.decide_approval(
            approval_id,
            decision=req.decision,
            note=req.note,
            actor="api_client",
        )
        return rec.model_dump()

    @app.get("/api/v1/automation/rules", dependencies=auth_dep, tags=["automation"])
    def list_automation_rules() -> dict[str, Any]:
        rules = runtime.automation.list_rules()
        return {"total_count": len(rules), "items": [r.model_dump() for r in rules]}

    @app.post("/api/v1/automation/tick", dependencies=auth_dep, tags=["automation"])
    def run_automation_tick(force_all: bool = Query(default=False)) -> dict[str, Any]:
        return runtime.automation.run_due_rules(force_all=force_all, actor="api_client").model_dump()

    @app.post("/api/v1/ai/switch-model", dependencies=auth_dep, tags=["ai"])
    def switch_ai_model(req: SwitchModelRequest) -> dict[str, Any]:
        return runtime.ai_gateway.switch_provider_model(req.provider, req.model, actor=req.actor)

    return app
