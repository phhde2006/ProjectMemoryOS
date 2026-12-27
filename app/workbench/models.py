"""工作面 HTTP 契约，字段收紧参见 FRONTEND_CREATIVE_DESIGN_SPEC §7。"""

from datetime import date
from app.api.schemas import HealthResponse as HealthResponse, SyncStatusResponse as SyncStatusResponse
from typing import Annotated, Generic, Literal, TypeVar
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from app.core.models import AssetType, ProjectStatus, ValidationStatus
from app.core.job_manager import JobStatus, JobType
from app.memory.models import MemoryCategory, MemoryExpirationStatus, MemoryVerificationStatus
from app.memory.people_manager import RelationshipType
from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.classification.knowledge_manager import KnowledgeRelationType
from app.mcp.permissions import MCPPermissionLevel


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Patch(Data):
    @model_validator(mode="after")
    def verify_delta(self):
        fields = self.model_fields_set - {"reason"}
        if not fields or any(getattr(self, k) is None for k in fields):
            raise ValueError("请提供至少一项有效改动，不能传 null")
        return self


Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,96}$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
Unit = Annotated[float, Field(ge=0, le=1)]
Count = Annotated[int, Field(ge=0)]
Rev = Annotated[int, Field(ge=1)]
Time = AwareDatetime
Kind = Literal["project", "asset", "memory", "knowledge", "person", "source"]
Provider = Literal["openai", "gemini"]
Mirror = Literal["pending", "synced", "conflict", "failed", "off"]
T = TypeVar("T")


class Page(Data, Generic[T]):
    items: list[T]
    total: Count
    next_cursor: str | None
    as_of: Time


class Item(Data):
    id: Id
    rev: Rev


class Fault(Data):
    code: Id
    message: str
    request_id: Id
    retryable: bool
    field: str | None = None
    current_rev: Rev | None = None


class Receipt(Data):
    request_id: Id
    state: Literal["pending", "committed", "rejected", "unknown"]
    target_id: Id | None = None
    result_rev: Rev | None = None
    job_ids: list[Id] = []
    code: Id | None = None


class Change(Data):
    target_id: Id
    rev: Rev
    mirror: Mirror
    affected_ids: list[Id] = []


class Ticket(Data):
    job_id: Id
    job_type: JobType
    status: JobStatus


class Revision(Data):
    number: Rev
    at: Time
    author: str
    reason: str
    operation: str


class Excerpt(Data):
    source_id: Id | None
    label: str
    locator: str
    quote: str | None
    state: Literal["available", "missing", "redacted"]


class Hello(Data):
    protocol: Literal[1]
    build: Name


class Session(Data):
    protocol: Literal[1]
    expires_at: Time
    app_version: str
    capabilities: list[Id]
    event_watermark: Count
    worker_ready: bool


class Closed(Data):
    closed: Literal[True]


class Hit(Data):
    kind: Kind
    id: Id
    label: str
    hint: str
    version_id: Id | None = None


class Mark(Data):
    id: Id
    kind: Literal["project", "memory", "asset_group", "people_group"]
    label: str
    n: Rev
    weight: Unit
    slot: Count
    filter_keys: list[Id] = []


class MemoryCounts(Data):
    unverified: Count
    approvals: Count


class RecentWork(Data):
    project_type: str = "general"
    id: Id
    label: str
    updated_at: Time
    progress: str
    next_action: str


class OrbitProject(RecentWork):
    kind: Literal["project"]
    status: ProjectStatus


class Orrery(MemoryCounts):
    project_total: Count = 0
    as_of: Time
    watermark: Count
    identity: Hit | None
    goal: Hit | None
    marks: list[Mark] = Field(max_length=36)
    recent: Hit | None
    recent_work: list[RecentWork] = Field(max_length=4)
    orbit_projects: list[OrbitProject] = Field(default_factory=list, max_length=4)
    orbit_from_history: bool = False
    conflicts: Count
    inbox: Count | None


class Find(Data):
    text: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    kinds: list[Kind] = []
    limit: int = Field(7, ge=1, le=20)


class ProjectIn(Data):
    name: Name
    description: str = ""
    project_type: Name = "general"
    tech_stack: list[Name] = []
    status: ProjectStatus = ProjectStatus.ACTIVE


class CreateProject(ProjectIn):
    progress_summary: str = Field("", max_length=2000)
    plan_summary: str = Field("", max_length=500)


