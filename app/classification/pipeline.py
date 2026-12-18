"""受控资产自动归档准入流水线（Asset Admission Pipeline，规范第 7 节）。

严格按 7 个阶段顺序执行：
DISCOVERED -> SECURITY CHECK -> DEDUPLICATION -> CONTENT ANALYSIS
-> VALUE EVALUATION -> ARCHIVE DECISION -> ASSET RECORD

准入策略强制规则（规范第 7.3 节）：
1. 高价值且具备通过验证证据的资产 -> 自动归档（CAS 托管并标记 verified）。
2. 有潜在价值但未验证的资产 -> 可归档，但必须明确保持 unverified 标记。
3. 低价值临时文件（.tmp / .bak / 空文件等） -> 拒绝进入正式资产库。
4. 敏感信息（密钥 / 私钥 / 排除凭据文件） -> 拦截禁止进入 AI 处理与云端同步，并记录安全审计。
5. 绝不自动删除或覆盖任何原始用户文件。
"""

from __future__ import annotations

import logging
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.classification.evaluator import AssetValueEvaluator, AssetValueReport
from app.classification.validation_manager import (
    ValidationEvidenceType,
    ValidationManager,
    ValidationOutcome,
    ValidationRecord,
)
from app.core.asset_manager import AssetManager
from app.core.audit import AuditManager
from app.core.config import AppConfig
from app.core.exceptions import EntityNotFoundError, SourceNotFoundError
from app.core.models import (
    Asset,
    AssetType,
    AssetVersion,
    ImportMode,
    SourceType,
    ValidationStatus,
)
from app.discovery.candidate_queue import CandidateQueue, CandidateStatus
from app.security.screening import ScreeningResult, SensitiveContentScreener
from app.storage.hashing import compute_file_sha256


class AdmissionOutcome(StrEnum):
    AUTO_ARCHIVED_VERIFIED = "auto_archived_verified"
    ARCHIVED_UNVERIFIED = "archived_unverified"
    REJECTED_LOW_VALUE = "rejected_low_value"
    BLOCKED_SENSITIVE = "blocked_sensitive"
    HELD_CANDIDATE = "held_candidate"


class ValidationEvidenceInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    validation_type: ValidationEvidenceType
    result: ValidationOutcome
    evidence_uri: str = ""
    environment: str = ""
    details: str = ""


class AdmissionPipelineResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: AdmissionOutcome
    stages_completed: list[str] = Field(default_factory=list)
    security: ScreeningResult
    content_hash: str = ""
    is_duplicate_content: bool = False
    duplicate_asset_ids: list[str] = Field(default_factory=list)
    value_report: AssetValueReport | None = None
    asset: Asset | None = None
    version: AssetVersion | None = None
    validation_records: list[ValidationRecord] = Field(default_factory=list)
    reason: str = ""


