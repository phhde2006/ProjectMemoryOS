"""基于 Windows DPAPI 的隔离凭据管理模块（Credential Manager）。

安全红线（规范第 6 节、第 16 节）：
- 外部 Provider API Key（OpenAI / Gemini / GitHub / Notion / Figma）仅通过 Windows DPAPI
  用户态加密文件或运行期进程环境变量读取。
- 严禁将任何明文密钥写入 Git 仓库、YAML 配置、SQLite 资产表、Notion、日志或 AI Prompt。
- 所有面向 UI/诊断接口的状态返回仅允许暴露脱敏预览（如 sk-***1234），绝不暴露完整密钥。
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import json
import os
from pathlib import Path
from typing import Any

from app.core.exceptions import MemoryOSError

_ENV_VAR_MAP: dict[str, tuple[str, ...]] = {
    "openai": ("PMOS_OPENAI_API_KEY", "OPENAI_API_KEY"),
    "gemini": ("PMOS_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "github": ("PMOS_GITHUB_TOKEN", "GITHUB_TOKEN"),
    "notion": ("PMOS_NOTION_TOKEN", "NOTION_API_KEY", "NOTION_TOKEN"),
    "figma": ("PMOS_FIGMA_TOKEN", "FIGMA_TOKEN"),
    "local_api": ("PMOS_LOCAL_API_TOKEN",),
    "backup_encryption_key": ("PMOS_BACKUP_ENCRYPTION_KEY",),
}


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(plaintext: bytes) -> bytes:
    if os.name != "nt":
        raise MemoryOSError("当前平台不支持 Windows DPAPI 保护")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(len(plaintext), buf)
    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "ProjectMemoryOS-Credential",
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise MemoryOSError("Windows DPAPI CryptProtectData 加密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if os.name != "nt":
        raise MemoryOSError("当前平台不支持 Windows DPAPI 解密")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = _DATA_BLOB(len(ciphertext), buf)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise MemoryOSError("Windows DPAPI CryptUnprotectData 解密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def mask_secret(secret: str | None) -> str:
    """将密钥转为仅供展示的脱敏掩码，绝不暴露完整内容。"""
    if not secret:
        return ""
    cleaned = secret.strip()
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:3]}***{cleaned[-4:]}"


class CredentialManager:
    """负责安全存取外部服务 API 凭据（DPAPI 加密存储 + 环境变量只读回退）。"""

    def __init__(
        self,
        vault_path: Path | str | None = None,
        *,
        env: dict[str, str] | None = None,
        allow_env_fallback: bool = True,
    ) -> None:
        if vault_path is None:
            local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home())
            self._vault_path = Path(local_app_data) / "ProjectMemoryOS" / "credentials.dpapi.json"
        else:
            self._vault_path = Path(vault_path).expanduser().resolve()
        self._env = env
        self._allow_env_fallback = allow_env_fallback

    @property
    def vault_path(self) -> Path:
        return self._vault_path

    def _read_store(self) -> dict[str, str]:
        if not self._vault_path.is_file():
            return {}
        try:
            raw = json.loads(self._vault_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MemoryOSError(f"读取加密凭据库失败: {exc}") from exc
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items()}

    def _write_store(self, store: dict[str, str]) -> None:
        self._vault_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._vault_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, indent=2), encoding="utf-8")
        os.replace(tmp, self._vault_path)

    def set_credential(self, provider: str, secret: str) -> None:
        """使用 Windows DPAPI 加密保存指定 Provider 凭据。"""
        key = provider.strip().lower()
        cleaned_secret = secret.strip()
        if not key or not cleaned_secret:
            raise MemoryOSError("Provider 名称与凭据内容均不能为空")
        encrypted = _dpapi_protect(cleaned_secret.encode("utf-8"))
        store = self._read_store()
        store[key] = base64.b64encode(encrypted).decode("ascii")
        self._write_store(store)

    def delete_credential(self, provider: str) -> bool:
        key = provider.strip().lower()
        store = self._read_store()
        if key not in store:
            return False
        del store[key]
        self._write_store(store)
        return True

    def get_credential(self, provider: str) -> str | None:
        """按优先级读取凭据：DPAPI 加密库 > 受控环境变量（不抛异常，缺失返回 None）。"""
        key = provider.strip().lower()
        store = self._read_store()
        if key in store:
            ciphertext = base64.b64decode(store[key].encode("ascii"))
            return _dpapi_unprotect(ciphertext).decode("utf-8")

        if self._allow_env_fallback:
            environ = os.environ if self._env is None else self._env
            for env_name in _ENV_VAR_MAP.get(key, (f"PMOS_{key.upper()}_API_KEY",)):
                val = environ.get(env_name, "").strip()
                if val:
                    return val
        return None

    def has_credential(self, provider: str) -> bool:
        return bool(self.get_credential(provider))

    def get_status(self, provider: str) -> dict[str, Any]:
        """返回安全的凭据配置状态（永不返回明文密钥）。"""
        key = provider.strip().lower()
        store = self._read_store()
        source = "none"
        secret: str | None = None
        if key in store:
            source = "dpapi_vault"
            secret = self.get_credential(key)
        elif self._allow_env_fallback:
            environ = os.environ if self._env is None else self._env
            for env_name in _ENV_VAR_MAP.get(key, (f"PMOS_{key.upper()}_API_KEY",)):
                val = environ.get(env_name, "").strip()
                if val:
                    source = f"env:{env_name}"
                    secret = val
                    break
        return {
            "provider": key,
            "configured": bool(secret),
            "source": source,
            "masked_preview": mask_secret(secret),
        }