class ProjectPatch(Patch):
    name: Name | None = None
    description: str | None = None
    status: ProjectStatus | None = None
    tech_stack: list[Name] | None = None
    project_type: Name | None = None
    goals: str | None = None
    plan_summary: str | None = None
    progress_summary: str | None = None
    technical_notes: str | None = None
    retrospective: str | None = None


ArchiveSource = Literal["codex", "antigravity", "claude", "local"]


class DirectoryRow(RecentWork):
    status: ProjectStatus
    archive_sources: list[ArchiveSource]


class Directory(Data):
    items: list[DirectoryRow]
    total: Count
    all_count: Count
    archive_counts: dict[ArchiveSource, Count]
    archive_health: dict[Literal["codex", "antigravity", "claude", "links"], Literal["ok", "partial", "unavailable"]]
    page: Rev
    counts: dict[str, Count]
    types: list[str]


class EditedProjectField(Data):
    field: Literal["progress_summary", "plan_summary"]
    before: str
    after: str


class EditEvent(Data):
    at: Time
    actor: str
    fields: list[str]
    changes: list[EditedProjectField]


class Book(ProjectIn, Item):
    created_at: Time
    origin: str
    memories: list[Hit] = []
    assets: list[Hit] = []
    links: list[Hit] = []
    reviews: list[Hit] = []
    timeline: list[EditEvent] = []
    protected_fields: list[str] = []
    goals: str
    plan_summary: str
    progress_summary: str
    technical_notes: str
    retrospective: str
    updated_at: Time
    related: list[Hit]
    mirror: Mirror


class MemoryIn(Data):
    title: str = Field("", max_length=200)
    content: str = Field(min_length=1, max_length=8000)
    category: MemoryCategory
    source_id: Id | None = None
    verification_status: Literal["unconfirmed", "source_backed"] = "unconfirmed"
    confidence: Unit = 0.7
    related_memory_ids: list[Id] = []
    tags: list[Name] = []
    expires_at: Time | None = None

    @model_validator(mode="after")
    def check_source(self):
        if self.verification_status == "source_backed" and not self.source_id:
            raise ValueError("有材料支持的记忆必须关联来源")
        return self


class MemoryPatch(Patch):
    title: str | None = Field(None, max_length=200)
    content: str | None = Field(None, min_length=1, max_length=8000)
    category: MemoryCategory | None = None
    tags: list[Name] | None = None
    related_memory_ids: list[Id] | None = None
    reason: Note


class MemoryCard(Item):
    reviewed: bool = False
    title: str
    category: MemoryCategory
    verification_status: MemoryVerificationStatus
    verification_grade: Literal["A", "B", "C", "D"]
    expiration_status: MemoryExpirationStatus
    confidence: Unit
    updated_at: Time


class MemoryFile(MemoryCard):
    evidence_assets: list[Hit] = []
    content: str
    source: Excerpt
    tags: list[str]
    expires_at: Time | None
    related: list[Hit]
    revisions: list[Revision]
    impacted: list[Hit]


class Confirm(Data):
    intent: Literal["confirm_this_memory"]
    reason: Note


class LocalReview(Data):
    action: Literal["check", "downgrade", "restore"]
    reason: Note


class Retire(Data):
    mode: Literal["archived", "expired", "revoked"]
    reason: Note


class Rollback(Data):
    target_revision: Rev
    reason: Note


class Compare(Data):
    id: Id
    rev: Rev


class Merge(Data):
    primary_id: Id
    duplicates: list[Compare] = Field(min_length=1, max_length=10)
    reason: Note


class Applied(Change):
    grade: Literal["A", "B", "C", "D"]
    operation: str


class Waiting(Data):
    approval_id: Id
    target_id: Id
    status: Literal["pending"]
    base_rev: Rev


class ReviewItem(Item):
    target_id: Id
    base_rev: Rev | None
    status: Literal["pending", "approved", "rejected"]
    action_type: str
    summary: str
    requested_by: str
    created_at: Time
    can_approve: bool


class Diff(Data):
    field: str
    before: str
    after: str


class Supplement(Data):
    note: Note


class ReviewDetail(ReviewItem):
    target_title: str = ""
    reason: str = ""
    decision_note: str = ""
    changes: list[Diff]
    source: Excerpt


class Decision(Data):
    decision: Literal["approved", "rejected"]
    note: str = Field("", max_length=1000)


class Decided(Data):
    approval: ReviewItem
    applied: Applied | None


