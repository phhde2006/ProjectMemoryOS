"""随数据库归档的个人资料。只保存五个字段的密文，不复制设备凭据或客户端授权。"""

import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.exceptions import IntegrityError
from app.security.private_identity import PrivateIdentity, validate_fields

ARCHIVE_NAME = "private/identity.v1.enc"
_HEADER = b"PMOS-IDENTITY-1\0"
_CONTEXT = b"ProjectMemoryOS/backup/private-identity/v1"


def _key(master: bytes, salt: bytes) -> bytes:
    if len(master) != 32:
        raise IntegrityError("备份密钥长度无效。")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=_CONTEXT).derive(master)


def pack_identity(store: PrivateIdentity, master: bytes, backup_id: str) -> bytes:
    # 记录明文仅存在于进程内存，临时目录中也只出现密文。
    fields = store.backup_fields()
    plaintext = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    salt, nonce = os.urandom(16), os.urandom(12)
    prefix = _HEADER + salt + nonce
    aad = prefix + backup_id.encode("ascii")
    return prefix + AESGCM(_key(master, salt)).encrypt(nonce, plaintext, aad)


def unpack_identity(blob: bytes, master: bytes, backup_id: str) -> dict[str, str]:
    try:
        n = len(_HEADER)
        if not blob.startswith(_HEADER) or not n + 44 < len(blob) <= 16384 or not backup_id:
            raise ValueError
        prefix, ciphertext = blob[:n + 28], blob[n + 28:]
        salt, nonce = prefix[n:n + 16], prefix[-12:]
        clear = AESGCM(_key(master, salt)).decrypt(nonce, ciphertext, prefix + backup_id.encode("ascii"))
        return validate_fields(json.loads(clear.decode("utf-8")))
    except Exception:
        raise IntegrityError("加密个人资料校验失败，未恢复。") from None


def read_checked(folder: Path, manifest: dict, master: bytes | None) -> dict[str, str] | None:
    expected = manifest.get("includes_private_identity", False)
    file = folder / ARCHIVE_NAME
    if type(expected) is not bool or expected != file.is_file():
        raise IntegrityError("个人资料的归档清单与文件不一致。")
    if not expected:
        return None
    if not master or manifest.get("encrypted") is not True or file.stat().st_size > 16384:
        raise IntegrityError("个人资料必须保存在加密归档中。")
    return unpack_identity(file.read_bytes(), master, manifest.get("backup_id", ""))
