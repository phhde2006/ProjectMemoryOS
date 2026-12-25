"""本地 REST API 请求与响应 Pydantic v2 Schema 定义（规范第 13 节）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.classification.validation_manager import (
    ValidationEvidenceType,
    ValidationOutcome,
    ValidationRecord,
)
from app.core.job_manager import JobRecord, JobType
from app.core.models import (
    Asset,
    AssetType,
    AssetVersion,
    ImportMode,
    Project,
    ProjectOrigin,
    ProjectStatus,
    SearchQuery,
    SearchResponse,
    SecurityClassification,
    SourceType,
    ValidationStatus,
)


class HealthResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str = "ok"
    app_name: str
    version: str
    timestamp: str


class CreateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    project_type: str = "general"
    tech_stack: list[str] = Field(default_factory=list)
    status: ProjectStatus = ProjectStatus.ACTIVE
    origin: ProjectOrigin = ProjectOrigin.LOCAL
    actor: str = "api_client"


class ProjectListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_count: int
    items: list[Project]


class CreateAssetRequest(BaseModel):
    """创建资产请求：支持只读导入本地文件路径，或提交托管文本内容。"""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=300)
    project_id: str | None = None
    asset_type: AssetType = AssetType.OTHER
    description: str = ""
    source_type: SourceType = SourceType.MANUAL_IMPORT
    source_location: str = ""
    file_path: str | None = None
    content: str | None = None
    import_mode: ImportMode = ImportMode.MANAGED_COPY
    reusability_score: float = Field(default=0.0, ge=0.0, le=100.0)
    user_rating: int | None = Field(default=None, ge=1, le=5)
    user_attitude_note: str = Field(default="", max_length=2000)
    security_classification: SecurityClassification = SecurityClassification.INTERNAL
    usage_instructions: str = ""
    tags: list[str] = Field(default_factory=list)
    change_description: str = "API 提交导入"
    actor: str = "api_client"

    @model_validator(mode="after")
    def _validate_source_payload(self) -> CreateAssetRequest:
        has_file = bool(self.file_path and self.file_path.strip())
        has_content = self.content is not None
        if not has_file and not has_content:
            raise ValueError("必须提供 file_path 或 content 之一")
        if has_file and has_content:
            raise ValueError("file_path 与 content 不能同时提供")
        if has_content and not (self.name and self.name.strip()):
            raise ValueError("使用 content 提交资产时必须提供 name")
        return self


class AssetCreateResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset: Asset
    version: AssetVersion
    is_duplicate_content: bool
    duplicate_asset_ids: list[str] = Field(default_factory=list)
    stored_in_cas: bool
    cas_deduplicated: bool


class UpdateAssetMetadataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    project_id: str | None = None
    asset_type: AssetType | None = None
    reusability_score: float | None = Field(default=None, ge=0.0, le=100.0)
    user_rating: int | None = Field(default=None, ge=1, le=5)
    user_attitude_note: str | None = Field(default=None, max_length=2000)
    clear_user_rating: bool = False
    security_classification: SecurityClassification | None = None
    usage_instructions: str | None = None
    add_tags: list[str] = Field(default_factory=list)
    remove_tags: list[str] = Field(default_factory=list)
    replace_tags: list[str] | None = None
    actor: str = "api_client"


class UpdateAssetTagsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    add_tags: list[str] = Field(default_factory=list)
    remove_tags: list[str] = Field(default_factory=list)
    replace_tags: list[str] | None = None
    default_category: str = "general"
    actor: str = "api_client"


class RateAssetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_rating: int | None = Field(default=None, ge=1, le=5)
    user_attitude_note: str | None = Field(default=None, max_length=2000)
    clear_rating: bool = False
    actor: str = "api_client"


class AssetListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_count: int
    items: list[Asset]


class RecordValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_version_id: str | None = None
    expected_content_hash: str | None = None
    validation_type: ValidationEvidenceType
    result: ValidationOutcome
    evidence_uri: str = ""
    environment: str = ""
    details: str = ""
    actor: str = "api_client"


class ValidationSubmitResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: ValidationRecord
    asset_id: str
    asset_version_id: str
    computed_status: ValidationStatus


class VersionListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset_id: str
    versions: list[AssetVersion]


class SourceScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str | None = None
    incremental: bool = True
    idempotency_key: str | None = None
    actor: str = "api_client"


class NotionSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_sync: bool = False
    idempotency_key: str | None = None
    actor: str = "api_client"


class JobSubmitResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: str
    job_type: JobType
    status: str
    job: JobRecord


class JobListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_count: int
    items: list[JobRecord]


class SyncStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    notion_credential_configured: bool
    notion_sync_module_status: str
    total_sync_records: int
    by_status: dict[str, int] = Field(default_factory=dict)
    last_synced_at: str | None = None


class SystemStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_name: str
    version: str
    environment: str
    project_count: int
    asset_count: int
    verified_asset_count: int
    unverified_asset_count: int
    knowledge_count: int
    registered_source_count: int
    active_job_count: int
    pending_candidate_count: int
    applied_migrations: list[str]
    credentials_status: dict[str, dict[str, Any]]
    job_worker_running: bool
    file_monitor_running: bool


class SearchAPIResponse(SearchResponse):
    """直接复刻规范 SearchResponse 10 项字段。"""


# =============================================================================
# v2.0 Personal Memory OS REST API Schemas
# =============================================================================


class UpdateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    project_type: str | None = None
    tech_stack: list[str] | None = None
    status: ProjectStatus | None = None
    goals: str | None = None
    plan_summary: str | None = None
    progress_summary: str | None = None
    technical_notes: str | None = None
    retrospective: str | None = None
    actor: str = "api_client"


class CreateMemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=200)
    content: str = Field(min_length=1, max_length=8000)
    category: str = Field(min_length=1)
    source_id: str = ""
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    verification_status: str = "unconfirmed"
    related_memory_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    expires_at: str | None = None
    explicit_user_confirmation: bool = False
    actor: str = "api_client"


class UpdateMemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    content: str | None = None
    category: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    verification_status: str | None = None
    expiration_status: str | None = None
    related_memory_ids: list[str] | None = None
    tags: list[str] | None = None
    change_reason: str = "API 更新记忆"
    explicit_user_confirmation: bool = False
    actor: str = "api_client"


class ArchiveMemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "archived"
    reason: str = "API 归档记忆"
    explicit_user_confirmation: bool = False
    actor: str = "api_client"


class RollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_revision: int = Field(ge=1)
    actor: str = "api_client"


class MergeMemoriesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_id: str = Field(min_length=1)
    duplicate_ids: list[str] = Field(min_length=1)
    merged_content: str | None = None
    reason: str = "合并重复记忆"
    actor: str = "user"


class CreateKnowledgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=30000)
    knowledge_type: str = "concept"
    source_project_id: str | None = None
    source_asset_ids: list[str] = Field(default_factory=list)
    source_citations: list[str] = Field(default_factory=list)
    core_concepts: list[str] = Field(default_factory=list)
    applicable_conditions: str = ""
    limitations: str = ""
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    actor: str = "api_client"


class UpdateKnowledgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    content: str | None = None
    knowledge_type: str | None = None
    source_citations: list[str] | None = None
    core_concepts: list[str] | None = None
    applicable_conditions: str | None = None
    limitations: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    validation_status: ValidationStatus | None = None
    change_reason: str = "API 更新知识笔记"
    actor: str = "api_client"


class LinkKnowledgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_knowledge_id: str = Field(min_length=1)
    target_knowledge_id: str = Field(min_length=1)
    relation_type: str = Field(min_length=1)
    evidence: str = Field(min_length=4, max_length=1000)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    actor: str = "api_client"


class ResolveConflictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_note: str = Field(min_length=1, max_length=1000)
    status: str = "resolved"
    actor: str = "user"


class WikiIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    text: str | None = None
    file_path: str | None = None
    url: str | None = None
    html_content: str | None = None
    chat_file_path: str | None = None
    project_dir: str | None = None
    project_id: str | None = None
    use_ai: bool = True
    preferred_provider: str | None = None
    extract_memories: bool = False
    actor: str = "api_client"


class ReviewGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_date: str | None = None
    end_date: str | None = None
    days: int = Field(default=7, ge=1, le=90)
    save_to_vault: bool = True
    actor: str = "api_client"


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(min_length=1)
    note: str = ""
    actor: str = "user"


class SwitchModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    actor: str = "user"


__all__ = [
    "ApprovalDecisionRequest",
    "ArchiveMemoryRequest",
    "AssetCreateResponse",
    "AssetListResponse",
    "CreateAssetRequest",
    "CreateKnowledgeRequest",
    "CreateMemoryRequest",
    "CreateProjectRequest",
    "HealthResponse",
    "JobListResponse",
    "JobSubmitResponse",
    "LinkKnowledgeRequest",
    "MergeMemoriesRequest",
    "NotionSyncRequest",
    "ProjectListResponse",
    "RecordValidationRequest",
    "ResolveConflictRequest",
    "ReviewGenerateRequest",
    "RollbackRequest",
    "SearchAPIResponse",
    "SearchQuery",
    "SourceScanRequest",
    "SwitchModelRequest",
    "SyncStatusResponse",
    "SystemStatusResponse",
    "UpdateAssetMetadataRequest",
    "UpdateKnowledgeRequest",
    "UpdateMemoryRequest",
    "UpdateProjectRequest",
    "ValidationSubmitResponse",
    "VersionListResponse",
    "WikiIngestRequest",
]