class Snapshot(Data):
    revision: Revision
    title: str
    content: str
    source: Excerpt
    grade: Literal["A", "B", "C", "D"] | None


Facet = Literal[
    "skill_code",
    "paper_chart",
    "svg",
    "model_3d",
    "image",
    "design_pack",
    "slides",
    "data_doc",
    "video",
    "model",
    "skill",
    "other",
]
PreviewKind = Literal["raster", "excerpt", "none"]


class TagItem(Data):
    id: Id
    tag: str
    category: str
    label: str


class Tile(Item):
    name: str
    asset_type: AssetType
    facet: Facet
    skill_scope: str | None = None
    skill_intro: str | None = None
    project_id: Id | None
    version_id: Id
    version_number: Rev
    validation_status: ValidationStatus
    user_rating: int | None = Field(default=None, ge=1, le=5)
    user_attitude_note: str = ""
    preview: PreviewKind
    updated_at: Time


class Specimen(Tile):
    description: str
    tags: list[str]
    tag_items: list[TagItem] = Field(default_factory=list)
    usage_instructions: str
    rated_at: Time | None = None
    related: list[Hit]
    project_name: str | None = None
    citation_count: Count = 0
    outdated_count: Count = 0
    outdated_versions: list[Rev] = Field(default_factory=list)
    protected_fields: list[str] = Field(default_factory=list)


class AssetPatch(Patch):
    name: Name | None = None
    description: str | None = None
    usage_instructions: str | None = None
    user_rating: int | None = Field(None, strict=True, ge=1, le=5)
    user_attitude_note: str | None = Field(None, max_length=2000)
    clear_user_rating: Annotated[bool, Field(strict=True)] | None = None
    add_tags: list[Name] | None = Field(None, max_length=12)
    remove_tags: list[Name] | None = None
    remove_tag_ids: list[Id] | None = None
    replace_tags: list[Name] | None = Field(None, max_length=12)

    @model_validator(mode="after")
    def check_asset_edits(self):
        if self.clear_user_rating and self.user_rating is not None:
            raise ValueError("不能同时设置和清除评分")
        if self.replace_tags is not None and (self.add_tags or self.remove_tags or self.remove_tag_ids):
            raise ValueError("不能同时替换和增删标签")
        return self


class AssetSource(Data):
    state: Literal["ok", "archive", "missing", "changed", "unavailable"]
    reason: Literal["missing", "blocked", "large", "busy", "archive", "failed"] | None = None
    current_size: Count | None = None
    modified_at: Time | None = None
    initial_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    current_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")] | None = None
    can_open: bool = False
    can_locate: bool = False
    can_folder: bool = False
    can_version: bool = False
    archived_copy: bool = False


class AssetCitation(Data):
    knowledge_id: Id
    knowledge_rev: Rev
    title: str
    version_id: Id | None
    version_number: Rev | None
    position: Count | None
    updated_at: Time


class RepinAsset(Data):
    knowledge_id: Id
    knowledge_rev: Rev
    position: Count
    from_version_id: Id


class AssetRepinned(Data):
    knowledge_id: Id
    knowledge_rev: Rev
    version_id: Id


class Edition(Data):
    id: Id
    version_number: Rev
    file_size: Count
    created_at: Time
    change_description: str
    validation_status: ValidationStatus
    evidence_count: Count
    archived_copy: bool
    preview: PreviewKind
    views: Count


class ProofIn(Data):
    asset_version_id: Id
    validation_type: ValidationEvidenceType
    result: ValidationOutcome
    details: Note
    environment: str = Field("", max_length=200)


class Proof(ProofIn):
    id: Id
    actor: str = "system"
    promotion_eligible: bool = True
    created_at: Time


class Proven(Data):
    record: Proof
    asset_id: Id
    computed_status: ValidationStatus
    rev: Rev


class Reference(Data):
    asset_id: Id
    version_id: Id
    version_number: Rev
    text: str


class PreviewText(Data):
    version_id: Id
    text: str
    truncated: bool


class Preparing(Data):
    state: Literal["rendering"]
    retry_ms: int = Field(ge=250, le=5000)


Closeness = Annotated[int, Field(ge=1, le=5)]


