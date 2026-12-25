"""Project Memory OS 核心领域模型与数据传输对象（Pydantic v2）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    PAUSED = "paused"
    COMPLETED = "completed"
    DEPRECATED = "deprecated"


class ProjectOrigin(StrEnum):
    LOCAL = "local"
    GITHUB = "github"
    AGENT = "agent"
    MANUAL = "manual"
    MIXED = "mixed"


class AssetType(StrEnum):
    SOURCE_CODE = "source_code"
    REUSABLE_COMPONENT = "reusable_component"
    AI_PROMPT = "ai_prompt"
    AGENT_WORKFLOW = "agent_workflow"
    MCP_CONFIG = "mcp_config"
    MODEL_WEIGHTS = "model_weights"
    MODEL_3D = "model_3d"
    RENDER_OUTPUT = "render_output"
    IMAGE = "image"
    VIDEO = "video"
    SVG = "svg"
    DESIGN_ASSET = "design_asset"
    DOCUMENT = "document"
    SCRIPT = "script"
    DEPLOYMENT_CONFIG = "deployment_config"
    ML_EXPERIMENT = "ml_experiment"
    ARCHITECTURE = "architecture"
    TECHNICAL_SOLUTION = "technical_solution"
    TROUBLESHOOTING = "troubleshooting"
    OTHER = "other"


class SourceType(StrEnum):
    LOCAL_DIRECTORY = "local_directory"
    GITHUB_REPO = "github_repo"
    AGENT_SUBMISSION = "agent_submission"
    MANUAL_IMPORT = "manual_import"
    FIGMA = "figma"
    OTHER = "other"


class ValidationStatus(StrEnum):
    CANDIDATE = "candidate"
    UNVERIFIED = "unverified"
    PARTIALLY_VERIFIED = "partially_verified"
    VERIFIED = "verified"
    DEPRECATED = "deprecated"
    REJECTED = "rejected"


class SecurityClassification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    RESTRICTED = "restricted"
    SENSITIVE_EXCLUDED = "sensitive_excluded"


class ImportMode(StrEnum):
    REFERENCE = "reference"
    MANAGED_COPY = "managed_copy"


class RelationType(StrEnum):
    DEPENDS_ON = "depends_on"
    DERIVED_FROM = "derived_from"
    USED_BY = "used_by"
    REFERENCES = "references"
    SUPERSEDES = "supersedes"
    PART_OF = "part_of"
    RELATED_TO = "related_to"
    TEST_FOR = "test_for"
    DOC_FOR = "doc_for"


class Project(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    description: str = ""
    project_type: str = "general"
    tech_stack: list[str] = Field(default_factory=list)
    status: ProjectStatus = ProjectStatus.ACTIVE
    origin: ProjectOrigin = ProjectOrigin.LOCAL
    goals: str = ""
    plan_summary: str = ""
    progress_summary: str = ""
    technical_notes: str = ""
    retrospective: str = ""
    vault_note_path: str = ""
    created_at: str
    updated_at: str


class AssetVersion(BaseModel):
    """不可变资产版本模型。"""

    model_config = ConfigDict(frozen=True)

    id: str
    asset_id: str
    version_number: int = Field(ge=1)
    content_hash: str
    storage_uri: str
    file_size: int = Field(ge=0)
    created_at: str
    change_description: str = ""


class AssetTag(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    asset_id: str
    tag: str
    category: str = "general"


class AssetRelation(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_asset_id: str
    target_asset_id: str
    relation_type: RelationType


class RelatedAssetInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset_id: str
    asset_name: str
    asset_type: AssetType
    relation_type: RelationType
    direction: str  # "outgoing" | "incoming"


class Asset(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    project_id: str | None = None
    name: str
    description: str = ""
    asset_type: AssetType
    source_id: str | None = None
    source_type: SourceType
    source_location: str = ""
    storage_location: str = ""
    content_hash: str
    validation_status: ValidationStatus = ValidationStatus.UNVERIFIED
    reusability_score: float = Field(default=0.0, ge=0.0, le=100.0)
    user_rating: int | None = Field(default=None, ge=1, le=5)
    user_attitude_note: str = ""
    rated_at: str | None = None
    security_classification: SecurityClassification = SecurityClassification.INTERNAL
    usage_instructions: str = ""
    current_version: int = Field(default=1, ge=1)
    created_at: str
    updated_at: str
    tags: list[AssetTag] = Field(default_factory=list)


class AssetImportResult(BaseModel):
    """资产导入结果，显式暴露内容去重与 CAS 存储状态。"""

    model_config = ConfigDict(frozen=True)

    asset: Asset
    version: AssetVersion
    is_duplicate_content: bool
    duplicate_asset_ids: list[str] = Field(default_factory=list)
    stored_in_cas: bool
    cas_deduplicated: bool


class VersionAddResult(BaseModel):
    """新增资产版本操作结果。"""

    model_config = ConfigDict(frozen=True)

    asset: Asset
    version: AssetVersion
    created_new_version: bool
    is_duplicate_content: bool
    stored_in_cas: bool
    cas_deduplicated: bool
    validation_reset: bool


class PathHealthReport(BaseModel):
    """原始文件路径追踪与断链检测报告。"""

    model_config = ConfigDict(frozen=True)

    asset_id: str
    asset_name: str
    source_location: str
    exists: bool
    is_broken: bool
    hash_matches_current: bool | None = None
    actual_hash: str | None = None
    managed_copy_available: bool = False


class AuditLogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    actor: str
    action: str
    target_type: str
    target_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str


class ProjectSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    project_type: str
    status: ProjectStatus


class ReusabilityInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: float
    tier: str


class VersionSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    version_id: str
    version_number: int
    content_hash: str
    file_size: int
    storage_uri: str
    created_at: str
    change_description: str = ""


class SearchQuery(BaseModel):
    """Phase 1 多维与全文检索查询条件（含 v2.1+ 分面与作用域扩展）。"""

    text: str | None = None
    exact_id: str | None = None
    content_hash: str | None = None
    exact_name: str | None = None
    filename: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    tags: list[str] = Field(default_factory=list)
    any_tags: list[str] = Field(default_factory=list)
    exclude_tags: list[str] = Field(default_factory=list)
    match_all_tags: bool = True
    asset_type: AssetType | None = None
    validation_status: ValidationStatus | None = None
    min_reusability_score: float | None = Field(default=None, ge=0.0, le=100.0)
    min_user_rating: int | None = Field(default=None, ge=1, le=5)
    max_user_rating: int | None = Field(default=None, ge=1, le=5)
    only_rated: bool = False
    exclude_restricted: bool = False
    exclude_caution: bool = False
    require_version_verified: bool = False
    related_to_asset_id: str | None = None
    scope: str | None = None  # "curated" | "ppt_library" | "all" | None
    facet: str | None = None  # AssetFacet value
    sort_by: str = "relevance"  # "relevance" | "updated" | "reusability" | "rating" | "verified" | "name"
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class SearchResultItem(BaseModel):
    """符合规范第 10 节的结构化检索返回条目（覆盖全部 10 项必需信息）。"""

    model_config = ConfigDict(frozen=True)

    asset_id: str
    asset_name: str
    description: str = ""
    project: ProjectSummary | None = None
    asset_type: AssetType
    validation_status: ValidationStatus
    reusability_info: ReusabilityInfo
    user_rating: int | None = Field(default=None, ge=1, le=5)
    user_attitude_note: str = ""
    rated_at: str | None = None
    source_location: str
    storage_location: str = ""
    version: VersionSummary
    related_assets: list[RelatedAssetInfo] = Field(default_factory=list)
    usage_instructions: str = ""
    tags: list[str] = Field(default_factory=list)
    categorized_tags: list[str] = Field(default_factory=list)
    match_reasons: list[str] = Field(default_factory=list)
    rank_score: float = 0.0
    source_path_exists: bool | None = None


class SearchResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_count: int
    items: list[SearchResultItem] = Field(default_factory=list)
    query: SearchQuery
    facet_counts: dict[str, int] = Field(default_factory=dict)
    top_tags: list[dict[str, Any]] = Field(default_factory=list)
