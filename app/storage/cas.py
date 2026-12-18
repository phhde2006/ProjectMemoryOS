"""内容寻址存储（Content-Addressed Storage, CAS）实现。

遵循核心存储原则：
1. 以 SHA-256 作为对象地址（objects/<h[:2]>/<h[2:4]>/<h>），杜绝重复存储相同内容。
2. 写入采用同目录临时文件 -> fsync -> 原子替换（os.replace），保证并发与崩溃安全。
3. 严禁修改、移动或删除用户原始文件；对象写入后默认只读不可变。
4. 任意历史版本均可按 SHA-256 校验并安全恢复至目标路径。
"""

from __future__ import annotations

import os
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.core.exceptions import IntegrityError, SourceNotFoundError, StorageError
from app.storage.hashing import compute_bytes_sha256, compute_file_sha256, validate_sha256_hex

CAS_URI_PREFIX = "cas://sha256/"


@dataclass(frozen=True)
class StoredBlob:
    """CAS 写入操作返回的对象元信息。"""

    content_hash: str
    file_size: int
    storage_uri: str
    blob_path: Path
    deduplicated: bool


class ContentAddressedStorage:
    """基于 SHA-256 的不可变内容寻址对象仓库。"""

    def __init__(
        self,
        root_dir: Path | str,
        chunk_size: int = 1024 * 1024,
        mark_readonly: bool = True,
    ) -> None:
        self._root_dir = Path(root_dir).resolve()
        self._chunk_size = chunk_size
        self._mark_readonly = mark_readonly
        self._root_dir.mkdir(parents=True, exist_ok=True)

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    @staticmethod
    def build_uri(content_hash: str) -> str:
        normalized = validate_sha256_hex(content_hash)
        return f"{CAS_URI_PREFIX}{normalized}"

    @staticmethod
    def parse_uri(storage_uri: str) -> str:
        if not storage_uri.startswith(CAS_URI_PREFIX):
            raise StorageError(f"不是有效的 CAS 存储 URI: {storage_uri!r}")
        return validate_sha256_hex(storage_uri[len(CAS_URI_PREFIX) :])

    def get_blob_path(self, content_hash: str) -> Path:
        normalized = validate_sha256_hex(content_hash)
        return self._root_dir / normalized[:2] / normalized[2:4] / normalized

    def exists(self, content_hash: str) -> bool:
        return self.get_blob_path(content_hash).is_file()

    def count_objects(self) -> int:
        if not self._root_dir.exists():
            return 0
        count = 0
        for item in self._root_dir.rglob("*"):
            if item.is_file() and not item.name.endswith(".tmp"):
                count += 1
        return count

    def store_bytes(self, data: bytes) -> StoredBlob:
        """将内存字节内容原子写入 CAS，若相同哈希已存在则去重复用。"""
        content_hash, file_size = compute_bytes_sha256(data)
        blob_path = self.get_blob_path(content_hash)
        uri = self.build_uri(content_hash)

        if blob_path.is_file():
            self._verify_existing_blob(blob_path, content_hash, file_size)
            return StoredBlob(
                content_hash=content_hash,
                file_size=file_size,
                storage_uri=uri,
                blob_path=blob_path,
                deduplicated=True,
            )

        blob_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = blob_path.parent / f".{content_hash}.{uuid.uuid4().hex}.tmp"
        try:
            with temp_path.open("wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            self._commit_temp_file(temp_path, blob_path)
        except Exception as exc:
            self._safe_unlink(temp_path)
            if isinstance(exc, StorageError):
                raise
            raise StorageError(f"写入 CAS 对象失败 ({content_hash}): {exc}") from exc

        return StoredBlob(
            content_hash=content_hash,
            file_size=file_size,
            storage_uri=uri,
            blob_path=blob_path,
            deduplicated=False,
        )

    def store_file(self, source_path: Path | str) -> StoredBlob:
        """以严格只读方式复制本地文件至 CAS，不改动原文件，相同内容自动去重。"""
        src = Path(source_path)
        if not src.exists() or not src.is_file():
            raise SourceNotFoundError(f"待入库文件不存在: {src}")

        content_hash, file_size = compute_file_sha256(src, chunk_size=self._chunk_size)
        blob_path = self.get_blob_path(content_hash)
        uri = self.build_uri(content_hash)

        if blob_path.is_file():
            self._verify_existing_blob(blob_path, content_hash, file_size)
            return StoredBlob(
                content_hash=content_hash,
                file_size=file_size,
                storage_uri=uri,
                blob_path=blob_path,
                deduplicated=True,
            )

        blob_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = blob_path.parent / f".{content_hash}.{uuid.uuid4().hex}.tmp"
        try:
            with src.open("rb") as reader, temp_path.open("wb") as writer:
                while True:
                    chunk = reader.read(self._chunk_size)
                    if not chunk:
                        break
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())

            # 写入后复核临时文件哈希，防止复制期间源文件被外部进程并发修改
            copied_hash, copied_size = compute_file_sha256(temp_path, chunk_size=self._chunk_size)
            if copied_hash != content_hash or copied_size != file_size:
                raise IntegrityError(
                    f"复制期间源文件发生变化，预期哈希 {content_hash}，实际 {copied_hash}"
                )
            self._commit_temp_file(temp_path, blob_path)
        except Exception as exc:
            self._safe_unlink(temp_path)
            if isinstance(exc, StorageError):
                raise
            raise StorageError(f"复制文件至 CAS 失败 ({src}): {exc}") from exc

        return StoredBlob(
            content_hash=content_hash,
            file_size=file_size,
            storage_uri=uri,
            blob_path=blob_path,
            deduplicated=False,
        )

    def read_bytes(self, content_hash: str, verify: bool = True) -> bytes:
        """从 CAS 读取对象字节，默认执行 SHA-256 完整性校验。"""
        normalized = validate_sha256_hex(content_hash)
        blob_path = self.get_blob_path(normalized)
        if not blob_path.is_file():
            raise SourceNotFoundError(f"CAS 中不存在目标对象: {normalized}")

        data = blob_path.read_bytes()
        if verify:
            actual_hash, _ = compute_bytes_sha256(data)
            if actual_hash != normalized:
                raise IntegrityError(
                    f"CAS 对象完整性校验失败: 预期 {normalized}，实际 {actual_hash}"
                )
        return data

    def verify_blob(self, content_hash: str) -> bool:
        """重新计算对象哈希，校验 CAS 物理文件是否完好无损。"""
        normalized = validate_sha256_hex(content_hash)
        blob_path = self.get_blob_path(normalized)
        if not blob_path.is_file():
            return False
        actual_hash, _ = compute_file_sha256(blob_path, chunk_size=self._chunk_size)
        return actual_hash == normalized

    def restore_to(
        self,
        content_hash: str,
        destination: Path | str,
        overwrite: bool = False,
    ) -> Path:
        """将指定 SHA-256 对象安全恢复到目标路径，恢复后二次校验完整性。"""
        normalized = validate_sha256_hex(content_hash)
        blob_path = self.get_blob_path(normalized)
        if not blob_path.is_file():
            raise SourceNotFoundError(f"CAS 中不存在目标对象，无法恢复: {normalized}")

        dest = Path(destination).expanduser().resolve()
        if dest.exists() and not overwrite:
            raise StorageError(f"恢复目标文件已存在且未授权覆盖: {dest}")

        dest.parent.mkdir(parents=True, exist_ok=True)
        temp_dest = dest.parent / f".restore.{uuid.uuid4().hex}.tmp"
        try:
            with blob_path.open("rb") as reader, temp_dest.open("wb") as writer:
                while True:
                    chunk = reader.read(self._chunk_size)
                    if not chunk:
                        break
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())

            restored_hash, _ = compute_file_sha256(temp_dest, chunk_size=self._chunk_size)
            if restored_hash != normalized:
                raise IntegrityError(
                    f"恢复内容完整性校验失败: 预期 {normalized}，实际 {restored_hash}"
                )
            os.replace(temp_dest, dest)
        except Exception as exc:
            self._safe_unlink(temp_dest)
            if isinstance(exc, StorageError):
                raise
            raise StorageError(f"恢复 CAS 对象失败 ({normalized} -> {dest}): {exc}") from exc
        return dest

    def _verify_existing_blob(
        self,
        blob_path: Path,
        expected_hash: str,
        expected_size: int,
    ) -> None:
        actual_size = blob_path.stat().st_size
        if actual_size != expected_size:
            raise IntegrityError(
                f"已存在 CAS 对象大小异常 ({expected_hash}): 预期 {expected_size}，实际 {actual_size}"
            )
        actual_hash, _ = compute_file_sha256(blob_path, chunk_size=self._chunk_size)
        if actual_hash != expected_hash:
            raise IntegrityError(
                f"已存在 CAS 对象哈希损坏 ({expected_hash}): 实际 {actual_hash}"
            )

    def _commit_temp_file(self, temp_path: Path, blob_path: Path) -> None:
        if blob_path.is_file():
            # 并发竞态下另一个线程已完成写入，清理临时文件即可
            self._safe_unlink(temp_path)
            return
        os.replace(temp_path, blob_path)
        if self._mark_readonly:
            try:
                os.chmod(blob_path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
            except OSError:
                pass

    @staticmethod
    def _safe_unlink(path: Path) -> None:
        try:
            if path.exists():
                os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                path.unlink()
        except OSError:
            pass