class ProfileFields(Data):
    name: Name
    nickname: str = ""
    organization: str = ""
    role: str = ""
    relationship: str = ""
    relationship_type: RelationshipType = RelationshipType.OTHER
    closeness: Closeness = 3
    how_met: str = ""
    first_met_date: str = ""
    last_contact_date: str = ""
    birthday: str = ""
    contact_info: str = ""
    likes: str = ""
    dislikes: str = ""
    traits: str = ""
    work_preferences: str = ""
    communication_style: str = ""
    notes: str = ""
    tags: list[Name] = []
    related_project_ids: list[Id] = []
    related_memory_ids: list[Id] = []


from pydantic import create_model


def partial_model(source: type[Data]) -> type[Data]:
    return create_model(
        source.__name__ + "Patch",
        __base__=Patch,
        **{
            n: (Annotated[f.annotation | None, *f.metadata] if f.metadata else f.annotation | None, None)
            for n, f in source.model_fields.items()
        },
    )


class ProfileFieldsPatch(partial_model(ProfileFields)):
    needs_review: bool | None = Field(None, strict=True)


class LocalContactFields(Data):
    name: Name
    nickname: str
    image: str


class Person(Item):
    name: str = ""
    display_name: str
    role: str
    organization: str
    relationship_type: RelationshipType | Literal["wechat"]
    closeness: Closeness | None
    needs_review: bool | None = None
    last_contact_date: str
    status: Literal["active", "archived"]
    updated_at: Time


class Back(Person):
    profile: ProfileFields | LocalContactFields
    contact_hidden: bool
    mirror: Mirror


class Contact(Data):
    contact_info: str
    hide_after_seconds: Literal[30]


class Archive(Data):
    archived: bool


class InteractionIn(Data):
    interaction_date: date
    summary: str = Field(min_length=1, max_length=2000)
    channel: Name = "线下见面"
    follow_up: str = Field("", max_length=1000)
    mood: str = Field("", max_length=80)


InteractionInPatch = partial_model(InteractionIn)


class Interaction(InteractionIn, Item):
    person_id: Id
    created_at: Time
    archived: bool


class TimelineChange(Data):
    interaction: Interaction
    person_rev: Rev
    last_contact_date: str
    mirror: Mirror


class Writing(Data):
    title: Name
    content: str = Field(min_length=1, max_length=30000)
    source_citations: list[Note] = Field(min_length=1, max_length=32)
    knowledge_type: Name = "concept"
    core_concepts: list[Name] = []
    applicable_conditions: str = ""
    limitations: str = ""


class NewWriting(Writing):
    source_project_id: Id | None = None
    source_asset_ids: list[Id] = []


class EditWriting(partial_model(Writing)):
    reason: Note


class ArticleHit(Hit):
    source_project_id: Id | None = None
    source_project_name: str | None = None
    updated_at: Time
    rev: Rev
    citation_count: Count
    lead: str
    validation_status: ValidationStatus


class ArticleTask(Item):
    line: Count
    title: str
    text: str
    state: Literal["open", "done", "ignored"]


class TaskChoice(Data):
    line: Count
    action: Literal["done", "ignored", "open"]


class CheckCandidate(Data):
    decision: Literal["verified", "rejected"]


class LinkIn(Data):
    source_knowledge_id: Id
    target_knowledge_id: Id
    relation_type: KnowledgeRelationType
    evidence: str = Field(min_length=4, max_length=1000)
    confidence: Unit = 0.75

    @model_validator(mode="after")
    def reject_self_link(self):
        if self.source_knowledge_id == self.target_knowledge_id:
            raise ValueError("不能把同一条知识连到自身")
        return self


class Edge(Data):
    id: Id
    source_id: Id
    target_id: Id
    relation_type: KnowledgeRelationType
    evidence: str = Field(min_length=4)
    confidence: Unit
    origin: Literal["record", "projection"]
    source: Excerpt | None


class Node(Hit):
    entity_id: Id
    degree: Count
    conflict_ids: list[Id]


class Network(Data):
    nodes: list[Node]
    edges: list[Edge]
    truncated: bool
    missing_evidence_count: Count
    watermark: Count


class Clash(Item):
    a: Hit
    b: Hit
    a_rev: Rev
    b_rev: Rev
    summary: str
    evidence: str
    severity: Literal["low", "medium", "high"]
    status: Literal["open", "resolved", "dismissed"]
    resolution_note: str


class Resolve(Data):
    status: Literal["resolved", "dismissed"]
    resolution_note: Note
    a_rev: Rev
    b_rev: Rev
    choice: Literal["keep", "source", "merge", "explain"] = "explain"
    merged_content: str | None = Field(None, min_length=1, max_length=30000)


