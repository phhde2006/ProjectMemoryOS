"""本地 REST API 安全鉴权与网络暴露限制（规范第 13、16 节）。

安全约束：
- 默认仅允许绑定本机回环地址（127.0.0.1 / localhost / ::1），防止意外暴露至局域网或公网。
- 本地鉴权 Token 仅通过 Windows DPAPI 加密库（provider='local_api'）或受控环境变量
  `PMOS_LOCAL_API_TOKEN` 管理，严禁落盘至 YAML 配置、SQLite 或明文日志。
- 校验使用常量时间比对（hmac.compare_digest）防时序侧信道。
"""

from __future__ import annotations

import hmac
import ipaddress
import secrets

from app.core.exceptions import SecurityPolicyError
from app.security.credentials import CredentialManager, mask_secret

_LOOPBACK_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_bind_host(host: str, *, allow_non_loopback: bool = False) -> str:
    """校验 API 监听地址，默认严格限定在回环网络。"""
    cleaned = host.strip()
    if not cleaned:
        raise SecurityPolicyError("API 监听地址不能为空")
    if allow_non_loopback:
        return cleaned

    lower = cleaned.lower()
    if lower in _LOOPBACK_HOSTNAMES:
        return cleaned

    try:
        ip = ipaddress.ip_address(cleaned)
        if ip.is_loopback:
            return cleaned
    except ValueError:
        pass

    raise SecurityPolicyError(
        f"出于安全约束，本地 REST API 默认仅允许监听回环地址 (127.0.0.1 / localhost / ::1)，"
        f"拒绝绑定: {cleaned!r}"
    )


class LocalAPIAuthManager:
    """管理本地 REST API 的 Bearer Token / X-API-Key 鉴权。"""

    PROVIDER_KEY = "local_api"

    def __init__(
        self,
        credentials: CredentialManager,
        *,
        explicit_token: str | None = None,
    ) -> None:
        self._credentials = credentials
        self._explicit_token = explicit_token.strip() if explicit_token else None

    def get_active_token(self, *, auto_generate: bool = False) -> str | None:
        if self._explicit_token:
            return self._explicit_token
        existing = self._credentials.get_credential(self.PROVIDER_KEY)
        if existing:
            return existing
        if auto_generate:
            generated = f"pmos_{secrets.token_urlsafe(32)}"
            self._credentials.set_credential(self.PROVIDER_KEY, generated)
            return generated
        return None

    def get_masked_preview(self) -> str:
        token = self.get_active_token(auto_generate=False)
        return mask_secret(token)

    def verify_headers(
        self,
        *,
        authorization: str | None = None,
        x_api_key: str | None = None,
    ) -> bool:
        expected = self.get_active_token(auto_generate=False)
        if not expected:
            return False

        presented = ""
        if authorization:
            parts = authorization.strip().split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                presented = parts[1].strip()
        if not presented and x_api_key:
            presented = x_api_key.strip()
        if not presented:
            return False

        return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))
