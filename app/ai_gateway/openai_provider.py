"""OpenAI 官方 API Provider 实现（规范第 2.2 节与第 4 节）。

严格使用官方 OpenAI REST API 与独立配置的 API Key，绝不假设 ChatGPT 订阅含 API 额度，
绝不读取浏览器 Cookie 或会话凭据。凭据缺失时实例化不会崩溃，仅在实际调用时抛出明确异常。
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


class OpenAIProvider(AIProvider):
    """OpenAI GPT API 适配器。"""

    provider_name = "openai"
    API_BASE = "https://api.openai.com/v1"

    def __init__(
        self,
        credentials: CredentialManager,
        *,
        model: str = "gpt-4.1-mini",
        embedding_model: str = "text-embedding-3-small",
        api_base: str | None = None,
        credential_key: str = "openai",
        provider_name: str | None = None,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._credentials = credentials
        self._model = model
        self._embedding_model = embedding_model
        self._api_base = (api_base or self.API_BASE).rstrip("/")
        self._credential_key = credential_key
        if provider_name:
            self.provider_name = provider_name
        self._timeout = timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return self._credentials.has_credential(self._credential_key)

    def default_model(self) -> str:
        return self._model

    def set_model(self, model: str) -> None:
        cleaned = model.strip()
        if not cleaned:
            raise InvalidResponseError("模型名称不能为空", provider=self.provider_name)
        self._model = cleaned

    def available_models(self) -> list[str]:
        return list(dict.fromkeys([self._model, "gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini", "gpt-4o"]))

    def _require_key(self) -> str:
        key = self._credentials.get_credential(self._credential_key)
        if not key:
            raise MissingCredentialsError(
                "尚未配置 OpenAI API Key（请通过 Windows DPAPI 凭据库或 PMOS_OPENAI_API_KEY 配置）",
                provider=self.provider_name,
            )
        return key

    def _map_http_error(self, resp: httpx.Response) -> None:
        body_text = resp.text[:500]
        lowered = body_text.lower()
        if resp.status_code == 401:
            raise InvalidAPIKeyError("OpenAI API Key 无效或已过期", provider=self.provider_name)
        if resp.status_code == 429:
            if "insufficient_quota" in lowered or "quota" in lowered:
                raise QuotaExhaustionError("OpenAI API 额度已耗尽", provider=self.provider_name)
            raise RateLimitError("OpenAI API 触发速率限制", provider=self.provider_name)
        if resp.status_code == 400 and (
            "context_length_exceeded" in lowered or "maximum context length" in lowered
        ):
            raise ContextLengthError("输入内容超过 OpenAI 模型上下文长度上限", provider=self.provider_name)
        if resp.status_code >= 500:
            raise ProviderOutageError(
                f"OpenAI 服务端暂时不可用 (HTTP {resp.status_code})",
                provider=self.provider_name,
            )
        raise InvalidResponseError(
            f"OpenAI API 返回异常状态码 HTTP {resp.status_code}",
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
            "model": self._model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self._api_base}/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise NetworkTimeoutError("OpenAI API 请求超时", provider=self.provider_name) from exc
        except httpx.HTTPError as exc:
            raise ProviderOutageError(f"OpenAI 网络通信异常: {exc}", provider=self.provider_name) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        if resp.status_code >= 400:
            self._map_http_error(resp)

        try:
            data = resp.json()
            raw_text = str(data["choices"][0]["message"]["content"])
        except Exception as exc:
            raise InvalidResponseError(
                f"无法解析 OpenAI 响应结构: {exc}",
                provider=self.provider_name,
                raw_excerpt=resp.text[:500],
            ) from exc

        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        total_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
        est_cost = estimate_cost_usd(self._model, in_tok, out_tok)

        actual_cost_raw = usage.get("cost_usd")
        actual_cost = float(actual_cost_raw) if actual_cost_raw is not None else None

        return ProviderResponse(
            provider_name=self.provider_name,
            model=str(data.get("model") or self._model),
            raw_text=raw_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=total_tok,
            actual_cost_usd=actual_cost,
            estimated_cost_usd=est_cost,
            cost_source="actual" if actual_cost is not None else "estimated",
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
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self._api_base}/embeddings",
                    headers=headers,
                    json={"model": self._embedding_model, "input": content[:16000]},
                )
        except httpx.TimeoutException as exc:
            raise NetworkTimeoutError("OpenAI Embedding 请求超时", provider=self.provider_name) from exc
        except httpx.HTTPError as exc:
            raise ProviderOutageError(
                f"OpenAI Embedding 网络异常: {exc}", provider=self.provider_name
            ) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        if resp.status_code >= 400:
            self._map_http_error(resp)

        try:
            data = resp.json()
            vector = [float(v) for v in data["data"][0]["embedding"]]
        except Exception as exc:
            raise InvalidResponseError(
                f"无法解析 OpenAI Embedding 响应: {exc}",
                provider=self.provider_name,
                raw_excerpt=resp.text[:500],
            ) from exc

        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or usage.get("total_tokens") or 0)
        est_cost = estimate_cost_usd(self._embedding_model, in_tok, 0)
        return EmbeddingResponse(
            provider_name=self.provider_name,
            model=str(data.get("model") or self._embedding_model),
            vector=vector,
            input_tokens=in_tok,
            estimated_cost_usd=est_cost,
            cost_source="estimated",
            latency_ms=latency_ms,
        )