class Article(Writing, Item):
    source_citations: list[Note] = Field(default_factory=list)
    source_project_id: Id | None
    facts: list[str]
    inferred_notes: list[str]
    extraction_mode: str
    validation_status: ValidationStatus
    sources: list[Excerpt]
    references: list[Hit] = []
    revisions: list[Revision]
    conflict_ids: list[Id]
    relations: list[Edge]
    mirror: Mirror


class Material(Item):
    title: str
    source_type: str
    state: Literal["inbox", "processing", "processed", "failed", "archived"]
    updated_at: Time


class WikiIn(Data):
    inbox_id: Id | None = None
    title: Name | None = None
    text: str | None = Field(None, min_length=1, max_length=30000)
    project_id: Id | None = None
    use_ai: bool = False
    preferred_provider: Provider | None = None
    extract_memories: bool = False

    @model_validator(mode="after")
    def check_source(self):
        if (self.inbox_id is None) == (self.text is None):
            raise ValueError("请选择一份收件或输入一段文字")
        if self.inbox_id and self.title is not None:
            raise ValueError("收件标题从材料读取")
        if not self.use_ai and (self.preferred_provider is not None or self.extract_memories):
            raise ValueError("本地规则模式不调用模型")
        return self


class Stage(Data):
    step: int = Field(ge=1, le=9)
    state: Literal["waiting", "running", "done", "skipped", "blocked", "failed", "warning"]
    at: Time | None
    code: Id | None = None


class WikiRun(Data):
    job_id: Id
    status: JobStatus
    stages: list[Stage] = Field(min_length=9, max_length=9)
    extraction_mode: Literal["ai_openai", "ai_gemini", "deterministic_offline"] | None
    source_id: Id | None
    knowledge_id: Id | None
    conflict_ids: list[Id]
    candidate_memory_ids: list[Id]
    relation_count: Count
    deduplicated_source: bool


class Period(Data):
    target_date: date | None = None
    end_date: date | None = None
    days: int = Field(7, ge=1, le=90)
    save_to_vault: bool = True


class Report(Data):
    id: Id
    review_type: Literal["daily", "weekly"]
    period_start: date
    period_end: date
    title: str
    summary: str
    mirror: Mirror


RuleId = Literal["rule-vault-sync", "rule-notion-sync", "rule-encrypted-backup"]


class DriveSchedule(Data):
    enabled: Annotated[bool, Field(strict=True)]
    interval_minutes: Annotated[int, Field(strict=True, ge=60, le=10080)]
    backup_scope_rev: Annotated[int, Field(strict=True, ge=1)]


class DriveBackup(Data):
    backup_scope_rev: Annotated[int, Field(strict=True, ge=1)]
    include_inbox_once: Annotated[bool, Field(strict=True)] | None = None
    retry_of: Id | None = None

    @model_validator(mode="after")
    def explicit_once(self):
        if "include_inbox_once" in self.model_fields_set and self.include_inbox_once is None:
            raise ValueError("仅本次范围必须明确选择")
        if "retry_of" in self.model_fields_set and (not self.retry_of or self.include_inbox_once is not None):
            raise ValueError("补传必须指定原任务，不能另选备份范围")
        return self


class DriveReceipt(Data):
    include_private_identity: bool = False
    job_id: Id
    status: JobStatus
    created_at: Time
    updated_at: Time
    completed_at: Time | None
    progress: Unit
    size_bytes: Count | None = None
    backup_id: Id | None = None
    include_inbox: bool
    include_cas: bool
    automatic: bool
    same_connection: bool
    retry_of: Id | None = None
    recovered_at: Time | None = None
    verified_existing: bool = False
    issue_message: str | None = None
    stage: Literal["waiting", "encrypting", "verified", "uploading", "uploaded", "authorization",
                   "verify_failed", "backup_failed", "upload_failed", "cancelled", "failed"]


class DriveView(Data):
    include_private_identity: bool = False
    connected: bool
    available: bool
    reason: str
    rule_id: Literal["rule-google-drive"]
    rev: Rev
    enabled: bool
    automation_enabled: bool
    interval_minutes: int = Field(ge=60, le=10080)
    scope_changed: bool
    next_due_at: Time | None
    last_run_at: Time | None
    last_status: Literal["never_run", "pending", "running", "retry_scheduled", "completed", "failed", "cancelled"]
    last_success_at: Time | None
    active_job_id: Id | None
    include_cas: bool
    include_configs: Literal[False]
    include_inbox: bool
    backup_scope_rev: Rev
    latest: DriveReceipt | None


