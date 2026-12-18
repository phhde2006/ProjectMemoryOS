"""Notion REST API v1 轻量客户端（支持 DPAPI 凭据隔离、瞬时故障退避与 MockTransport 测试）。"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.core.config import NotionConfig
from app.core.exceptions import MemoryOSError
from app.security.credentials import CredentialManager


class NotionSyncError(MemoryOSError):
    """Notion API 调用与同步基类异常。"""


class NotionAuthError(NotionSyncError):
    """缺少或无效的 Notion Integration Token（401/403，不可盲目重试）。"""


class NotionRateLimitError(NotionSyncError):
    """触及 Notion API 429 速率限制。"""


class NotionUnavailableError(NotionSyncError):
    """Notion 服务不可达、超时或 5xx 故障。"""


class NotionAPIClient:
    """基于 httpx 的 Notion 官方 REST API 客户端。"""

    def __init__(
        self,
        credentials: CredentialManager,
        config: NotionConfig | None = None,
        *,
        http_client: httpx.Client | None = None,
        retry_backoff_seconds: float = 0.25,
        logger: logging.Logger | None = None,
    ) -> None:
        self._credentials = credentials
        self._config = config or NotionConfig()
        self._external_client = http_client
        self._retry_backoff = retry_backoff_seconds
        self._logger = logger or logging.getLogger("pmos.notion.client")

    def has_token(self) -> bool:
        return self._credentials.has_credential("notion")

    def _require_headers(self) -> dict[str, str]:
        token = self._credentials.get_credential("notion")
        if not token:
            raise NotionAuthError(
                "Blocked by external authorization: 尚未在 Windows DPAPI 凭据库或环境变量中配置 Notion Token"
            )
        return {
            "Authorization": f"Bearer {token}",
            "Notion-Version": self._config.notion_version,
            "Content-Type": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = self._require_headers()
        base_url = self._config.api_base_url.rstrip("/")
        url = f"{base_url}/{path.lstrip('/')}"
        max_attempts = max(1, self._config.max_retries + 1)

        last_exc: Exception | None = None
        for attempt in range(max_attempts):
            try:
                if self._external_client is not None:
                    resp = self._external_client.request(
                        method, url, headers=headers, json=json_body, timeout=20.0
                    )
                else:
                    with httpx.Client(timeout=20.0) as client:
                        resp = client.request(method, url, headers=headers, json=json_body)
            except httpx.HTTPError as exc:
                last_exc = NotionUnavailableError(f"Notion 网络连接失败: {exc}")
                if attempt + 1 < max_attempts:
                    time.sleep(self._retry_backoff * (2**attempt))
                    continue
                raise last_exc from exc

            if resp.status_code in (401, 403):
                raise NotionAuthError(
                    f"Notion 鉴权失败 (HTTP {resp.status_code})，请确认 Integration Token 与页面授权范围"
                )
            if resp.status_code == 429:
                last_exc = NotionRateLimitError("Notion API 速率限制 (HTTP 429)")
                if attempt + 1 < max_attempts:
                    retry_after = float(resp.headers.get("Retry-After", self._retry_backoff * (2**attempt)))
                    time.sleep(min(retry_after, 2.0))
                    continue
                raise last_exc
            if resp.status_code >= 500:
                last_exc = NotionUnavailableError(f"Notion 服务端异常 (HTTP {resp.status_code})")
                if attempt + 1 < max_attempts:
                    time.sleep(self._retry_backoff * (2**attempt))
                    continue
                raise last_exc
            if resp.status_code >= 400:
                raise NotionSyncError(f"Notion API 请求失败 (HTTP {resp.status_code}): {resp.text[:300]}")

            data = resp.json()
            if not isinstance(data, dict):
                raise NotionSyncError("Notion API 返回了非预期的非对象 JSON")
            return data

        assert last_exc is not None
        raise last_exc

    def create_database(
        self,
        *,
        parent_page_id: str,
        title: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {
            "parent": {"type": "page_id", "page_id": parent_page_id},
            "title": [{"type": "text", "text": {"content": title}}],
            "properties": properties,
        }
        return self._request("POST", "/databases", json_body=payload)

    def retrieve_database(self, database_id: str) -> dict[str, Any]:
        return self._request("GET", f"/databases/{database_id}")

    def create_page(
        self,
        *,
        database_id: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {
            "parent": {"database_id": database_id},
            "properties": properties,
        }
        return self._request("POST", "/pages", json_body=payload)

    def retrieve_page(self, page_id: str) -> dict[str, Any]:
        return self._request("GET", f"/pages/{page_id}")

    def update_page(
        self,
        *,
        page_id: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        return self._request("PATCH", f"/pages/{page_id}", json_body={"properties": properties})

    def query_database(
        self,
        database_id: str,
        *,
        filter_payload: dict[str, Any] | None = None,
        start_cursor: str | None = None,
        page_size: int = 100,
    ) -> dict[str, Any]:
        """分页查询指定 Notion 数据库页面列表（用于受控双向拉取同步）。"""
        payload: dict[str, Any] = {"page_size": max(1, min(page_size, 100))}
        if filter_payload:
            payload["filter"] = filter_payload
        if start_cursor:
            payload["start_cursor"] = start_cursor
        return self._request("POST", f"/databases/{database_id}/query", json_body=payload)
