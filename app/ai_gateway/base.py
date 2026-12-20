"""AI Provider 统一抽象接口、响应对象与故障异常体系（规范第 4 节）。

严禁在应用模块中直接调用外部 AI SDK；所有 AI 调用均通过 AIProvider 与 AIGateway 路由。
严禁部署本地 LLM（不依赖 Ollama / llama.cpp / 本地权重）。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.exceptions import MemoryOSError


class AITaskType(StrEnum):
    CODE_ANALYSIS = "code_analysis"
    PROJECT_ARCHITECTURE_ANALYSIS = "project_architecture_analysis"
    LARGE_DOCUMENT_ANALYSIS = "large_document_analysis"
    IMAGE_UNDERSTANDING = "image_understanding"
    KNOWLEDGE_EXTRACTION = "knowledge_extraction"
    ASSET_CLASSIFICATION = "asset_classification"
    ASSET_SUMMARIZATION = "asset_summarization"
    REUSABILITY_EVALUATION = "reusability_evaluation"
    COMPLEX_CROSS_VALIDATION = "complex_cross_validation"
    EMBEDDING = "embedding"
    # v2.0 LLM Wiki 与个人认知模型任务类型
    WIKI_EXTRACT = "wiki_extract"
    RELATION_IDENTIFY = "relation_identify"
    CONFLICT_DETECT = "conflict_detect"
    MEMORY_EXTRACT = "memory_extract"
    PERIODIC_REVIEW = "periodic_review"


class ProviderError(MemoryOSError):
    """AI Provider 调用基础异常。"""

    error_code: str = "provider_error"
    retryable: bool = False

    def __init__(self, message: str, *, provider: str = "", raw_excerpt: str = "") -> None:
        super().__init__(message)
        self.provider = provider
        self.raw_excerpt = raw_excerpt[:500]
        self.usage: ProviderResponse | None = None


class MissingCredentialsError(ProviderError):
    error_code = "missing_credentials"
    retryable = False


class InvalidAPIKeyError(ProviderError):
    error_code = "invalid_api_key"
    retryable = False


class RateLimitError(ProviderError):
    error_code = "rate_limit"
    retryable = True


class NetworkTimeoutError(ProviderError):
    error_code = "network_timeout"
    retryable = True


class ProviderOutageError(ProviderError):
    error_code = "provider_outage"
    retryable = True


class InvalidResponseError(ProviderError):
    error_code = "invalid_response"
    retryable = True


class ContextLengthError(ProviderError):
    error_code = "context_length_exceeded"
    retryable = False


class QuotaExhaustionError(ProviderError):
    error_code = "quota_exhausted"
    retryable = False


class BudgetExceededError(ProviderError):
    error_code = "budget_exceeded"
    retryable = False


class AIConsentRequiredError(ProviderError):
    error_code = "ai_consent_required"
    retryable = False


class ProviderResponse(BaseModel):
    """统一的外部 AI 文本/JSON 响应封装。"""

    model_config = ConfigDict(frozen=True)

    provider_name: str
    model: str
    raw_text: str
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    actual_cost_usd: float | None = Field(default=None, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    cost_source: Literal["actual", "estimated"] = "estimated"
    latency_ms: int = Field(default=0, ge=0)


class EmbeddingResponse(BaseModel):
    """统一的外部 Embedding 向量响应封装。"""

    model_config = ConfigDict(frozen=True)

    provider_name: str
    model: str
    vector: list[float]
    input_tokens: int = Field(default=0, ge=0)
    actual_cost_usd: float | None = Field(default=None, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    cost_source: Literal["actual", "estimated"] = "estimated"
    latency_ms: int = Field(default=0, ge=0)


class AIProvider(ABC):
    """规范第 4 节定义的统一 AIProvider 抽象基类。"""

    provider_name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """检查当前 Provider 是否已配置可用凭据（缺失时返回 False，绝不崩溃）。"""
        raise NotImplementedError

    @abstractmethod
    def default_model(self) -> str:
        raise NotImplementedError

    def embedding_model(self) -> str:
        return getattr(self, "_embedding_model", None) or self.default_model()

    def set_model(self, model: str) -> None:
        """运行期动态切换默认模型（不改动业务逻辑）。"""
        raise NotImplementedError(f"Provider {self.provider_name} 尚未实现动态切换模型")

    def available_models(self) -> list[str]:
        """返回该 Provider 推荐可切换的官方模型清单。"""
        return [self.default_model()]

    @abstractmethod
    async def analyze(
        self,
        task: str,
        content: str,
        context: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    async def classify(self, content: str) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    async def summarize(self, content: str) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    async def extract_knowledge(self, content: str) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    async def evaluate_reusability(self, content: str) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    async def generate_embeddings(self, content: str) -> EmbeddingResponse:
        raise NotImplementedError