class ChannelMembership(Data):
    added: Annotated[bool, Field(strict=True)]


class ChannelRun(Data):
    include_inbox_once: Annotated[bool, Field(strict=True)] | None = None
    backup_scope_rev: Annotated[int, Field(strict=True, ge=1)] | None = None

    @model_validator(mode="after")
    def valid_scope(self):
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("备份范围不可为空")
        return self


class Schedule(Patch):
    enabled: Annotated[bool, Field(strict=True)] | None = None
    interval_minutes: Annotated[int, Field(strict=True, ge=5, le=10080)] | None = None
    backup_scope_rev: Annotated[int, Field(strict=True, ge=1)] | None = None


class Lane(Data):
    rule_id: RuleId
    rev: Rev
    added: bool = False
    scope_changed: bool = False
    enabled: bool
    interval_minutes: int = Field(ge=5, le=10080)
    last_run_at: Time | None
    next_due_at: Time | None
    is_due: bool
    last_status: Literal[
        "never_run", "queued", "ok", "warn_conflict", "error", "skipped_no_token", "unknown"
    ]
    last_success_at: Time | None
    credential_ready: bool
    active_job_id: Id | None
    issue_code: Id | None
    conflict_count: Count


class Suite(Data):
    automation_enabled: bool
    any_enabled: bool
    items: list[Lane] = Field(min_length=3, max_length=3)
    registered_counts: dict[Literal["knowledge", "memory", "project", "person", "source"], Count] = Field(default_factory=dict)


class RunSuite(Data):
    include_obsidian: Annotated[bool, Field(strict=True)]
    include_notion: Annotated[bool, Field(strict=True)]
    include_backup: Annotated[bool, Field(strict=True)]
    include_inbox_once: Annotated[bool, Field(strict=True)] | None = None
    backup_scope_rev: Rev | None = None

    @model_validator(mode="after")
    def require_lane(self):
        if not (self.include_obsidian or self.include_notion or self.include_backup):
            raise ValueError("至少选择一项")
        for key in ("include_inbox_once", "backup_scope_rev"):
            if key in self.model_fields_set and (not self.include_backup or getattr(self, key) is None):
                raise ValueError("仅在运行加密备份时可指定范围")
        return self


class RunLane(Data):
    rule_id: RuleId
    status: Literal["queued", "already_running", "skipped_no_token", "error"]
    job_id: Id | None
    code: Id | None


class RunReply(Data):
    items: list[RunLane]
    partial: bool


class VaultView(Data):
    initialized: bool
    notes: Count
    inbox: Count
    conflicts: Count
    as_of: Time


class MirrorClash(Item):
    provider: Literal["vault", "notion"]
    entity_type: str
    entity_id: Id
    label: str
    changes: list[Diff]
    can_accept_remote: bool
    can_keep_local: bool
    observed_at: Time | None = None


class ChooseSide(Data):
    resolution: Literal["keep_local", "accept_remote"]


class VaultChoice(ChooseSide):
    comparison: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class VaultComparison(Item):
    local_revision: Rev
    base_revision: Rev | None
    comparison: str
    label: str
    reason: str
    local: str
    remote: str
    can_keep_local: bool
    can_accept_remote: bool
    needs_approval: bool
    awaiting_approval: bool
    body_only: bool


class VaultDecision(Data):
    id: Id
    label: str
    local_revision: Rev
    decision: Literal["keep_local", "accept_remote", "request_approval"]
    decided_at: Time


class VaultRecord(VaultDecision):
    local: str
    remote: str


class BackupOption(Data):
    include_inbox: Annotated[bool, Field(strict=True)]


class BackupScope(BackupOption):
    include_private_identity: bool = False
    rev: Rev
    include_cas: bool
    secondary: bool
    offsite: bool
    auto_verify: bool = True
    single_run_override: bool = False


class Backup(Data):
    includes_inbox: bool
    inbox_file_count: Count
    inbox_skipped_count: Count
    id: Id
    created_at: Time
    verified_at: Time | None
    location_label: str
    encrypted: bool
    verification_status: str
    status: str
    total_size_bytes: Count
    secondary_verified: bool | None
    offsite_verified: bool | None
    checksum_short: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{12}$")] | None = None


