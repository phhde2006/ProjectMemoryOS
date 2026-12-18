"""不可变版本管理服务（Version Manager）。

遵循核心规则：
- 历史版本绝对不可修改（数据库触发器 + 服务层双重保障）。
- 旧版本始终可查询、可完整性校验、可按需恢复。
"""

from __future__ import annotations

import logging
import os
import sqlite3
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.core.exceptions import EntityNotFoundError, IntegrityError, SourceNotFoundError, StorageError
from app.core.models import AssetVersion
from app.storage.cas import CAS_URI_PREFIX, ContentAddressedStorage
from app.storage.database import DatabaseManager
from app.storage.hashing import compute_file_sha256


def _uri_to_local_path(file_uri: str) -> Path:
    if not file_uri.startswith("file://"):
        return Path(file_uri)
    parsed = urlparse(file_uri)
    raw_path = unquote(parsed.path)
    if os.name == "nt" and raw_path.startswith("/") and len(raw_path) >= 3 and raw_path[2] == ":":
        raw_path = raw_path[1:]
    if parsed.netloc and parsed.netloc not in ("", "localhost"):
        raw_path = f"//{parsed.netloc}{raw_path}"
    return Path(raw_path)


class VersionManager:
    """负责不可变资产版本的查询、完整性校验与历史内容恢复。"""

    def __init__(
        self,
        db: DatabaseManager,
        cas: ContentAddressedStorage,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._cas = cas
        self._logger = logger or logging.getLogger("pmos.versions")

    @staticmethod
    def _row_to_version(row: sqlite3.Row) -> AssetVersion:
        return AssetVersion(
            id=row["id"],
            asset_id=row["asset_id"],
            version_number=int(row["version_number"]),
            content_hash=row["content_hash"],
            storage_uri=row["storage_uri"],
            file_size=int(row["file_size"]),
            created_at=row["created_at"],
            change_description=row["change_description"],
        )

    def get_version_by_id(self, version_id: str) -> AssetVersion | None:
        row = self._db.query_one("SELECT * FROM asset_versions WHERE id = ?", (version_id,))
        return self._row_to_version(row) if row is not None else None

    def get_version(self, asset_id: str, version_number: int) -> AssetVersion | None:
        row = self._db.query_one(
            """
            SELECT * FROM asset_versions
            WHERE asset_id = ? AND version_number = ?
            """,
            (asset_id, version_number),
        )
        return self._row_to_version(row) if row is not None else None

    def get_latest_version(self, asset_id: str) -> AssetVersion | None:
        row = self._db.query_one(
            """
            SELECT * FROM asset_versions
            WHERE asset_id = ?
            ORDER BY version_number DESC
            LIMIT 1
            """,
            (asset_id,),
        )
        return self._row_to_version(row) if row is not None else None

    def list_versions(self, asset_id: str) -> list[AssetVersion]:
        rows = self._db.query_all(
            """
            SELECT * FROM asset_versions
            WHERE asset_id = ?
            ORDER BY version_number ASC
            """,
            (asset_id,),
        )
        return [self._row_to_version(row) for row in rows]

    def recover_version_content(self, version_id: str, verify_hash: bool = True) -> bytes:
        """读取指定不可变版本的完整字节内容并默认验证 SHA-256 完整性。"""
        version = self.get_version_by_id(version_id)
        if version is None:
            raise EntityNotFoundError(f"资产版本不存在: {version_id}")

        if version.storage_uri.startswith(CAS_URI_PREFIX):
            cas_hash = self._cas.parse_uri(version.storage_uri)
            if cas_hash != version.content_hash:
                raise IntegrityError(
                    f"版本记录哈希与 CAS URI 不一致: {version.content_hash} != {cas_hash}"
                )
            return self._cas.read_bytes(cas_hash, verify=verify_hash)

        # 引用模式：优先检查 CAS 中是否恰巧存在同哈希备份，否则回退至原始路径并校验哈希
        if self._cas.exists(version.content_hash):
            return self._cas.read_bytes(version.content_hash, verify=verify_hash)

        local_path = _uri_to_local_path(version.storage_uri)
        if not local_path.is_file():
            raise SourceNotFoundError(
                f"版本 {version.version_number} 未托管于 CAS 且原始文件已不可访问: {local_path}"
            )
        if verify_hash:
            actual_hash, _ = compute_file_sha256(local_path)
            if actual_hash != version.content_hash:
                raise IntegrityError(
                    f"引用模式原始文件已被外部修改，无法还原历史版本 V{version.version_number}: "
                    f"预期哈希 {version.content_hash}，实际 {actual_hash}"
                )
        return local_path.read_bytes()

    def restore_version_to_file(
        self,
        version_id: str,
        destination: Path | str,
        *,
        overwrite: bool = False,
    ) -> Path:
        """将任意历史版本恢复写入到目标路径（恢复后复核 SHA-256）。"""
        version = self.get_version_by_id(version_id)
        if version is None:
            raise EntityNotFoundError(f"资产版本不存在: {version_id}")

        if version.storage_uri.startswith(CAS_URI_PREFIX) or self._cas.exists(version.content_hash):
            restored = self._cas.restore_to(
                version.content_hash,
                destination,
                overwrite=overwrite,
            )
            self._logger.info(
                "已从 CAS 恢复历史版本",
                extra={
                    "version_id": version.id,
                    "asset_id": version.asset_id,
                    "version_number": version.version_number,
                    "destination": str(restored),
                },
            )
            return restored

        content = self.recover_version_content(version_id, verify_hash=True)
        dest = Path(destination).expanduser().resolve()
        if dest.exists() and not overwrite:
            raise StorageError(f"恢复目标文件已存在且未授权覆盖: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp_dest = dest.parent / f".restore.{uuid.uuid4().hex}.tmp"
        try:
            temp_dest.write_bytes(content)
            os.replace(temp_dest, dest)
        except Exception as exc:
            if temp_dest.exists():
                temp_dest.unlink(missing_ok=True)
            raise StorageError(f"恢复引用版本失败: {exc}") from exc
        return dest

    def verify_version_integrity(self, version_id: str) -> bool:
        """校验指定版本底层内容是否存在且 SHA-256 完好。"""
        version = self.get_version_by_id(version_id)
        if version is None:
            raise EntityNotFoundError(f"资产版本不存在: {version_id}")

        if version.storage_uri.startswith(CAS_URI_PREFIX):
            return self._cas.verify_blob(version.content_hash)

        if self._cas.exists(version.content_hash):
            return self._cas.verify_blob(version.content_hash)

        local_path = _uri_to_local_path(version.storage_uri)
        if not local_path.is_file():
            return False
        actual_hash, _ = compute_file_sha256(local_path)
        return actual_hash == version.content_hash
