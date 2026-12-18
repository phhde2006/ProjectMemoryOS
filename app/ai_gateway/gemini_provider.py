"""Google Gemini 官方 API Provider 实现（规范第 2.2 节与第 4 节）。

严格使用官方 Gemini REST API 与独立配置的 API Key，不假设 Gemini 消费级订阅包含 API 额度。
凭据缺失时不会崩溃应用，仅在真正发起调用时返回清晰错误。
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.ai_gateway.base import (
    AIProvider,
    AITaskType,
    ContextLengthError,
    EmbeddingResponse,
    InvalidAPIKeyError,
    InvalidResponseError,
    MissingCredentialsError,
    NetworkTimeoutError,
    ProviderOutageError,
    ProviderResponse,
    QuotaExhaustionError,
    RateLimitError,
)
from app.ai_gateway.cost_control import estimate_cost_usd
from app.ai_gateway.prompts import PromptManager
from app.security.credentials import CredentialManager


class GeminiProvider(AIProvider):
    """Google Gemini API 适配器。"""

    provider_name = "gemini"
    API_BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        credentials: CredentialManager,
        *,
        model: str = "gemini-2.5-flash",
        embedding_model: str = "text-embedding-004",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._credentials = credentials
        self._model = model
        self._embedding_model = embedding_model
        self._timeout = timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return self._credentials.has_credential("gemini")

    def default_model(self) -> str:
        return self._model

    def set_model(self, model: str) -> None:
        cleaned = model.strip()
        if not cleaned:
            raise InvalidResponseError("模型名称不能为空", provider=self.provider_name)
        self._model = cleaned

    def available_models(self) -> list[str]:
        return list(dict.fromkeys([self._model, "gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"]))

    def _require_key(self) -> str:
        key = self._credentials.get_credential("gemini")
        if not key:
            raise MissingCredentialsError(
                "尚未配置 Google Gemini API Key（请通过 Windows DPAPI 凭据库或 PMOS_GEMINI_API_KEY 配置）",
                provider=self.provider_name,
            )
        return key

    def _map_http_error(self, resp: httpx.Response) -> None:
        body_text = resp.text[:500]
        lowered = body_text.lower()
        if resp.status_code in (401, 403) or "api_key_invalid" in lowered:
            raise InvalidAPIKeyError("Google Gemini API Key 无效或权限不足", provider=self.provider_name)
        if resp.status_code == 429:
            if "quota" in lowered or "resource_exhausted" in lowered:
                if "rate" in lowered:
                    raise RateLimitError("Gemini API 触发速率限制", provider=self.provider_name)
                raise QuotaExhaustionError("Gemini API 配额已耗尽", provider=self.provider_name)
            raise RateLimitError("Gemini API 触发速率限制", provider=self.provider_name)
        if resp.status_code == 400 and ("token" in lowered or "context" in lowered or "exceeds" in lowered):
            raise ContextLengthError("输入内容超过 Gemini 模型上下文上限", provider=self.provider_name)
        if resp.status_code >= 500:
            raise ProviderOutageError(
                f"Gemini 服务端暂时不可用 (HTTP {resp.status_code})",
                provider=self.provider_name,
            )
        raise InvalidResponseError(
            f"Gemini API 返回异常状态码 HTTP {resp.status_code}",
            provider=self.provider_name,
            raw_excerpt=body_text,
        )

    async def analyze(
        self,
        task: str,
        content: str,
        context: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        api_key = self._require_key()
        system_prompt, user_prompt = PromptManager.build_messages(task, content, context)
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        # 通过请求头传递 API Key，避免密钥出现在 URL 日志中
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self.API_BASE}/models/{self._model}:generateContent",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise NetworkTimeoutError("Gemini API 请求超时", provider=self.provider_name) from exc
        except httpx.HTTPError as exc:
            raise ProviderOutageError(f"Gemini 网络通信异常: {exc}", provider=self.provider_name) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        if resp.status_code >= 400:
            self._map_http_error(resp)

        try:
            data = resp.json()
            parts = data["candidates"][0]["content"]["parts"]
            raw_text = "".join(str(p.get("text", "")) for p in parts)
        except Exception as exc:
            raise InvalidResponseError(
                f"无法解析 Gemini 响应结构: {exc}",
                provider=self.provider_name,
                raw_excerpt=resp.text[:500],
            ) from exc

        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount") or 0)
        out_tok = int(usage.get("candidatesTokenCount") or 0)
        total_tok = int(usage.get("totalTokenCount") or (in_tok + out_tok))
        est_cost = estimate_cost_usd(self._model, in_tok, out_tok)

        return ProviderResponse(
            provider_name=self.provider_name,
            model=self._model,
            raw_text=raw_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=total_tok,
            actual_cost_usd=None,
            estimated_cost_usd=est_cost,
            cost_source="estimated",
            latency_ms=latency_ms,
        )

    async def classify(self, content: str) -> ProviderResponse:
        return await self.analyze(AITaskType.ASSET_CLASSIFICATION.value, content)

    async def summarize(self, content: str) -> ProviderResponse:
        return await self.analyze(AITaskType.ASSET_SUMMARIZATION.value, content)

    async def extract_knowledge(self, content: str) -> ProviderResponse:
        return await self.analyze(AITaskType.KNOWLEDGE_EXTRACTION.value, content)

    async def evaluate_reusability(self, content: str) -> ProviderResponse:
        return await self.analyze(AITaskType.REUSABILITY_EVALUATION.value, content)

    async def generate_embeddings(self, content: str) -> EmbeddingResponse:
        api_key = self._require_key()
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self.API_BASE}/models/{self._embedding_model}:embedContent",
                    headers=headers,
                    json={"content": {"parts": [{"text": content[:16000]}]}},
                )
        except httpx.TimeoutException as exc:
            raise NetworkTimeoutError("Gemini Embedding 请求超时", provider=self.provider_name) from exc
        except httpx.HTTPError as exc:
            raise ProviderOutageError(
                f"Gemini Embedding 网络异常: {exc}", provider=self.provider_name
            ) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        if resp.status_code >= 400:
            self._map_http_error(resp)

        try:
            data = resp.json()
            vector = [float(v) for v in data["embedding"]["values"]]
        except Exception as exc:
            raise InvalidResponseError(
                f"无法解析 Gemini Embedding 响应: {exc}",
                provider=self.provider_name,
                raw_excerpt=resp.text[:500],
            ) from exc

        est_tokens = max(1, len(content) // 4)
        est_cost = estimate_cost_usd(self._embedding_model, est_tokens, 0)
        return EmbeddingResponse(
            provider_name=self.provider_name,
            model=self._embedding_model,
            vector=vector,
            input_tokens=est_tokens,
            estimated_cost_usd=est_cost,
            cost_source="estimated",
            latency_ms=latency_ms,
        )
