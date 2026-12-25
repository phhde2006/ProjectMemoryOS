"""资产管理服务（Asset Manager）。

核心职责：
- 只读导入本地文件或内存内容，支持引用模式（reference）与 CAS 托管模式（managed_copy）。
- 基于 SHA-256 检测重复内容并在 CAS 中自动去重。
- 新增不可变版本，确保历史版本可恢复，且新版本不自动继承旧版本验证状态。
- 管理资产标签、资产关联关系，以及原始路径追踪与断链检测。
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.audit import AuditManager
from app.core.config import AppConfig
from app.core.exceptions import (
    DuplicateEntityError,
    EntityNotFoundError,
    SourceNotFoundError,
    ValidationError,
)
from app.core.facets import (
    expand_tag_category_aliases,
    format_categorized_tag,
    normalize_tag_category,
    parse_tag_spec,
)
from app.core.fts_sync import sync_asset_fts_in_tx
from app.core.models import (
    Asset,
    AssetImportResult,
    AssetRelation,
    AssetTag,
    AssetType,
    AssetVersion,
    ImportMode,
    PathHealthReport,
    RelatedAssetInfo,
    RelationType,
    SecurityClassification,
    SourceType,
    ValidationStatus,
    VersionAddResult,
)
from app.core.version_manager import VersionManager
from app.storage.cas import CAS_URI_PREFIX, ContentAddressedStorage
from app.storage.database import DatabaseManager
from app.storage.hashing import compute_bytes_sha256, compute_file_sha256, validate_sha256_hex


class AssetManager:
    """负责资产全生命周期核心管理与去重、标签、关系、路径健康检查。"""

    def __init__(
        self,
        config: AppConfig,
        db: DatabaseManager,
        cas: ContentAddressedStorage,
        versions: VersionManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._cas = cas
        self._versions = versions
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.assets")

    def _normalize_tags(
        self,
        tags: list[tuple[str, str] | dict[str, Any] | str] | None,
        *,
        default_category: str = "general",
    ) -> list[tuple[str, str]]:
        if not tags:
            return []
        result: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for item in tags:
            parsed = parse_tag_spec(item, default_category=default_category)
            if parsed is None:
                continue
            tag, cat = parsed
            key = (tag.lower(), cat.lower())
            if key not in seen:
                seen.add(key)
                result.append((tag, cat))
        return result

    def _load_tags_in_conn(self, conn: sqlite3.Connection, asset_id: str) -> list[AssetTag]:
        rows = conn.execute(
            """
            SELECT id, asset_id, tag, category
            FROM asset_tags
            WHERE asset_id = ?
            ORDER BY category ASC, tag ASC
            """,
            (asset_id,),
        ).fetchall()
        return [
            AssetTag(
                id=row["id"],
                asset_id=row["asset_id"],
                tag=row["tag"],
                category=row["category"],
            )
            for row in rows
        ]

    @staticmethod
    def _row_to_asset(row: sqlite3.Row, tags: list[AssetTag]) -> Asset:
        keys = row.keys()
        raw_rating = row["user_rating"] if "user_rating" in keys else None
        raw_note = row["user_attitude_note"] if "user_attitude_note" in keys else ""
        raw_rated_at = row["rated_at"] if "rated_at" in keys else None
        return Asset(
            id=row["id"],
            project_id=row["project_id"],
            name=row["name"],
            description=row["description"],
            asset_type=AssetType(row["asset_type"]),
            source_id=row["source_id"],
            source_type=SourceType(row["source_type"]),
            source_location=row["source_location"],
            storage_location=row["storage_location"],
            content_hash=row["content_hash"],
            validation_status=ValidationStatus(row["validation_status"]),
            reusability_score=float(row["reusability_score"]),
            user_rating=int(raw_rating) if raw_rating is not None else None,
            user_attitude_note=str(raw_note or ""),
            rated_at=raw_rated_at,
            security_classification=SecurityClassification(row["security_classification"]),
            usage_instructions=row["usage_instructions"],
            current_version=int(row["current_version"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            tags=tags,
        )

    @staticmethod
    def _validate_user_rating(user_rating: int | None) -> int | None:
        if user_rating is None:
            return None
        if isinstance(user_rating, bool) or not isinstance(user_rating, int) or not (1 <= user_rating <= 5):
            raise ValidationError("user_rating 必须是 1 到 5 之间的整数")
        return int(user_rating)

    def _default_import_mode(self) -> ImportMode:
        return ImportMode(self._config.settings.storage.default_import_mode)

    def import_file(
        self,
        file_path: Path | str,
        *,
        name: str | None = None,
        project_id: str | None = None,
        asset_type: AssetType = AssetType.OTHER,
        description: str = "",
        source_id: str | None = None,
        source_type: SourceType = SourceType.LOCAL_DIRECTORY,
        import_mode: ImportMode | None = None,
        validation_status: ValidationStatus = ValidationStatus.UNVERIFIED,
        reusability_score: float = 0.0,
        user_rating: int | None = None,
        user_attitude_note: str = "",
        security_classification: SecurityClassification = SecurityClassification.INTERNAL,
        usage_instructions: str = "",
        tags: list[tuple[str, str] | str] | None = None,
        change_description: str = "Initial import",
        actor: str = "system",
    ) -> AssetImportResult:
        """从本地文件路径只读导入资产。严禁修改、移动或删除原始文件。"""
        src = Path(file_path).expanduser().resolve()
        if not src.exists() or not src.is_file():
            raise SourceNotFoundError(f"待导入文件不存在或不是常规文件: {src}")

        mode = import_mode or self._default_import_mode()
        asset_name = (name or src.name).strip()
        if not asset_name:
            raise ValidationError("资产名称不能为空")

        if mode == ImportMode.MANAGED_COPY:
            blob = self._cas.store_file(src)
            content_hash = blob.content_hash
            file_size = blob.file_size
            storage_location = blob.storage_uri
            version_storage_uri = blob.storage_uri
            stored_in_cas = True
            cas_deduplicated = blob.deduplicated
        else:
            content_hash, file_size = compute_file_sha256(
                src,
                chunk_size=self._config.settings.storage.hash_chunk_size_bytes,
            )
            storage_location = ""
            version_storage_uri = src.as_uri()
            stored_in_cas = False
            cas_deduplicated = False

        return self._persist_new_asset(
            name=asset_name,
            project_id=project_id,
            asset_type=asset_type,
            description=description,
            source_id=source_id,
            source_type=source_type,
            source_location=str(src),
            storage_location=storage_location,
            version_storage_uri=version_storage_uri,
            content_hash=content_hash,
            file_size=file_size,
            validation_status=validation_status,
            reusability_score=reusability_score,
            user_rating=user_rating,
            user_attitude_note=user_attitude_note,
            security_classification=security_classification,
            usage_instructions=usage_instructions,
            tags=tags,
            change_description=change_description,
            stored_in_cas=stored_in_cas,
            cas_deduplicated=cas_deduplicated,
            actor=actor,
        )

    def import_bytes(
        self,
        content: bytes,
        *,
        name: str,
        project_id: str | None = None,
        asset_type: AssetType = AssetType.OTHER,
        description: str = "",
        source_id: str | None = None,
        source_type: SourceType = SourceType.MANUAL_IMPORT,
        source_location: str = "",
        validation_status: ValidationStatus = ValidationStatus.UNVERIFIED,
        reusability_score: float = 0.0,
        user_rating: int | None = None,
        user_attitude_note: str = "",
        security_classification: SecurityClassification = SecurityClassification.INTERNAL,
        usage_instructions: str = "",
        tags: list[tuple[str, str] | str] | None = None,
        change_description: str = "Initial import",
        actor: str = "system",
    ) -> AssetImportResult:
        """直接从字节内容导入资产（始终存入 CAS 确保内容不丢失）。"""
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValidationError("资产名称不能为空")

        blob = self._cas.store_bytes(content)
        return self._persist_new_asset(
            name=cleaned_name,
            project_id=project_id,
            asset_type=asset_type,
            description=description,
            source_id=source_id,
            source_type=source_type,
            source_location=source_location.strip(),
            storage_location=blob.storage_uri,
            version_storage_uri=blob.storage_uri,
            content_hash=blob.content_hash,
            file_size=blob.file_size,
            validation_status=validation_status,
            reusability_score=reusability_score,
            user_rating=user_rating,
            user_attitude_note=user_attitude_note,
            security_classification=security_classification,
            usage_instructions=usage_instructions,
            tags=tags,
            change_description=change_description,
            stored_in_cas=True,
            cas_deduplicated=blob.deduplicated,
            actor=actor,
        )

    def _persist_new_asset(
        self,
        *,
        name: str,
        project_id: str | None,
        asset_type: AssetType,
        description: str,
        source_id: str | None,
        source_type: SourceType,
        source_location: str,
        storage_location: str,
        version_storage_uri: str,
        content_hash: str,
        file_size: int,
        validation_status: ValidationStatus,
        reusability_score: float,
        user_rating: int | None,
        user_attitude_note: str,
        security_classification: SecurityClassification,
        usage_instructions: str,
        tags: list[tuple[str, str] | str] | None,
        change_description: str,
        stored_in_cas: bool,
        cas_deduplicated: bool,
        actor: str,
    ) -> AssetImportResult:
        if not (0.0 <= reusability_score <= 100.0):
            raise ValidationError("reusability_score 必须在 0.0 到 100.0 之间")
        validated_rating = self._validate_user_rating(user_rating)
        cleaned_attitude = (user_attitude_note or "").strip()

        normalized_tags = self._normalize_tags(tags)
        asset_id = str(uuid.uuid4())
        version_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        rated_at = now if (validated_rating is not None or cleaned_attitude) else None

        def _insert(conn: sqlite3.Connection) -> AssetImportResult:
            if project_id is not None:
                proj = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
                if proj is None:
                    raise EntityNotFoundError(f"关联的项目不存在: {project_id}")

            # 基于 SHA-256 检查重复内容（涵盖当前资产和历史版本）
            dup_rows = conn.execute(
                """
                SELECT DISTINCT id FROM (
                    SELECT id FROM assets WHERE content_hash = ?
                    UNION
                    SELECT asset_id AS id FROM asset_versions WHERE content_hash = ?
                )
                """,
                (content_hash, content_hash),
            ).fetchall()
            duplicate_ids = [row["id"] for row in dup_rows]

            conn.execute(
                """
                INSERT INTO assets (
                    id, project_id, name, description, asset_type,
                    source_id, source_type, source_location, storage_location,
                    content_hash, validation_status, reusability_score,
                    user_rating, user_attitude_note, rated_at,
                    security_classification, usage_instructions, current_version,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    project_id,
                    name,
                    description.strip(),
                    asset_type.value,
                    source_id,
                    source_type.value,
                    source_location,
                    storage_location,
                    content_hash,
                    validation_status.value,
                    float(reusability_score),
                    validated_rating,
                    cleaned_attitude,
                    rated_at,
                    security_classification.value,
                    usage_instructions.strip(),
                    1,
                    now,
                    now,
                ),
            )

            ver_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(asset_versions)").fetchall()
            }
            if "created_by" in ver_cols:
                conn.execute(
                    """
                    INSERT INTO asset_versions (
                        id, asset_id, version_number, content_hash,
                        storage_uri, file_size, created_at, change_description, created_by
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        asset_id,
                        1,
                        content_hash,
                        version_storage_uri,
                        file_size,
                        now,
                        change_description.strip(),
                        actor.strip() or "system",
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO asset_versions (
                        id, asset_id, version_number, content_hash,
                        storage_uri, file_size, created_at, change_description
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        asset_id,
                        1,
                        content_hash,
                        version_storage_uri,
                        file_size,
                        now,
                        change_description.strip(),
                    ),
                )

            for tag, category in normalized_tags:
                conn.execute(
                    """
                    INSERT INTO asset_tags (id, asset_id, tag, category)
                    VALUES (?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), asset_id, tag, category),
                )

            sync_asset_fts_in_tx(conn, asset_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.import",
                target_type="asset",
                target_id=asset_id,
                details={
                    "name": name,
                    "asset_type": asset_type.value,
                    "content_hash": content_hash,
                    "stored_in_cas": stored_in_cas,
                    "is_duplicate_content": bool(duplicate_ids),
                    "duplicate_count": len(duplicate_ids),
                },
            )

            asset_row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            version_row = conn.execute(
                "SELECT * FROM asset_versions WHERE id = ?", (version_id,)
            ).fetchone()
            assert asset_row is not None and version_row is not None
            loaded_tags = self._load_tags_in_conn(conn, asset_id)

            return AssetImportResult(
                asset=self._row_to_asset(asset_row, loaded_tags),
                version=VersionManager._row_to_version(version_row),
                is_duplicate_content=bool(duplicate_ids),
                duplicate_asset_ids=duplicate_ids,
                stored_in_cas=stored_in_cas,
                cas_deduplicated=cas_deduplicated,
            )

        result = self._db.write_transaction(_insert)
        self._logger.info(
            "资产导入完成",
            extra={
                "asset_id": result.asset.id,
                "asset_name": result.asset.name,
                "content_hash": result.asset.content_hash,
                "is_duplicate": result.is_duplicate_content,
                "stored_in_cas": result.stored_in_cas,
            },
        )
        return result

    def add_version_from_file(
        self,
        asset_id: str,
        file_path: Path | str,
        *,
        change_description: str = "",
        import_mode: ImportMode | None = None,
        allow_identical: bool = False,
        actor: str = "system",
    ) -> VersionAddResult:
        """从本地文件为已有资产创建新的不可变版本。"""
        src = Path(file_path).expanduser().resolve()
        if not src.exists() or not src.is_file():
            raise SourceNotFoundError(f"新版本源文件不存在: {src}")

        existing = self.get_asset(asset_id)
        if existing is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")

        if import_mode is None:
            mode = (
                ImportMode.MANAGED_COPY
                if existing.storage_location.startswith(CAS_URI_PREFIX)
                else self._default_import_mode()
            )
        else:
            mode = import_mode

        content_hash, file_size = compute_file_sha256(
            src,
            chunk_size=self._config.settings.storage.hash_chunk_size_bytes,
        )
        suppress_identical = (
            self._config.policies.versioning.suppress_identical_hash_versions
            and not allow_identical
        )
        if suppress_identical and content_hash == existing.content_hash:
            latest = self._versions.get_latest_version(asset_id)
            assert latest is not None
            return VersionAddResult(
                asset=existing,
                version=latest,
                created_new_version=False,
                is_duplicate_content=True,
                stored_in_cas=latest.storage_uri.startswith(CAS_URI_PREFIX),
                cas_deduplicated=self._cas.exists(content_hash),
                validation_reset=False,
            )

        if mode == ImportMode.MANAGED_COPY:
            blob = self._cas.store_file(src)
            storage_location = blob.storage_uri
            version_storage_uri = blob.storage_uri
            stored_in_cas = True
            cas_deduplicated = blob.deduplicated
            file_size = blob.file_size
        else:
            storage_location = existing.storage_location
            version_storage_uri = src.as_uri()
            stored_in_cas = False
            cas_deduplicated = False

        return self._persist_new_version(
            asset_id=asset_id,
            content_hash=content_hash,
            file_size=file_size,
            storage_location=storage_location,
            version_storage_uri=version_storage_uri,
            source_location=str(src),
            change_description=change_description,
            stored_in_cas=stored_in_cas,
            cas_deduplicated=cas_deduplicated,
            allow_identical=allow_identical,
            actor=actor,
        )

    def add_version_from_bytes(
        self,
        asset_id: str,
        content: bytes,
        *,
        change_description: str = "",
        allow_identical: bool = False,
        actor: str = "system",
    ) -> VersionAddResult:
        """从字节内容为已有资产创建新的不可变版本（存入 CAS）。"""
        existing = self.get_asset(asset_id)
        if existing is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")

        content_hash, _ = compute_bytes_sha256(content)
        suppress_identical = (
            self._config.policies.versioning.suppress_identical_hash_versions
            and not allow_identical
        )
        if suppress_identical and content_hash == existing.content_hash:
            latest = self._versions.get_latest_version(asset_id)
            assert latest is not None
            return VersionAddResult(
                asset=existing,
                version=latest,
                created_new_version=False,
                is_duplicate_content=True,
                stored_in_cas=latest.storage_uri.startswith(CAS_URI_PREFIX),
                cas_deduplicated=self._cas.exists(content_hash),
                validation_reset=False,
            )

        blob = self._cas.store_bytes(content)
        return self._persist_new_version(
            asset_id=asset_id,
            content_hash=blob.content_hash,
            file_size=blob.file_size,
            storage_location=blob.storage_uri,
            version_storage_uri=blob.storage_uri,
            source_location=None,
            change_description=change_description,
            stored_in_cas=True,
            cas_deduplicated=blob.deduplicated,
            allow_identical=allow_identical,
            actor=actor,
        )

    def _persist_new_version(
        self,
        *,
        asset_id: str,
        content_hash: str,
        file_size: int,
        storage_location: str,
        version_storage_uri: str,
        source_location: str | None,
        change_description: str,
        stored_in_cas: bool,
        cas_deduplicated: bool,
        allow_identical: bool,
        actor: str,
    ) -> VersionAddResult:
        version_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        reset_policy = self._config.policies.versioning.reset_validation_on_new_version
        suppress_identical = (
            self._config.policies.versioning.suppress_identical_hash_versions
            and not allow_identical
        )

        def _insert_version(conn: sqlite3.Connection) -> VersionAddResult:
            asset_row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if asset_row is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            latest_row = conn.execute(
                """
                SELECT * FROM asset_versions
                WHERE asset_id = ?
                ORDER BY version_number DESC
                LIMIT 1
                """,
                (asset_id,),
            ).fetchone()
            assert latest_row is not None

            if suppress_identical and latest_row["content_hash"] == content_hash:
                tags = self._load_tags_in_conn(conn, asset_id)
                return VersionAddResult(
                    asset=self._row_to_asset(asset_row, tags),
                    version=VersionManager._row_to_version(latest_row),
                    created_new_version=False,
                    is_duplicate_content=True,
                    stored_in_cas=latest_row["storage_uri"].startswith(CAS_URI_PREFIX),
                    cas_deduplicated=cas_deduplicated,
                    validation_reset=False,
                )

            next_version = int(latest_row["version_number"]) + 1
            ver_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(asset_versions)").fetchall()
            }
            if "created_by" in ver_cols:
                conn.execute(
                    """
                    INSERT INTO asset_versions (
                        id, asset_id, version_number, content_hash,
                        storage_uri, file_size, created_at, change_description, created_by
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        asset_id,
                        next_version,
                        content_hash,
                        version_storage_uri,
                        file_size,
                        now,
                        change_description.strip(),
                        actor.strip() or "system",
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO asset_versions (
                        id, asset_id, version_number, content_hash,
                        storage_uri, file_size, created_at, change_description
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        asset_id,
                        next_version,
                        content_hash,
                        version_storage_uri,
                        file_size,
                        now,
                        change_description.strip(),
                    ),
                )

            old_status = ValidationStatus(asset_row["validation_status"])
            validation_reset = False
            new_status = old_status
            if reset_policy and old_status in (
                ValidationStatus.VERIFIED,
                ValidationStatus.PARTIALLY_VERIFIED,
            ):
                new_status = ValidationStatus.UNVERIFIED
                validation_reset = True

            new_source_location = (
                source_location if source_location is not None else asset_row["source_location"]
            )
            conn.execute(
                """
                UPDATE assets
                SET content_hash = ?,
                    storage_location = ?,
                    source_location = ?,
                    validation_status = ?,
                    current_version = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    content_hash,
                    storage_location,
                    new_source_location,
                    new_status.value,
                    next_version,
                    now,
                    asset_id,
                ),
            )

            sync_asset_fts_in_tx(conn, asset_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.version_create",
                target_type="asset",
                target_id=asset_id,
                details={
                    "version_id": version_id,
                    "version_number": next_version,
                    "content_hash": content_hash,
                    "validation_reset": validation_reset,
                },
            )

            updated_asset_row = conn.execute(
                "SELECT * FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            created_version_row = conn.execute(
                "SELECT * FROM asset_versions WHERE id = ?", (version_id,)
            ).fetchone()
            assert updated_asset_row is not None and created_version_row is not None
            tags = self._load_tags_in_conn(conn, asset_id)

            return VersionAddResult(
                asset=self._row_to_asset(updated_asset_row, tags),
                version=VersionManager._row_to_version(created_version_row),
                created_new_version=True,
                is_duplicate_content=(latest_row["content_hash"] == content_hash),
                stored_in_cas=stored_in_cas,
                cas_deduplicated=cas_deduplicated,
                validation_reset=validation_reset,
            )

        return self._db.write_transaction(_insert_version)

    def update_metadata(
        self,
        asset_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        project_id: str | None = None,
        asset_type: AssetType | None = None,
        validation_status: ValidationStatus | None = None,
        reusability_score: float | None = None,
        user_rating: int | None = None,
        user_attitude_note: str | None = None,
        clear_user_rating: bool = False,
        security_classification: SecurityClassification | None = None,
        usage_instructions: str | None = None,
        actor: str = "system",
    ) -> Asset:
        """更新资产描述性元数据（绝不修改任何历史版本记录）。"""
        if reusability_score is not None and not (0.0 <= reusability_score <= 100.0):
            raise ValidationError("reusability_score 必须在 0.0 到 100.0 之间")
        validated_rating = None if clear_user_rating else self._validate_user_rating(user_rating)

        now = datetime.now(timezone.utc).isoformat()

        def _update(conn: sqlite3.Connection) -> Asset:
            existing = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            if project_id is not None:
                proj = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
                if proj is None:
                    raise EntityNotFoundError(f"目标项目不存在: {project_id}")

            new_name = existing["name"] if name is None else name.strip()
            if not new_name:
                raise ValidationError("资产名称不能为空")

            if clear_user_rating:
                new_rating = None
            elif validated_rating is not None:
                new_rating = validated_rating
            else:
                new_rating = existing["user_rating"]

            new_attitude = (
                existing["user_attitude_note"]
                if user_attitude_note is None
                else user_attitude_note.strip()
            )
            rating_touched = (
                clear_user_rating
                or validated_rating is not None
                or user_attitude_note is not None
            )
            if rating_touched:
                new_rated_at = now if (new_rating is not None or new_attitude) else None
            else:
                new_rated_at = existing["rated_at"]

            conn.execute(
                """
                UPDATE assets
                SET name = ?,
                    description = ?,
                    project_id = ?,
                    asset_type = ?,
                    validation_status = ?,
                    reusability_score = ?,
                    user_rating = ?,
                    user_attitude_note = ?,
                    rated_at = ?,
                    security_classification = ?,
                    usage_instructions = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    existing["description"] if description is None else description.strip(),
                    existing["project_id"] if project_id is None else project_id,
                    existing["asset_type"] if asset_type is None else asset_type.value,
                    (
                        existing["validation_status"]
                        if validation_status is None
                        else validation_status.value
                    ),
                    (
                        existing["reusability_score"]
                        if reusability_score is None
                        else float(reusability_score)
                    ),
                    new_rating,
                    new_attitude,
                    new_rated_at,
                    (
                        existing["security_classification"]
                        if security_classification is None
                        else security_classification.value
                    ),
                    (
                        existing["usage_instructions"]
                        if usage_instructions is None
                        else usage_instructions.strip()
                    ),
                    now,
                    asset_id,
                ),
            )
            sync_asset_fts_in_tx(conn, asset_id)
            details: dict[str, Any] = {
                "name": new_name,
                "validation_status": (
                    validation_status.value
                    if validation_status is not None
                    else existing["validation_status"]
                ),
            }
            if rating_touched:
                details["user_rating"] = new_rating
                details["user_attitude_note"] = new_attitude[:160]
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.metadata_update",
                target_type="asset",
                target_id=asset_id,
                details=details,
            )
            updated = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            assert updated is not None
            return self._row_to_asset(updated, self._load_tags_in_conn(conn, asset_id))

        return self._db.write_transaction(_update)

    def update_metadata_and_tags(
        self,
        asset_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        project_id: str | None = None,
        asset_type: AssetType | None = None,
        validation_status: ValidationStatus | None = None,
        reusability_score: float | None = None,
        security_classification: SecurityClassification | None = None,
        usage_instructions: str | None = None,
        add_tags: list[tuple[str, str] | dict[str, Any] | str] | None = None,
        remove_tags: list[tuple[str, str] | dict[str, Any] | str] | None = None,
        remove_tag_ids: list[str] | None = None,
        replace_tags: list[tuple[str, str] | dict[str, Any] | str] | None = None,
        reject_ambiguous_bare: bool = True,
        actor: str = "system",
    ) -> tuple[Asset, int]:
        """在单一 SQLite 事务内原子更新资产元数据与分类标签；任一标签歧义或校验失败则整体回滚（零半写入）。"""
        if reusability_score is not None and not (0.0 <= reusability_score <= 100.0):
            raise ValidationError("reusability_score 必须在 0.0 到 100.0 之间")

        norm_replace = self._normalize_tags(replace_tags) if replace_tags is not None else None
        norm_add = self._normalize_tags(add_tags) if add_tags else []
        clean_remove_ids = [str(tid).strip() for tid in (remove_tag_ids or []) if str(tid).strip()]
        raw_remove_items = list(remove_tags or [])
        now = datetime.now(timezone.utc).isoformat()

        def _atomic_update(conn: sqlite3.Connection) -> tuple[Asset, int]:
            existing = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            if project_id is not None:
                proj = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
                if proj is None:
                    raise EntityNotFoundError(f"目标项目不存在: {project_id}")

            new_name = existing["name"] if name is None else name.strip()
            if not new_name:
                raise ValidationError("资产名称不能为空")

            # 先解析并执行标签校验/删除（若裸词跨维歧义则立刻抛 ValidationError，绝不先落盘元数据）
            removed_rows = 0
            removed_desc: list[str] = []
            if norm_replace is not None:
                cur_del = conn.execute("DELETE FROM asset_tags WHERE asset_id = ?", (asset_id,))
                removed_rows = int(cur_del.rowcount or 0)
                for tag, category in norm_replace:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO asset_tags (id, asset_id, tag, category)
                        VALUES (?, ?, ?, ?)
                        """,
                        (str(uuid.uuid4()), asset_id, tag, category),
                    )
            else:
                if clean_remove_ids or raw_remove_items:
                    removed_rows, removed_desc = self._apply_remove_tags_in_conn(
                        conn,
                        asset_id,
                        raw_items=raw_remove_items,
                        clean_ids=clean_remove_ids,
                        reject_ambiguous_bare=reject_ambiguous_bare,
                    )
                if norm_add:
                    for tag, category in norm_add:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO asset_tags (id, asset_id, tag, category)
                            VALUES (?, ?, ?, ?)
                            """,
                            (str(uuid.uuid4()), asset_id, tag, category),
                        )

            conn.execute(
                """
                UPDATE assets
                SET name = ?,
                    description = ?,
                    project_id = ?,
                    asset_type = ?,
                    validation_status = ?,
                    reusability_score = ?,
                    security_classification = ?,
                    usage_instructions = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    existing["description"] if description is None else description.strip(),
                    existing["project_id"] if project_id is None else project_id,
                    existing["asset_type"] if asset_type is None else asset_type.value,
                    (
                        existing["validation_status"]
                        if validation_status is None
                        else validation_status.value
                    ),
                    (
                        existing["reusability_score"]
                        if reusability_score is None
                        else float(reusability_score)
                    ),
                    (
                        existing["security_classification"]
                        if security_classification is None
                        else security_classification.value
                    ),
                    (
                        existing["usage_instructions"]
                        if usage_instructions is None
                        else usage_instructions.strip()
                    ),
                    now,
                    asset_id,
                ),
            )
            sync_asset_fts_in_tx(conn, asset_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.metadata_update",
                target_type="asset",
                target_id=asset_id,
                details={
                    "name": new_name,
                    "validation_status": (
                        validation_status.value
                        if validation_status is not None
                        else existing["validation_status"]
                    ),
                    "removed_tags": removed_desc,
                    "removed_rows": removed_rows,
                    "added_tags": [f"{c}:{t}" for t, c in norm_add],
                    "replaced_tags": norm_replace is not None,
                },
            )
            updated = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            assert updated is not None
            return self._row_to_asset(updated, self._load_tags_in_conn(conn, asset_id)), removed_rows

        return self._db.write_transaction(_atomic_update)

    def rate_asset(
        self,
        asset_id: str,
        *,
        user_rating: int | None = None,
        user_attitude_note: str | None = None,
        clear_rating: bool = False,
        actor: str = "system",
    ) -> Asset:
        """为资产设置或更新用户权重评分（1~5 星）与态度评语，并记录专项审计日志。"""
        validated_rating = None if clear_rating else self._validate_user_rating(user_rating)
        now = datetime.now(timezone.utc).isoformat()

        def _rate(conn: sqlite3.Connection) -> Asset:
            existing = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            old_rating = existing["user_rating"]
            old_note = existing["user_attitude_note"] or ""
            new_rating = None if clear_rating else (validated_rating if validated_rating is not None else old_rating)
            new_note = old_note if user_attitude_note is None else user_attitude_note.strip()
            new_rated_at = now if (new_rating is not None or new_note) else None

            conn.execute(
                """
                UPDATE assets
                SET user_rating = ?,
                    user_attitude_note = ?,
                    rated_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_rating, new_note, new_rated_at, now, asset_id),
            )
            sync_asset_fts_in_tx(conn, asset_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.rate",
                target_type="asset",
                target_id=asset_id,
                details={
                    "old_rating": old_rating,
                    "new_rating": new_rating,
                    "user_attitude_note": new_note[:200],
                    "cleared": clear_rating,
                },
            )
            updated = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            assert updated is not None
            return self._row_to_asset(updated, self._load_tags_in_conn(conn, asset_id))

        return self._db.write_transaction(_rate)

    def get_asset(self, asset_id: str) -> Asset | None:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if row is None:
                return None
            return self._row_to_asset(row, self._load_tags_in_conn(conn, asset_id))

    def list_assets(
        self,
        *,
        project_id: str | None = None,
        asset_type: AssetType | None = None,
        validation_status: ValidationStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Asset]:
        conditions: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            conditions.append("project_id = ?")
            params.append(project_id)
        if asset_type is not None:
            conditions.append("asset_type = ?")
            params.append(asset_type.value)
        if validation_status is not None:
            conditions.append("validation_status = ?")
            params.append(validation_status.value)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.extend([limit, offset])

        with self._db.read_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM assets
                {where_clause}
                ORDER BY updated_at DESC, created_at DESC
                LIMIT ? OFFSET ?
                """,
                tuple(params),
            ).fetchall()
            return [self._row_to_asset(row, self._load_tags_in_conn(conn, row["id"])) for row in rows]

    def find_duplicates_by_hash(self, content_hash: str) -> list[Asset]:
        """按 SHA-256 查询所有拥有相同当前内容哈希的资产。"""
        normalized = validate_sha256_hex(content_hash)
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM assets
                WHERE content_hash = ?
                ORDER BY created_at ASC
                """,
                (normalized,),
            ).fetchall()
            return [self._row_to_asset(row, self._load_tags_in_conn(conn, row["id"])) for row in rows]

    def find_all_duplicate_groups(self) -> dict[str, list[Asset]]:
        """返回库中所有包含 2 个及以上重复内容资产的哈希分组。"""
        hash_rows = self._db.query_all(
            """
            SELECT content_hash
            FROM assets
            GROUP BY content_hash
            HAVING COUNT(*) > 1
            """
        )
        groups: dict[str, list[Asset]] = {}
        for row in hash_rows:
            h = row["content_hash"]
            groups[h] = self.find_duplicates_by_hash(h)
        return groups

    def add_tags(
        self,
        asset_id: str,
        tags: list[tuple[str, str] | dict[str, Any] | str],
        *,
        default_category: str = "general",
        actor: str = "system",
    ) -> list[AssetTag]:
        normalized = self._normalize_tags(tags, default_category=default_category)
        if not normalized:
            return self.get_tags(asset_id)

        def _insert_tags(conn: sqlite3.Connection) -> list[AssetTag]:
            exists = conn.execute("SELECT id FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if exists is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            for tag, category in normalized:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO asset_tags (id, asset_id, tag, category)
                    VALUES (?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), asset_id, tag, category),
                )
            sync_asset_fts_in_tx(conn, asset_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.tags_add",
                target_type="asset",
                target_id=asset_id,
                details={"tags": [f"{c}:{t}" for t, c in normalized]},
            )
            return self._load_tags_in_conn(conn, asset_id)

        return self._db.write_transaction(_insert_tags)

    def remove_tags(
        self,
        asset_id: str,
        tags: list[tuple[str, str] | dict[str, Any] | str],
        *,
        tag_ids: list[str] | None = None,
        actor: str = "system",
    ) -> list[AssetTag]:
        """从指定资产移除一个或多个标签（支持 tag_id、纯标签名或 `分类:标签` 等价分类精准移除）。"""
        updated, _ = self.remove_tags_checked(asset_id, tags, tag_ids=tag_ids, actor=actor)
        return updated

    def remove_tags_checked(
        self,
        asset_id: str,
        tags: list[tuple[str, str] | dict[str, Any] | str],
        *,
        tag_ids: list[str] | None = None,
        reject_ambiguous_bare: bool = False,
        actor: str = "system",
    ) -> tuple[list[AssetTag], int]:
        """移除标签并返回 `(最新标签列表, 实际删除行数)`，供工作台杜绝删除假成功。"""
        raw_items = [item for item in (tags or []) if item]
        clean_ids = [str(tid).strip() for tid in (tag_ids or []) if tid and str(tid).strip()]
        if not raw_items and not clean_ids:
            return self.get_tags(asset_id), 0

        def _delete_tags(conn: sqlite3.Connection) -> tuple[list[AssetTag], int]:
            exists = conn.execute("SELECT id FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if exists is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            removed_desc: list[str] = []
            removed_rows, removed_desc = self._apply_remove_tags_in_conn(
                conn,
                asset_id,
                raw_items=raw_items,
                clean_ids=clean_ids,
                reject_ambiguous_bare=reject_ambiguous_bare,
            )

            if removed_desc:
                sync_asset_fts_in_tx(conn, asset_id)
                self._audit.record_in_tx(
                    conn,
                    actor=actor,
                    action="asset.tags_remove",
                    target_type="asset",
                    target_id=asset_id,
                    details={"removed_tags": removed_desc, "removed_rows": removed_rows},
                )
            return self._load_tags_in_conn(conn, asset_id), removed_rows

        return self._db.write_transaction(_delete_tags)

    def _apply_remove_tags_in_conn(
        self,
        conn: sqlite3.Connection,
        asset_id: str,
        *,
        raw_items: list[tuple[str, str] | dict[str, Any] | str],
        clean_ids: list[str],
        reject_ambiguous_bare: bool,
    ) -> tuple[int, list[str]]:
        """在当前写事务中先做全量歧义预检，再精确删除标签行（防止多条删标中途报错造成半删除）。"""
        # 阶段 1：预检所有裸词项，任一跨维歧义立即抛 ValidationError（零写库）
        if reject_ambiguous_bare:
            for item in raw_items:
                bare_text = ""
                if isinstance(item, dict) and not str(item.get("id") or "").strip() and not item.get("category"):
                    bare_text = str(item.get("tag") or "").strip()
                elif isinstance(item, str):
                    text = item.strip()
                    if text:
                        parsed = parse_tag_spec(text)
                        has_explicit_cat = (
                            parsed is not None
                            and (":" in text or "：" in text)
                            and parsed[0].lower() != text.lower()
                        )
                        if not has_explicit_cat:
                            bare_text = text
                if bare_text:
                    matches = conn.execute(
                        "SELECT id, tag, category FROM asset_tags WHERE asset_id = ? AND LOWER(tag) = LOWER(?)",
                        (asset_id, bare_text),
                    ).fetchall()
                    distinct_cats = {normalize_tag_category(m["category"]) for m in matches}
                    if len(distinct_cats) > 1:
                        options = [
                            f"{format_categorized_tag(m['tag'], m['category'])} (tag_id={m['id']})"
                            for m in matches
                        ]
                        raise ValidationError(
                            f"裸词标签 '{bare_text}' 同时存在于多个维度，拒绝跨维误删；请改传带分类前缀或 remove_tag_ids，可选项: {', '.join(options)}"
                        )

        # 阶段 2：执行删除
        removed_desc: list[str] = []
        removed_rows = 0

        def _delete_by_cat(t_val: str, c_val: str) -> int:
            aliases = expand_tag_category_aliases(c_val)
            ph = ",".join("?" for _ in aliases)
            cur = conn.execute(
                f"DELETE FROM asset_tags WHERE asset_id = ? AND LOWER(tag) = LOWER(?) AND LOWER(category) IN ({ph})",
                (asset_id, t_val, *aliases),
            )
            return int(cur.rowcount or 0)

        for tid in clean_ids:
            cur = conn.execute(
                "DELETE FROM asset_tags WHERE asset_id = ? AND id = ?",
                (asset_id, tid),
            )
            if cur.rowcount:
                removed_rows += int(cur.rowcount)
                removed_desc.append(f"id:{tid}")

        for item in raw_items:
            if isinstance(item, tuple) and len(item) == 2:
                t_val = str(item[0] or "").strip()
                c_val = normalize_tag_category(str(item[1] or ""))
                if not t_val:
                    continue
                rc = _delete_by_cat(t_val, c_val)
                if rc:
                    removed_rows += rc
                    removed_desc.append(f"{c_val}:{t_val}")
            elif isinstance(item, dict):
                item_id = str(item.get("id") or "").strip()
                if item_id:
                    cur = conn.execute(
                        "DELETE FROM asset_tags WHERE asset_id = ? AND id = ?",
                        (asset_id, item_id),
                    )
                    if cur.rowcount:
                        removed_rows += int(cur.rowcount)
                        removed_desc.append(f"id:{item_id}")
                    continue
                t_val = str(item.get("tag") or "").strip()
                raw_cat = item.get("category")
                if not t_val:
                    continue
                if raw_cat:
                    c_val = normalize_tag_category(str(raw_cat))
                    rc = _delete_by_cat(t_val, c_val)
                    if rc:
                        removed_rows += rc
                        removed_desc.append(f"{c_val}:{t_val}")
                else:
                    cur = conn.execute(
                        "DELETE FROM asset_tags WHERE asset_id = ? AND LOWER(tag) = LOWER(?)",
                        (asset_id, t_val),
                    )
                    if cur.rowcount:
                        removed_rows += int(cur.rowcount)
                        removed_desc.append(t_val)
            else:
                text = str(item).strip()
                if not text:
                    continue
                parsed = parse_tag_spec(text)
                has_explicit_cat = (
                    parsed is not None
                    and (":" in text or "：" in text)
                    and parsed[0].lower() != text.lower()
                )
                if has_explicit_cat and parsed is not None:
                    t_val, c_val = parsed
                    rc = _delete_by_cat(t_val, c_val)
                    if rc:
                        removed_rows += rc
                        removed_desc.append(f"{c_val}:{t_val}")
                else:
                    cur = conn.execute(
                        "DELETE FROM asset_tags WHERE asset_id = ? AND LOWER(tag) = LOWER(?)",
                        (asset_id, text),
                    )
                    if cur.rowcount:
                        removed_rows += int(cur.rowcount)
                        removed_desc.append(text)
        return removed_rows, removed_desc

    def set_tags(
        self,
        asset_id: str,
        tags: list[tuple[str, str] | dict[str, Any] | str],
        *,
        default_category: str = "general",
        actor: str = "system",
    ) -> list[AssetTag]:
        """原子替换指定资产的全部标签集合并同步 FTS5 索引。"""
        normalized = self._normalize_tags(tags, default_category=default_category)

        def _replace(conn: sqlite3.Connection) -> list[AssetTag]:
            exists = conn.execute("SELECT id FROM assets WHERE id = ?", (asset_id,)).fetchone()
            if exists is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")

            conn.execute("DELETE FROM asset_tags WHERE asset_id = ?", (asset_id,))
            for tag, category in normalized:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO asset_tags (id, asset_id, tag, category)
                    VALUES (?, ?, ?, ?)
                    """,
                    (str(uuid.uuid4()), asset_id, tag, category),
                )
            sync_asset_fts_in_tx(conn, asset_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.tags_replace",
                target_type="asset",
                target_id=asset_id,
                details={"tags": [f"{c}:{t}" for t, c in normalized]},
            )
            return self._load_tags_in_conn(conn, asset_id)

        return self._db.write_transaction(_replace)

    def list_tag_catalog(
        self,
        *,
        category: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        """统计全库资产高频标签（含分类与引用计数），用于前端自动补全与 AI 标签复用。"""
        params: list[Any] = []
        where_sql = ""
        if category and category.strip():
            where_sql = "WHERE LOWER(category) = LOWER(?)"
            params.append(normalize_tag_category(category))
        params.append(int(max(1, min(limit, 500))))
        rows = self._db.query_all(
            f"""
            SELECT tag, category, COUNT(DISTINCT asset_id) AS asset_count
            FROM asset_tags
            {where_sql}
            GROUP BY LOWER(tag), LOWER(category)
            ORDER BY asset_count DESC, category ASC, tag ASC
            LIMIT ?
            """,
            tuple(params),
        )
        return [
            {
                "tag": row["tag"],
                "category": row["category"],
                "count": int(row["asset_count"]),
            }
            for row in rows
        ]

    def get_tags(self, asset_id: str) -> list[AssetTag]:
        with self._db.read_connection() as conn:
            return self._load_tags_in_conn(conn, asset_id)

    def add_relation(
        self,
        source_asset_id: str,
        target_asset_id: str,
        relation_type: RelationType,
        *,
        actor: str = "system",
    ) -> AssetRelation:
        if source_asset_id == target_asset_id:
            raise ValidationError("禁止创建指向自身的资产关系")

        relation_id = str(uuid.uuid4())

        def _insert_relation(conn: sqlite3.Connection) -> AssetRelation:
            for aid in (source_asset_id, target_asset_id):
                if conn.execute("SELECT id FROM assets WHERE id = ?", (aid,)).fetchone() is None:
                    raise EntityNotFoundError(f"关联资产不存在: {aid}")
            try:
                conn.execute(
                    """
                    INSERT INTO asset_relations (id, source_asset_id, target_asset_id, relation_type)
                    VALUES (?, ?, ?, ?)
                    """,
                    (relation_id, source_asset_id, target_asset_id, relation_type.value),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateEntityError(
                    f"资产关系已存在: {source_asset_id} -[{relation_type.value}]-> {target_asset_id}"
                ) from exc

            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="asset.relation_add",
                target_type="asset",
                target_id=source_asset_id,
                details={
                    "relation_id": relation_id,
                    "target_asset_id": target_asset_id,
                    "relation_type": relation_type.value,
                },
            )
            return AssetRelation(
                id=relation_id,
                source_asset_id=source_asset_id,
                target_asset_id=target_asset_id,
                relation_type=relation_type,
            )

        return self._db.write_transaction(_insert_relation)

    def get_related_assets(self, asset_id: str) -> list[RelatedAssetInfo]:
        rows = self._db.query_all(
            """
            SELECT
                r.relation_type,
                'outgoing' AS direction,
                a.id AS related_id,
                a.name AS related_name,
                a.asset_type AS related_type
            FROM asset_relations r
            JOIN assets a ON r.target_asset_id = a.id
            WHERE r.source_asset_id = ?

            UNION ALL

            SELECT
                r.relation_type,
                'incoming' AS direction,
                a.id AS related_id,
                a.name AS related_name,
                a.asset_type AS related_type
            FROM asset_relations r
            JOIN assets a ON r.source_asset_id = a.id
            WHERE r.target_asset_id = ?
            ORDER BY related_name ASC
            """,
            (asset_id, asset_id),
        )
        return [
            RelatedAssetInfo(
                asset_id=row["related_id"],
                asset_name=row["related_name"],
                asset_type=AssetType(row["related_type"]),
                relation_type=RelationType(row["relation_type"]),
                direction=row["direction"],
            )
            for row in rows
        ]

    def check_source_paths(self, asset_id: str | None = None) -> list[PathHealthReport]:
        """检测已索引资产的原始路径是否存在断链或内容漂移。"""
        if asset_id is not None:
            asset = self.get_asset(asset_id)
            if asset is None:
                raise EntityNotFoundError(f"资产不存在: {asset_id}")
            targets = [asset]
        else:
            targets = self.list_assets(limit=10000)

        reports: list[PathHealthReport] = []
        for asset in targets:
            loc = asset.source_location.strip()
            if not loc or loc.startswith(("http://", "https://", "memory://", "github://")):
                continue
            path = Path(loc)
            exists = path.is_file()
            actual_hash: str | None = None
            hash_matches: bool | None = None
            if exists:
                actual_hash, _ = compute_file_sha256(
                    path,
                    chunk_size=self._config.settings.storage.hash_chunk_size_bytes,
                )
                hash_matches = actual_hash == asset.content_hash

            reports.append(
                PathHealthReport(
                    asset_id=asset.id,
                    asset_name=asset.name,
                    source_location=loc,
                    exists=exists,
                    is_broken=not exists,
                    hash_matches_current=hash_matches,
                    actual_hash=actual_hash,
                    managed_copy_available=self._cas.exists(asset.content_hash),
                )
            )
        return reports
