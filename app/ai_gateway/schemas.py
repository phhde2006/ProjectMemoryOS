"""版本化 AI 结构化输出 Schema 与强校验器（ResultValidator）。

遵循规范第 4.4 节：
- 所有进入应用或数据库的 AI 返回必须严格符合版本化 JSON Schema。
- 校验失败必须抛出 InvalidResponseError，由重试管理器重试或转入 failed_ai_analyses 队列。
"""

from __future__ import annotations

import json
import re
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError

from app.ai_gateway.base import InvalidResponseError
from app.core.models import AssetType

TModel = TypeVar("TModel", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class AssetClassificationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    asset_type: AssetType
    summary: str = Field(min_length=1, max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    confidence: float = Field(ge=0.0, le=1.0)
    security_flags: list[str] = Field(default_factory=list)


class AssetSummaryOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=15)
    usage_instructions: str = Field(default="", max_length=1500)


class ExtractedKnowledgeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=3000)
    applicable_scenarios: str = Field(default="", max_length=1000)
    preconditions: str = Field(default="", max_length=1000)
    known_limitations: str = Field(default="", max_length=1000)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class KnowledgeExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    records: list[ExtractedKnowledgeItem] = Field(default_factory=list, max_length=20)


class ReusabilityEvaluationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    reusability: float = Field(ge=0.0, le=100.0)
    completeness: float = Field(ge=0.0, le=100.0)
    technical_value: float = Field(ge=0.0, le=100.0)
    independence: float = Field(ge=0.0, le=100.0)
    documentation_quality: float = Field(ge=0.0, le=100.0)
    project_relevance: float = Field(ge=0.0, le=100.0)
    overall_score: float = Field(ge=0.0, le=100.0)
    rationale: str = Field(min_length=1, max_length=1500)


class WikiKnowledgeExtractionOutput(BaseModel):
    """v2.0 LLM Wiki 深度知识提取 Schema（严格区分源事实与 AI 推断）。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=4000)
    knowledge_type: Literal[
        "concept", "fact", "method", "experience", "architecture", "troubleshooting", "summary"
    ] = "concept"
    core_concepts: list[str] = Field(default_factory=list, max_length=25)
    key_facts: list[str] = Field(default_factory=list, max_length=25)
    key_methods: list[str] = Field(default_factory=list, max_length=25)
    prerequisites: list[str] = Field(default_factory=list, max_length=20)
    related_topics: list[str] = Field(default_factory=list, max_length=20)
    applicable_scenarios: str = Field(default="", max_length=1500)
    limitations: str = Field(default="", max_length=1500)
    potential_contradictions: list[str] = Field(default_factory=list, max_length=15)
    open_questions: list[str] = Field(default_factory=list, max_length=15)
    source_citations: list[str] = Field(default_factory=list, max_length=25)
    ai_inferred_notes: list[str] = Field(default_factory=list, max_length=15)
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class RelationCandidateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_knowledge_id: str = Field(min_length=1)
    relation_type: Literal[
        "RELATED_TO",
        "DEPENDS_ON",
        "PART_OF",
        "CONTRADICTS",
        "SUPPORTS",
        "DERIVED_FROM",
        "APPLIED_IN",
    ]
    evidence: str = Field(min_length=4, max_length=1000)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)


class RelationIdentificationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    relations: list[RelationCandidateOutput] = Field(default_factory=list, max_length=25)


class ConflictCandidateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    existing_entity_id: str = Field(min_length=1)
    existing_entity_type: Literal["knowledge", "memory"] = "knowledge"
    conflict_summary: str = Field(min_length=4, max_length=1000)
    evidence: str = Field(default="", max_length=1000)
    severity: Literal["low", "medium", "high"] = "medium"


class ConflictDetectionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    conflicts: list[ConflictCandidateOutput] = Field(default_factory=list, max_length=20)


class MemoryExtractionCandidateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=200)
    content: str = Field(min_length=4, max_length=2000)
    category: Literal["identity", "goals", "preferences", "experiences", "decisions"]
    confidence: float = Field(default=0.6, ge=0.0, le=0.75)
    evidence_quote: str = Field(default="", max_length=600)
    tags: list[str] = Field(default_factory=list, max_length=15)


class MemoryExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    memories: list[MemoryExtractionCandidateOutput] = Field(default_factory=list, max_length=15)


class PeriodicReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.0"] = "2.0"
    title: str = Field(min_length=1, max_length=200)
    highlights: list[str] = Field(default_factory=list, max_length=20)
    knowledge_growth: str = Field(default="", max_length=2000)
    project_progress: str = Field(default="", max_length=2000)
    open_issues: list[str] = Field(default_factory=list, max_length=15)
    next_actions: list[str] = Field(default_factory=list, max_length=15)


class ResultValidator:
    """将模型原始文本安全解析并按版本化 Pydantic Schema 校验。"""

    @staticmethod
    def extract_json_text(raw_text: str) -> str:
        cleaned = raw_text.strip()
        fence = _CODE_FENCE_RE.match(cleaned)
        if fence:
            cleaned = fence.group(1).strip()
        return cleaned

    @classmethod
    def validate(
        cls,
        raw_text: str,
        schema_cls: type[TModel],
        *,
        provider_name: str = "",
    ) -> TModel:
        if not raw_text or not raw_text.strip():
            raise InvalidResponseError(
                "AI 返回空响应，无法通过结构化校验",
                provider=provider_name,
                raw_excerpt="",
            )

        json_text = cls.extract_json_text(raw_text)
        try:
            payload = json.loads(json_text)
        except json.JSONDecodeError as exc:
            raise InvalidResponseError(
                f"AI 返回内容不是合法 JSON: {exc}",
                provider=provider_name,
                raw_excerpt=raw_text[:500],
            ) from exc

        try:
            return schema_cls.model_validate(payload)
        except PydanticValidationError as exc:
            raise InvalidResponseError(
                f"AI 返回 JSON 不符合版本化 Schema ({schema_cls.__name__}): {exc}",
                provider=provider_name,
                raw_excerpt=raw_text[:500],
            ) from exc
