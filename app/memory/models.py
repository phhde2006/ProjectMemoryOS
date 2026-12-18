"""Personal Knowledge Model（个人长期记忆与复盘）强类型领域模型。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MemoryCategory(StrEnum):
    IDENTITY = "identity"        # 长期背景、专业、学习基础、能力
    GOALS = "goals"              # 长期目标、短期目标、当前优先级
    PREFERENCES = "preferences"  # 工具偏好、工作习惯、预算和约束
    EXPERIENCES = "experiences"  # 项目经历、实践经验、成功和失败
    DECISIONS = "decisions"      # 重要决策、决策原因、后续结果


class MemoryVerificationStatus(StrEnum):
    USER_STATED = "user_stated"      # A. 用户明确表达的事实
    SOURCE_BACKED = "source_backed"  # B. 有原始材料支持的事实
    AI_INFERRED = "ai_inferred"      # C. AI 推断（严禁自动升级为 A）
    UNCONFIRMED = "unconfirmed"      # D. 尚未确认的信息


VERIFICATION_GRADE_MAP: dict[MemoryVerificationStatus, str] = {
    MemoryVerificationStatus.USER_STATED: "A",
    MemoryVerificationStatus.SOURCE_BACKED: "B",
    MemoryVerificationStatus.AI_INFERRED: "C",
    MemoryVerificationStatus.UNCONFIRMED: "D",
}


class MemoryExpirationStatus(StrEnum):
    ACTIVE = "active"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"
    ARCHIVED = "archived"
    MERGED = "merged"
    REVOKED = "revoked"


class PersonalMemoryRecord(BaseModel):
    """完整包含规范第 5.1 节全部必需字段的个人长期记忆记录。"""

    model_config = ConfigDict(frozen=True)

    memory_id: str
    title: str = ""
    content: str
    category: MemoryCategory
    source_id: str = ""
    created_at: str
    updated_at: str
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    verification_status: MemoryVerificationStatus = MemoryVerificationStatus.UNCONFIRMED
    expiration_status: MemoryExpirationStatus = MemoryExpirationStatus.ACTIVE
    related_memory_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    merged_into_id: str | None = None
    expires_at: str | None = None
    vault_note_path: str = ""
    vault_checksum: str = ""
    current_revision: int = Field(default=1, ge=1)
    actor: str = "system"

    @property
    def verification_grade(self) -> str:
        return VERIFICATION_GRADE_MAP.get(self.verification_status, "D")


class MemoryRevisionRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    memory_id: str
    revision_number: int = Field(ge=1)
    operation: str
    snapshot: dict[str, Any] = Field(default_factory=dict)
    change_reason: str = ""
    actor: str = "system"
    created_at: str


class MemoryCorrectionImpact(BaseModel):
    """纠正某条个人记忆后，自动检索出的受影响知识与关联记忆检查清单。"""

    model_config = ConfigDict(frozen=True)

    memory_id: str
    impacted_knowledge: list[dict[str, Any]] = Field(default_factory=list)
    impacted_memories: list[dict[str, Any]] = Field(default_factory=list)
    checked_keywords: list[str] = Field(default_factory=list)


class MemoryUpdateResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    memory: PersonalMemoryRecord
    revision_number: int
    impact: MemoryCorrectionImpact | None = None


class MemoryProvenanceBundle(BaseModel):
    model_config = ConfigDict(frozen=True)

    memory: PersonalMemoryRecord
    source_material: dict[str, Any] | None = None
    related_memories: list[PersonalMemoryRecord] = Field(default_factory=list)
    revisions: list[MemoryRevisionRecord] = Field(default_factory=list)
    impacted_knowledge: list[dict[str, Any]] = Field(default_factory=list)


class PendingApprovalRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    action_type: str
    target_type: str
    target_id: str
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)
    requested_by: str = "agent"
    status: str = "pending"
    decision_note: str = ""
    created_at: str
    decided_at: str | None = None


class ReviewReportRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    review_type: str  # daily | weekly
    period_start: str
    period_end: str
    title: str
    summary_markdown: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    vault_note_path: str = ""
    generated_by: str = "system"
    created_at: str
