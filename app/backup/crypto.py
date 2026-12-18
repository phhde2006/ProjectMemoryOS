"""备份归档认证加密模块（AES-256-GCM，密钥与备份包严格分离）。

安全原则（规范第 15、16 节）：
- 使用 AES-256-GCM 认证加密保护外部/异地备份归档，任何单字节篡改均可被立即检出。
- 加密主密钥（32 字节随机熵）仅保存于 Windows DPAPI 凭据库或用户独立保管的离线密钥介质，
  严禁与备份归档存放在同一压缩包或同一备份目录。
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.exceptions import IntegrityError, SecurityPolicyError, ValidationError
from app.security.credentials import CredentialManager

MAGIC_HEADER = b"PMOSBAK1"
NONCE_LENGTH = 12
FINGERPRINT_LENGTH = 16
HEADER_TOTAL_LENGTH = len(MAGIC_HEADER) + NONCE_LENGTH + FINGERPRINT_LENGTH


def compute_key_fingerprint(key_bytes: bytes) -> str:
    """计算密钥的不可逆 16 位十六进制指纹（仅用于恢复时核对密钥匹配，无法反推密钥）。"""
    return hashlib.sha256(key_bytes).hexdigest()[:FINGERPRINT_LENGTH]


class BackupCryptoManager:
    """管理备份 AES-256 主密钥（DPAPI 隔离存储）与归档文件认证加解密。"""

    PROVIDER_KEY = "backup_encryption_key"

    def __init__(self, credentials: CredentialManager) -> None:
        self._credentials = credentials

    def get_or_create_key(self) -> tuple[bytes, str]:
        """从 Windows DPAPI 读取主密钥；首次使用时自动生成 256-bit 随机密钥并加密保存。"""
        existing = self._credentials.get_credential(self.PROVIDER_KEY)
        if existing:
            key = self._decode_key(existing)
            return key, compute_key_fingerprint(key)

        new_key = secrets.token_bytes(32)
        encoded = base64.urlsafe_b64encode(new_key).decode("ascii")
        self._credentials.set_credential(self.PROVIDER_KEY, encoded)
        return new_key, compute_key_fingerprint(new_key)

    def get_key_if_present(self) -> tuple[bytes, str] | None:
        existing = self._credentials.get_credential(self.PROVIDER_KEY)
        if not existing:
            return None
        key = self._decode_key(existing)
        return key, compute_key_fingerprint(key)

    @staticmethod
    def _decode_key(raw_b64: str) -> bytes:
        try:
            key = base64.urlsafe_b64decode(raw_b64.strip().encode("ascii"))
        except Exception as exc:  # noqa: BLE001
            raise ValidationError(f"备份密钥格式无效（应为 Base64 编码的 32 字节 AES-256 密钥）: {exc}") from exc
        if len(key) != 32:
            raise ValidationError(f"备份密钥长度必须为 32 字节（当前 {len(key)} 字节）")
        return key

    def export_key_to_separate_file(
        self,
        target_key_file: Path | str,
        *,
        forbidden_backup_dirs: list[Path] | None = None,
    ) -> str:
        """将加密主密钥导出至用户指定的独立离线路径，禁止写入任何备份目录内部。"""
        target = Path(target_key_file).expanduser().resolve()
        for bdir in forbidden_backup_dirs or []:
            resolved_bdir = bdir.expanduser().resolve()
            try:
                target.relative_to(resolved_bdir)
                raise SecurityPolicyError(
                    f"安全红线：加密密钥严禁与备份归档保存在同一目录下 ({resolved_bdir})，请选择独立路径"
                )
            except ValueError:
                continue

        key, fp = self.get_or_create_key()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(base64.urlsafe_b64encode(key).decode("ascii"), encoding="utf-8")
        return fp

    @classmethod
    def load_key_from_file(cls, key_file: Path | str) -> tuple[bytes, str]:
        path = Path(key_file).expanduser().resolve()
        if not path.is_file():
            raise ValidationError(f"指定的独立密钥文件不存在: {path}")
        raw = path.read_text(encoding="utf-8").strip()
        key = cls._decode_key(raw)
        return key, compute_key_fingerprint(key)

    @staticmethod
    def encrypt_file(
        plaintext_path: Path,
        output_path: Path,
        *,
        key_bytes: bytes,
    ) -> str:
        """使用 AES-256-GCM 认证加密整个归档文件，返回密钥指纹。"""
        if len(key_bytes) != 32:
            raise ValidationError("AES-256 加密密钥长度必须为 32 字节")
        plaintext = plaintext_path.read_bytes()
        nonce = os.urandom(NONCE_LENGTH)
        fp = compute_key_fingerprint(key_bytes)
        header = MAGIC_HEADER + nonce + fp.encode("ascii")
        aesgcm = AESGCM(key_bytes)
        ciphertext = aesgcm.encrypt(nonce, plaintext, associated_data=header)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_bytes(header + ciphertext)
        os.replace(tmp, output_path)
        return fp

    @staticmethod
    def decrypt_file(
        encrypted_path: Path,
        output_path: Path,
        *,
        key_bytes: bytes,
    ) -> str:
        """校验头部指纹并使用 AES-256-GCM 解密归档文件；篡改或错密钥立刻抛出 IntegrityError。"""
        if len(key_bytes) != 32:
            raise ValidationError("AES-256 解密密钥长度必须为 32 字节")
        blob = encrypted_path.read_bytes()
        if len(blob) < HEADER_TOTAL_LENGTH + 16:
            raise IntegrityError("加密备份文件格式损坏或长度异常")

        magic = blob[: len(MAGIC_HEADER)]
        if magic != MAGIC_HEADER:
            raise IntegrityError("加密备份文件魔数校验失败（非有效 PMOS 加密备份）")

        nonce = blob[len(MAGIC_HEADER) : len(MAGIC_HEADER) + NONCE_LENGTH]
        recorded_fp = blob[len(MAGIC_HEADER) + NONCE_LENGTH : HEADER_TOTAL_LENGTH].decode(
            "ascii", errors="replace"
        )
        header = blob[:HEADER_TOTAL_LENGTH]
        ciphertext = blob[HEADER_TOTAL_LENGTH:]

        actual_fp = compute_key_fingerprint(key_bytes)
        if recorded_fp != actual_fp:
            raise IntegrityError(
                f"解密密钥指纹不匹配（归档要求 {recorded_fp}，当前提供 {actual_fp}）"
            )

        aesgcm = AESGCM(key_bytes)
        try:
            plaintext = aesgcm.decrypt(nonce, ciphertext, associated_data=header)
        except InvalidTag as exc:
            raise IntegrityError(
                "AES-256-GCM 认证标签校验失败：加密备份文件已被篡改、损坏或密钥无效"
            ) from exc

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_bytes(plaintext)
        os.replace(tmp, output_path)
        return recorded_fp
