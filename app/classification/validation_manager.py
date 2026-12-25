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
        return ValidationRecord(
            id=row["id"],
            asset_version_id=row["asset_version_id"],
            validation_type=ValidationEvidenceType(row["validation_type"]),
            result=ValidationOutcome(row["result"]),
            evidence_uri=row["evidence_uri"],
            environment=row["environment"],
            details=row["details"],
            created_at=row["created_at"],
        )

    @staticmethod
    def compute_status_from_records(records: list[ValidationRecord]) -> ValidationStatus:
        if not records:
            return ValidationStatus.UNVERIFIED
        outcomes = [r.result for r in records]
        if ValidationOutcome.FAILED in outcomes:
            if ValidationOutcome.PASSED in outcomes or ValidationOutcome.PARTIAL in outcomes:
                return ValidationStatus.PARTIALLY_VERIFIED
            return ValidationStatus.REJECTED
        if ValidationOutcome.PASSED in outcomes:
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
        """为精确资产版本录入验证证据，并仅在属于最新版本且获准自动升格时同步更新资产状态。"""
        record_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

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
                    evidence_uri, environment, details, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    asset_version_id,
                    validation_type.value,
                    result.value,
                    evidence_uri.strip(),
                    environment.strip(),
                    details.strip(),
                    now,
                ),
            )

            # 汇总该精确版本的全部验证记录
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
                # 外部提交报告未获独立核验授权时，绝不直接自封 verified
                effective_status = ValidationStatus(asset_row["validation_status"])
                if effective_status == ValidationStatus.VERIFIED:
                    effective_status = ValidationStatus.VERIFIED
                elif result == ValidationOutcome.PASSED:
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
                "status": status.value,
            },
        )
        return rec, status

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