class Job(Item):
    job_type: JobType
    status: JobStatus
    progress: Unit
    message: str
    cancel_requested: bool
    retry_count: Count
    next_retry_at: Time | None
    updated_at: Time
    outcome: Literal["ok", "warning", "blocked", "error"] | None
    issue_code: Id | None
    related_id: Id | None
    can_retry: bool
    google_drive: bool = False
    started_at: Time | None = None
    completed_at: Time | None = None
    created_at: Time | None = None
    request_short: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{8}$")] | None = None
    operation: Literal["sync", "pull", "resolve", "backup", "verify", "other"] = "other"
    counts: dict[Literal["created", "updated", "synced", "skipped", "conflicts", "blocked",
                         "failed", "exported", "imported", "files"], Count] = Field(default_factory=dict)
    includes_inbox: bool | None = None
    include_inbox_once: bool | None = None
    resolution: Literal["keep_local", "accept_remote", "request_approval"] | None = None


class Tool(Data):
    name: Id
    min_permission: MCPPermissionLevel


class Agent(Data):
    id: Id
    client: str
    project_id: Id | None
    started_at: Time
    ended_at: Time | None


class Activity(Data):
    id: Id
    at: Time
    client: str
    tool: Id
    required: MCPPermissionLevel
    granted: MCPPermissionLevel
    action: Literal["read", "write", "run"]
    decision: Literal["allowed", "blocked", "pending", "failed"]
    reason_code: Id | None
    duration_ms: Count
    target: Hit | None


class Event(Data):
    seq: Count
    topic: Literal[
        "job",
        "sync",
        "approval",
        "memory",
        "project",
        "asset",
        "person",
        "wiki",
        "knowledge",
        "conflict",
        "activity",
        "system",
        "reset",
    ]
    entity_id: Id | None
    rev: Rev | None
    at: Time
    step: int | None = Field(None, ge=1, le=9)
    progress: Unit | None = None
    request_id: Id | None = None


class Source(Data):
    id: Id
    label: str
    source_type: str
    enabled: bool
    last_scanned_at: Time | None
    pending_count: Count


class Scan(Data):
    source_id: Id
    incremental: bool = True


class Rule(Data):
    rule_id: Id
    rev: Rev
    name: str
    enabled: bool
    risk_level: Literal["low", "high"]
    interval_minutes: Rev
    last_status: str


class Toggle(Data):
    enabled: bool


class Budget(Data):
    daily_limit_usd: float = Field(ge=0)
    monthly_limit_usd: float = Field(ge=0)
    per_task_max_tokens: int = Field(ge=256)


class Usage(Budget):
    rev: Rev
    daily_spend_usd: float
    monthly_spend_usd: float
    daily_actual_usd: float
    daily_estimated_usd: float
    monthly_actual_usd: float
    monthly_estimated_usd: float
    total_calls: Count
    retry_calls: Count
    failed_calls: Count
    unconfirmed_calls: Count
    total_tokens: Count
    budget_paused: bool
    timezone: Literal["UTC"]
    scope: Literal["runtime"]


class Model(Data):
    provider: Provider
    rev: Rev
    configured: bool
    enabled: bool
    current_model: str
    available_models: list[str]


class Switch(Data):
    provider: Provider
    model: Name


class SignalSource(Data):
    client: Literal["Antigravity", "ChatGPT", "Claude"]
    last_activity_at: Time | None
    api_authorized: bool | None = None
    read_configured: bool | None = None


class System(Data):
    app_name: str
    version: str
    configured: dict[Literal["openai", "gemini", "local_api", "github", "notion"], bool]
    migrations: list[str]
    job_worker_running: bool
    file_monitor_running: bool
    models: list[Model]
    platform: str = ""
    database_size_bytes: Count | None = None
    database_under_data: bool = False
    mcp_clients: list[SignalSource] = Field(default_factory=list)
    mcp_core_read_tools: list[Literal["pmos_brief", "pmos_search", "pmos_read"]] = Field(default_factory=list)


class Check(Data):
    name: str
    state: Literal["ok", "warning", "failed", "unknown"]
    message: str


class ExportOptions(Data):
    kind: Literal["diagnostics", "settings"] = "diagnostics"


class Exported(Data):
    filename: Name
    size_bytes: Count
    exported_at: Time


class LogLine(Data):
    at: Time
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    component: str
    message: str
    request_id: Id | None
    log_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{16}$")] | None = None
