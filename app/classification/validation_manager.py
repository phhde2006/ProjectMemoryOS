"""版本级验证证据管理服务（Validation Manager，规范第 7.2 与第 7.4 节）。

核心原则：
- 每条验证记录严格绑定精确的 asset_version_id。
- V1 的验证通过绝不会自动验证 V2；仅当某验证记录指向资产当前版本时，才刷新资产当前 validation_status。
- 完整支持规范要求的 9 类验证证据。
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.core.audit import AuditManager
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.core.fts_sync import sync_asset_fts_in_tx
from app.core.models import ValidationStatus
from app.storage.database import DatabaseManager


class ValidationEvidenceType(StrEnum):
    PYTHON_TEST_RESULT = "python_test_result"
    BUILD_LOG = "build_log"
    RUNTIME_LOG = "runtime_log"
    RENDERED_IMAGE = "rendered_image"
    VIDEO_OUTPUT = "video_output"
    MODEL_INFERENCE_RESULT = "model_inference_result"
    TRAINING_RECORD = "training_record"
    DEPLOYMENT_RESULT = "deployment_result"
    MCP_TOOL_CALL_RESULT = "mcp_tool_call_result"


class ValidationOutcome(StrEnum):
    PASSED = "passed"
    PARTIAL = "partial"
    FAILED = "failed"


class ValidationRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    asset_version_id: str
    validation_type: ValidationEvidenceType
    result: ValidationOutcome
    evidence_uri: str = ""
    environment: str = ""
    details: str = ""
    actor: str = "system"
    promotion_eligible: bool = True
    created_at: str


class ValidationManager:
    """负责记录精确版本级验证证据并计算资产验证状态。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.validation")

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ValidationRecord:
        keys = set(row.keys())
        return ValidationRecord(
            id=row["id"],
            asset_version_id=row["asset_version_id"],
            validation_type=ValidationEvidenceType(row["validation_type"]),
            result=ValidationOutcome(row["result"]),
            evidence_uri=row["evidence_uri"],
            environment=row["environment"],
            details=row["details"],
            actor=str(row["actor"] or "system") if "actor" in keys else "system",
            promotion_eligible=(
                bool(int(row["promotion_eligible"])) if "promotion_eligible" in keys else True
            ),
            created_at=row["created_at"],
        )

    @staticmethod
    def compute_status_from_records(records: list[ValidationRecord]) -> ValidationStatus:
        """聚合某版本的全部验证记录：仅独立合格（promotion_eligible=True）的 passed 才可升格 verified。"""
        if not records:
            return ValidationStatus.UNVERIFIED
        outcomes = [r.result for r in records]
        has_eligible_passed = any(
            r.result == ValidationOutcome.PASSED and r.promotion_eligible for r in records
        )
        has_any_positive = any(
            r.result in (ValidationOutcome.PASSED, ValidationOutcome.PARTIAL) for r in records
        )
        if ValidationOutcome.FAILED in outcomes:
            if has_any_positive:
                return ValidationStatus.PARTIALLY_VERIFIED
            return ValidationStatus.REJECTED
        if has_eligible_passed:
            return ValidationStatus.VERIFIED
        return ValidationStatus.PARTIALLY_VERIFIED

    def record_validation(
        self,
        *,
        asset_version_id: str,
        validation_type: ValidationEvidenceType,
        result: ValidationOutcome,
        evidence_uri: str = "",
        environment: str = "",
        details: str = "",
        expected_content_hash: str | None = None,
        allow_auto_promote: bool = True,
        actor: str = "system",
    ) -> tuple[ValidationRecord, ValidationStatus]:
        """为精确资产版本录入验证证据，并持久化独立核验标志以防后续记录借力升格。"""
        record_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        promo_flag = 1 if allow_auto_promote else 0

        def _insert(conn: sqlite3.Connection) -> tuple[ValidationRecord, ValidationStatus]:
            ver_row = conn.execute(
                "SELECT id, asset_id, version_number, content_hash FROM asset_versions WHERE id = ?",
                (asset_version_id,),
            ).fetchone()
            if ver_row is None:
                raise EntityNotFoundError(f"目标资产版本不存在: {asset_version_id}")

            if expected_content_hash is not None and expected_content_hash.strip():
                actual_hash = str(ver_row["content_hash"] or "").strip().lower()
                exp_hash = expected_content_hash.strip().lower()
                if actual_hash != exp_hash:
                    raise ValidationError(
                        f"目标版本 {asset_version_id} 内容哈希不匹配（预期 {exp_hash[:12]}，实际 {actual_hash[:12]}），拒绝跨版本张冠李戴"
                    )

            asset_id = ver_row["asset_id"]
            version_number = int(ver_row["version_number"])

            conn.execute(
                """
                INSERT INTO validation_records (
                    id, asset_version_id, validation_type, result,
                    evidence_uri, environment, details, actor, promotion_eligible, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    asset_version_id,
                    validation_type.value,
                    result.value,
                    evidence_uri.strip(),
                    environment.strip(),
                    details.strip(),
                    actor.strip() or "system",
                    promo_flag,
                    now,
                ),
            )

            # 汇总该精确版本的全部验证记录（compute_status_from_records 仅采信 promotion_eligible=True 的 passed）
            ver_records_rows = conn.execute(
                """
                SELECT * FROM validation_records
                WHERE asset_version_id = ?
                ORDER BY created_at ASC
                """,
                (asset_version_id,),
            ).fetchall()
            ver_records = [self._row_to_record(r) for r in ver_records_rows]
            computed_version_status = self.compute_status_from_records(ver_records)

            # 仅当验证对象恰好是资产当前版本时，更新 assets.validation_status（绝不跨版本污染）
            asset_row = conn.execute(
                "SELECT current_version, validation_status FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            assert asset_row is not None
            effective_status = computed_version_status
            if not allow_auto_promote and computed_version_status == ValidationStatus.VERIFIED:
                # 已有独立 passed 保留 verified，否则绝不通过本次未授权报告升格
                effective_status = ValidationStatus(asset_row["validation_status"])
                if effective_status != ValidationStatus.VERIFIED:
                    effective_status = ValidationStatus.PARTIALLY_VERIFIED

            if int(asset_row["current_version"]) == version_number and (
                allow_auto_promote or effective_status != ValidationStatus.VERIFIED
            ):
                conn.execute(
                    "UPDATE assets SET validation_status = ?, updated_at = ? WHERE id = ?",
                    (effective_status.value, now, asset_id),
                )
                sync_asset_fts_in_tx(conn, asset_id)
                computed_version_status = effective_status

            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="validation.record",
                target_type="asset_version",
                target_id=asset_version_id,
                details={
                    "asset_id": asset_id,
                    "version_number": version_number,
                    "validation_type": validation_type.value,
                    "result": result.value,
                    "promotion_eligible": bool(promo_flag),
                    "computed_status": computed_version_status.value,
                },
            )

            created_row = conn.execute(
                "SELECT * FROM validation_records WHERE id = ?", (record_id,)
            ).fetchone()
            assert created_row is not None
            return self._row_to_record(created_row), computed_version_status

        rec, status = self._db.write_transaction(_insert)
        self._logger.info(
            "已记录版本级验证证据",
            extra={
                "validation_id": rec.id,
                "asset_version_id": asset_version_id,
                "result": result.value,
                "promotion_eligible": rec.promotion_eligible,
                "status": status.value,
            },
        )
        return rec, status

    def submit_client_validation(
        self,
        *,
        asset_id: str,
        asset_version_id: str | None,
        validation_type: ValidationEvidenceType,
        result: ValidationOutcome,
        evidence_uri: str = "",
        environment: str = "",
        details: str = "",
        expected_content_hash: str | None = None,
        submitter_identity: str = "",
        actor: str = "system",
    ) -> tuple[ValidationRecord, ValidationStatus, str, bool]:
        """MCP 与 REST 共用的统一外部验证入口：强绑定版本、拒绝空证据通过、持久化防自证。"""
        if not asset_version_id or not str(asset_version_id).strip():
            raise ValidationError(
                "提交验证结果必须显式提供 asset_version_id，禁止省略版本以防跨版本误标验证状态"
            )
        ver_id = str(asset_version_id).strip()
        ver_row = self._db.query_one(
            """
            SELECT av.id, av.asset_id, av.content_hash, av.change_description, av.created_by, a.source_type
            FROM asset_versions av
            JOIN assets a ON a.id = av.asset_id
            WHERE av.id = ?
            """,
            (ver_id,),
        )
        if ver_row is None or str(ver_row["asset_id"]) != asset_id:
            raise EntityNotFoundError(f"资产 {asset_id} 不存在指定版本: {asset_version_id}")

        has_evidence = bool((evidence_uri or "").strip() or (details or "").strip())
        if result == ValidationOutcome.PASSED and not has_evidence:
            raise ValidationError(
                "提交 passed 验证结果必须提供可核查证据（evidence_uri 或具体验证观察 details），严禁空证据自封 verified"
            )

        def _norm_identity(raw: str) -> str:
            text = (raw or "").strip().lower()
            if text.startswith("mcp:"):
                text = text[4:].strip()
            return text

        sub_id = (submitter_identity or actor or "").strip()
        norm_sub = _norm_identity(sub_id)
        norm_actor = _norm_identity(actor)
        created_by = str(ver_row["created_by"] or "").strip() if "created_by" in ver_row.keys() else ""
        norm_creator = _norm_identity(created_by)
        change_desc = str(ver_row["change_description"] or "")
        is_agent_sub = str(ver_row["source_type"]) == "agent_submission"

        _GENERIC_UNBOUND_ACTORS = frozenset(
            {"", "api_client", "mcp_client", "anonymous", "unknown", "agent", "client", "system", "default"}
        )
        unbound_verifier = is_agent_sub and (
            norm_sub in _GENERIC_UNBOUND_ACTORS and norm_actor in _GENERIC_UNBOUND_ACTORS
        )
        same_as_creator = bool(
            is_agent_sub
            and (
                (norm_creator and norm_sub and norm_creator == norm_sub)
                or (norm_creator and norm_actor and norm_creator == norm_actor)
                or (sub_id and (sub_id in change_desc or f"({sub_id})" in change_desc))
                or (norm_sub and f"({norm_sub})" in change_desc.lower())
            )
        )
        is_self_attestation = same_as_creator or unbound_verifier
        rec, computed = self.record_validation(
            asset_version_id=ver_id,
            validation_type=validation_type,
            result=result,
            evidence_uri=evidence_uri,
            environment=environment,
            details=details,
            expected_content_hash=expected_content_hash,
            allow_auto_promote=not is_self_attestation,
            actor=actor,
        )
        return rec, computed, str(ver_row["content_hash"] or ""), is_self_attestation

    def has_independent_passed(self, asset_version_id: str) -> bool:
        """精确判断指定版本当前是否有效独立实测通过（须存在独立合格 passed 且无 failed 反证）。"""
        status, effective_verified = self.get_version_validation_summary(asset_version_id)
        return status == ValidationStatus.VERIFIED and effective_verified

    def get_version_validation_summary(self, asset_version_id: str) -> tuple[ValidationStatus, bool]:
        """返回指定版本的 `(最终综合验证状态, 当前是否有效独立实测通过)`。

        只要存在任意 `failed` 反证，综合状态为 `partially_verified` 或 `rejected`，
        即使历史曾有 `passed` 记录，`effective_verified` 也必须为 `False`。
        """
        recs = self.list_for_version(asset_version_id)
        status = self.compute_status_from_records(recs)
        has_eligible_passed = any(
            r.result == ValidationOutcome.PASSED and r.promotion_eligible for r in recs
        )
        effective_verified = status == ValidationStatus.VERIFIED and has_eligible_passed
        return status, effective_verified

    def list_for_version(self, asset_version_id: str) -> list[ValidationRecord]:
        rows = self._db.query_all(
            """
            SELECT * FROM validation_records
            WHERE asset_version_id = ?
            ORDER BY created_at DESC
            """,
            (asset_version_id,),
        )
        return [self._row_to_record(r) for r in rows]

    def get_version_status(self, asset_version_id: str) -> ValidationStatus:
        return self.compute_status_from_records(self.list_for_version(asset_version_id))

    def list_for_asset(self, asset_id: str) -> list[ValidationRecord]:
        rows = self._db.query_all(
            """
            SELECT vr.*
            FROM validation_records vr
            JOIN asset_versions av ON vr.asset_version_id = av.id
            WHERE av.asset_id = ?
            ORDER BY vr.created_at DESC
            """,
            (asset_id,),
        )
        return [self._row_to_record(r) for r in rows]