class AssetAdmissionPipeline:
    """串联安全筛查、去重、内容分析、6 维评估、版本验证与归档决策的受控流水线。"""

    def __init__(
        self,
        config: AppConfig,
        screener: SensitiveContentScreener,
        evaluator: AssetValueEvaluator,
        assets: AssetManager,
        validations: ValidationManager,
        candidates: CandidateQueue,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._screener = screener
        self._evaluator = evaluator
        self._assets = assets
        self._validations = validations
        self._candidates = candidates
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.admission")

    def admit_file(
        self,
        file_path: Path | str,
        *,
        name: str | None = None,
        project_id: str | None = None,
        asset_type: AssetType | None = None,
        description: str = "",
        usage_instructions: str = "",
        source_id: str | None = None,
        source_type: SourceType = SourceType.LOCAL_DIRECTORY,
        tags: list[str] | None = None,
        validation_evidences: list[ValidationEvidenceInput] | None = None,
        actor: str = "admission_pipeline",
    ) -> AdmissionPipelineResult:
        """执行完整 7 阶段受控准入流水线（对原文件严格只读）。"""
        stages: list[str] = []
        src = Path(file_path).expanduser().resolve()
        if not src.exists() or not src.is_file():
            raise SourceNotFoundError(f"准入目标文件不存在: {src}")
        stages.append("DISCOVERED")

        # 阶段 2: SECURITY CHECK（优先拦截敏感信息，严禁放行至 AI 与云同步）
        security = self._screener.screen_file(src)
        stages.append("SECURITY_CHECK")
        if security.is_blocked:
            self._audit.record(
                actor=actor,
                action="admission.blocked_sensitive",
                target_type="file",
                target_id=str(src),
                details={
                    "classification": security.classification.value,
                    "findings": security.findings,
                },
            )
            self._logger.warning(
                "资产准入已拦截敏感文件",
                extra={"file_path": str(src), "findings": security.findings},
            )
            return AdmissionPipelineResult(
                outcome=AdmissionOutcome.BLOCKED_SENSITIVE,
                stages_completed=stages,
                security=security,
                reason=f"命中敏感信息安全策略: {', '.join(security.findings)}",
            )

        # 阶段 3: DEDUPLICATION（流式计算 SHA-256 并检查现有资产重复）
        content_hash, _ = compute_file_sha256(
            src, chunk_size=self._config.settings.storage.hash_chunk_size_bytes
        )
        existing_dups = self._assets.find_duplicates_by_hash(content_hash)
        dup_ids = [a.id for a in existing_dups]
        stages.append("DEDUPLICATION")

        # 阶段 4 & 5: CONTENT ANALYSIS & VALUE EVALUATION
        value_report = self._evaluator.evaluate_file(
            src,
            project_id=project_id,
            description=description,
            usage_instructions=usage_instructions,
        )
        stages.append("CONTENT_ANALYSIS")
        stages.append("VALUE_EVALUATION")

        policy = self._config.policies.admission

        # 阶段 6: ARCHIVE DECISION
        stages.append("ARCHIVE_DECISION")
        if policy.exclude_low_value_temporary_files and value_report.is_low_value_temporary:
            self._audit.record(
                actor=actor,
                action="admission.rejected_low_value",
                target_type="file",
                target_id=str(src),
                details={"reason": value_report.rationale, "score": value_report.overall_score},
            )
            return AdmissionPipelineResult(
                outcome=AdmissionOutcome.REJECTED_LOW_VALUE,
                stages_completed=stages,
                security=security,
                content_hash=content_hash,
                is_duplicate_content=bool(dup_ids),
                duplicate_asset_ids=dup_ids,
                value_report=value_report,
                reason=value_report.rationale,
            )

        evidences = validation_evidences or []
        has_passing_evidence = any(e.result == ValidationOutcome.PASSED for e in evidences)
        has_failed_evidence = any(e.result == ValidationOutcome.FAILED for e in evidences)
        is_high_value = value_report.overall_score >= policy.min_reusability_score_for_auto_archive

        if (
            policy.auto_archive_verified_high_value
            and is_high_value
            and has_passing_evidence
            and not has_failed_evidence
        ):
            outcome = AdmissionOutcome.AUTO_ARCHIVED_VERIFIED
            import_mode = ImportMode.MANAGED_COPY
            initial_status = ValidationStatus.UNVERIFIED  # 将由版本级验证记录准确升级为 verified
            reason = "高价值且具备通过验证证据，自动托管归档至 CAS 并绑定版本级验证记录"
        elif policy.allow_archiving_unverified_as_marked and value_report.overall_score >= 40.0:
            outcome = AdmissionOutcome.ARCHIVED_UNVERIFIED
            import_mode = ImportMode.REFERENCE
            initial_status = ValidationStatus.UNVERIFIED
            reason = "具备潜在复用价值但尚未完成充分验证，已归档并明确保持 unverified 状态"
        else:
            self._audit.record(
                actor=actor,
                action="admission.held_candidate",
                target_type="file",
                target_id=str(src),
                details={"score": value_report.overall_score},
            )
            return AdmissionPipelineResult(
                outcome=AdmissionOutcome.HELD_CANDIDATE,
                stages_completed=stages,
                security=security,
                content_hash=content_hash,
                is_duplicate_content=bool(dup_ids),
                duplicate_asset_ids=dup_ids,
                value_report=value_report,
                reason="价值评分未达自动归档门槛，暂留在候选状态等待人工复核",
            )

        # 阶段 7: ASSET RECORD
        merged_tags = list(dict.fromkeys([*(tags or []), *value_report.suggested_tags]))
        imp = self._assets.import_file(
            src,
            name=name or src.name,
            project_id=project_id,
            asset_type=asset_type or value_report.inferred_asset_type,
            description=description or value_report.rationale,
            source_id=source_id,
            source_type=source_type,
            import_mode=import_mode,
            validation_status=initial_status,
            reusability_score=value_report.overall_score,
            security_classification=security.classification,
            usage_instructions=usage_instructions,
            tags=merged_tags,
            change_description=f"受控准入流水线归档 ({outcome.value})",
            actor=actor,
        )

        recorded_validations: list[ValidationRecord] = []
        for ev in evidences:
            vrec, _ = self._validations.record_validation(
                asset_version_id=imp.version.id,
                validation_type=ev.validation_type,
                result=ev.result,
                evidence_uri=ev.evidence_uri,
                environment=ev.environment,
                details=ev.details,
                actor=actor,
            )
            recorded_validations.append(vrec)

        final_asset = self._assets.get_asset(imp.asset.id)
        assert final_asset is not None
        stages.append("ASSET_RECORD")

        self._audit.record(
            actor=actor,
            action=f"admission.{outcome.value}",
            target_type="asset",
            target_id=final_asset.id,
            details={
                "version_id": imp.version.id,
                "validation_status": final_asset.validation_status.value,
                "reusability_score": final_asset.reusability_score,
                "security_classification": final_asset.security_classification.value,
            },
        )

        return AdmissionPipelineResult(
            outcome=outcome,
            stages_completed=stages,
            security=security,
            content_hash=content_hash,
            is_duplicate_content=imp.is_duplicate_content,
            duplicate_asset_ids=imp.duplicate_asset_ids,
            value_report=value_report,
            asset=final_asset,
            version=imp.version,
            validation_records=recorded_validations,
            reason=reason,
        )

    def process_candidate(
        self,
        candidate_id: str,
        *,
        project_id: str | None = None,
        validation_evidences: list[ValidationEvidenceInput] | None = None,
        actor: str = "admission_pipeline",
    ) -> AdmissionPipelineResult:
        """消费 M2 候选队列中的单条发现记录并更新其队列状态。"""
        candidates = self._candidates.list_candidates(limit=5000)
        target = next((c for c in candidates if c.id == candidate_id), None)
        if target is None:
            raise EntityNotFoundError(f"候选记录不存在: {candidate_id}")

        result = self.admit_file(
            target.file_path,
            project_id=project_id,
            source_id=target.source_id,
            source_type=target.source_type,
            validation_evidences=validation_evidences,
            actor=actor,
        )
        if result.outcome in (
            AdmissionOutcome.AUTO_ARCHIVED_VERIFIED,
            AdmissionOutcome.ARCHIVED_UNVERIFIED,
        ):
            self._candidates.update_status(candidate_id, CandidateStatus.PROCESSED)
        else:
            self._candidates.update_status(candidate_id, CandidateStatus.IGNORED)
        return result
