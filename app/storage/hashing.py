"""SHA-256 流式内容哈希计算工具。"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from app.core.exceptions import SourceNotFoundError, ValidationError

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def compute_bytes_sha256(data: bytes) -> tuple[str, int]:
    """计算字节序列的 SHA-256 十六进制摘要与字节长度。"""
    digest = hashlib.sha256(data).hexdigest()
    return digest, len(data)


def compute_file_sha256(
    file_path: Path | str,
    chunk_size: int = 1024 * 1024,
) -> tuple[str, int]:
    """以严格只读流式方式计算本地文件的 SHA-256 摘要与字节大小。"""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise SourceNotFoundError(f"无法计算哈希，文件不存在或不是常规文件: {path}")

    hasher = hashlib.sha256()
    total_size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            total_size += len(chunk)
    return hasher.hexdigest(), total_size


def validate_sha256_hex(content_hash: str) -> str:
    """校验并规范化 SHA-256 十六进制字符串。"""
    normalized = content_hash.strip().lower()
    if not _SHA256_RE.match(normalized):
        raise ValidationError(f"非法的 SHA-256 摘要格式: {content_hash!r}")
    return normalized
