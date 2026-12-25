"""统一 AI Provider 网关门面（AIGateway）。

所有应用核心模块必须通过 AIGateway 发起 AI 请求，禁止绕过网关直连外部 SDK。
内置 6 重保护：
1. 敏感内容硬拦截（sensitive_excluded 绝不上传外部 AI）
2. 显式 AI 处理授权检查（consent）
3. 单任务 Token 上限与日/月消费预算强制校验（CostController）
4. 有界指数退避重试（RetryManager）
5. 版本化 JSON Schema 强校验（ResultValidator），失败自动入库 failed_ai_analyses
6. 严禁静默切换未授权付费 Provider
"""

from __future__ import annotations

import asyncio
import functools
import logging
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

from app.ai_gateway.base import (
    AIConsentRequiredError,
    AIProvider,
    AITaskType,
    EmbeddingResponse,
    ProviderError,
    MissingCredentialsError,
)
from app.ai_gateway.cost_control import (
    CostController,
    TokenTracker,
    UsageSummary,
    estimate_tokens_from_text,
    estimate_cost_usd,
)
from app.ai_gateway.retry import RetryManager
from app.ai_gateway.router import ModelRouter, ProviderRegistry
from app.ai_gateway.schemas import (
    AssetClassificationOutput,
    AssetSummaryOutput,
    ConflictDetectionOutput,
    KnowledgeExtractionOutput,
    MemoryExtractionOutput,
    PeriodicReviewOutput,
    RelationIdentificationOutput,
    ResultValidator,
    ReusabilityEvaluationOutput,
    WikiKnowledgeExtractionOutput,
)
from app.core.audit import AuditManager
from app.core.exceptions import MemoryOSError
from app.security.screening import SensitiveContentScreener
from app.storage.database import DatabaseManager

TOut = TypeVar("TOut", bound=BaseModel)


class FailedAIAnalysis(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    provider: str
    model: str
    task_type: str
    target_ref: str
    error_type: str
    error_message: str
    raw_response_excerpt: str
    retry_count: int
    status: str
    created_at: str
    updated_at: str


class GatewayResult(BaseModel, Generic[TOut]):
    model_config = ConfigDict(frozen=True)

    data: TOut
    provider_name: str
    model: str
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    actual_cost_usd: float | None = None
    cost_source: str = "estimated"
    retries_used: int = 0
    used_fallback: bool = False


def _serialize_budget(fn):
    """Serialize pre-flight and accounting across processes sharing this ledger."""
    @functools.wraps(fn)
    async def wrapped(self, *args, **kwargs):
        from app.workbench.lock import exclusive
        for _ in range(1200):
            lease = exclusive(self._db.db_path, "ai")
            if lease is not None:
                with lease:
                    return await fn(self, *args, **kwargs)
            await asyncio.sleep(.1)
        raise MemoryOSError("本机仍有 AI 任务正在结算，请稍后再试")
    return wrapped


class AIGateway:
    """统一管理全部外部 AI 调用、成本预算、结构校验与失败分析队列。"""

    def __init__(
        self,
        db: DatabaseManager,
        registry: ProviderRegistry,
        router: ModelRouter,
        tracker: TokenTracker,
        cost_controller: CostController,
        retry_manager: RetryManager,
        screener: SensitiveContentScreener,
        audit: AuditManager,
        *,
        ai_consent_granted: bool = True,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._registry = registry
        self._router = router
        self._tracker = tracker
        self._cost = cost_controller
        self._retry = retry_manager
        self._screener = screener
        self._audit = audit
        self._ai_consent_granted = ai_consent_granted
        self._logger = logger or logging.getLogger("pmos.ai_gateway")

    @property
    def registry(self) -> ProviderRegistry:
        return self._registry

    @property
    def router(self) -> ModelRouter:
        return self._router

    @property
    def tracker(self) -> TokenTracker:
        return self._tracker

    @property
    def cost_controller(self) -> CostController:
        return self._cost

    def set_ai_consent(self, granted: bool) -> None:
        self._ai_consent_granted = bool(granted)

    def get_usage_summary(self) -> UsageSummary:
        return self._cost.get_usage_summary()

    def has_any_configured_provider(self) -> bool:
        return any(
            self._registry.get(name).is_configured()
            for name in self._registry.list_names()
        )

    def switch_provider_model(self, provider_name: str, model: str, *, actor: str = "system") -> dict[str, Any]:
        """运行期安全切换指定 Provider 的模型，并写入审计日志。"""
        provider = self._registry.get(provider_name)
        previous = provider.default_model()
        provider.set_model(model)
        self._audit.record(
            actor=actor,
            action="ai.provider.switch_model",
            target_type="ai_provider",
            target_id=provider.provider_name,
            details={"previous_model": previous, "new_model": provider.default_model()},
        )
        return {
            "provider": provider.provider_name,
            "previous_model": previous,
            "current_model": provider.default_model(),
            "available_models": provider.available_models(),
        }

    def _record_failed_analysis(
        self,
        *,
        provider: str,
        model: str,
        task_type: str,
        target_ref: str,
        exc: ProviderError,
        retry_count: int,
    ) -> str:
        fid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        def _insert(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO failed_ai_analyses (
                    id, provider, model, task_type, target_ref,
                    error_type, error_message, raw_response_excerpt,
                    retry_count, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', ?, ?)
                """,
                (
                    fid,
                    provider,
                    model,
                    task_type,
                    target_ref,
                    exc.error_code,
                    str(exc)[:1000],
                    exc.raw_excerpt[:500],
                    retry_count,
                    now,
                    now,
                ),
            )

        self._db.write_transaction(_insert)
        self._logger.error(
            "AI 分析失败已进入失败队列",
            extra={
                "failed_id": fid,
                "provider": provider,
                "task_type": task_type,
                "error_code": exc.error_code,
            },
        )
        return fid

    def list_failed_analyses(self, *, limit: int = 100) -> list[FailedAIAnalysis]:
        rows = self._db.query_all(
            "SELECT * FROM failed_ai_analyses ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [
            FailedAIAnalysis(
                id=row["id"],
                provider=row["provider"],
                model=row["model"],
                task_type=row["task_type"],
                target_ref=row["target_ref"],
                error_type=row["error_type"],
                error_message=row["error_message"],
                raw_response_excerpt=row["raw_response_excerpt"],
                retry_count=int(row["retry_count"]),
                status=row["status"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    async def _run_metered(
        self,
        provider,
        task_type,
        content,
        send,
        validate,
        target_ref="",
        context=None,
    ):
        """Reserve and settle each actual attempt, including unusable responses, before retrying."""
        from app.ai_gateway.prompts import PromptManager

        group = str(uuid.uuid4())
        attempts = 0
        embedding = task_type == AITaskType.EMBEDDING
        model_for_est = provider.embedding_model() if embedding else provider.default_model()
        if embedding:
            estimate = estimate_tokens_from_text(content, model=model_for_est)
            output = 0
        else:
            sys_prompt, usr_prompt = PromptManager.build_messages(task_type.value, content, context)
            estimate = estimate_tokens_from_text(sys_prompt + "\n" + usr_prompt, model=model_for_est)
            output = 1024

        async def attempt():
            nonlocal attempts
            if not self._ai_consent_granted:
                raise AIConsentRequiredError("外部 AI 授权已关闭")
            model = provider.embedding_model() if embedding else provider.default_model()
            planned = self._cost.enforce_before_call(
                provider=provider.provider_name,
                model=model,
                estimated_input_tokens=estimate,
                expected_output_tokens=output,
            )
            if not provider.is_configured():
                raise MissingCredentialsError("尚未配置服务凭据", provider=provider.provider_name)
            attempts += 1
            reservation = self._tracker.record_usage(
                provider=provider.provider_name,
                model=model,
                task_type=task_type.value,
                request_group=group,
                attempt_number=attempts,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=planned,
                status="pending",
                billing_state="reserved",
            )
            started = time.monotonic()
            response = usage = None
            error = "interrupted"
            try:
                response = usage = await send()
                parsed = validate(response)
                error = ""
                return response, parsed
            except ProviderError as exc:
                error = exc.error_code
                usage = response or exc.usage
                raise
            finally:
                actual = usage.actual_cost_usd if usage else None
                inp = usage.input_tokens if usage else 0
                out = getattr(usage, "output_tokens", 0)
                known = actual is not None or inp or out or (usage and usage.estimated_cost_usd)
                if known:
                    amount = usage.estimated_cost_usd or estimate_cost_usd(model, inp, out)
                    state = "settled"
                elif error in {
                    "invalid_api_key",
                    "missing_credentials",
                    "rate_limit",
                    "quota_exhausted",
                    "context_length_exceeded",
                }:
                    amount, state = 0.0, "rejected"
                else:
                    # No receipt is not evidence of free processing. Retain a conservative
                    # estimate, explicitly labelled as such, never invent a reported charge.
                    amount, state = planned, "unconfirmed"
                self._tracker.settle_attempt(
                    reservation,
                    status="failed" if error else "success",
                    error_code=error,
                    billing_state=state,
                    model=usage.model if usage else model,
                    input_tokens=inp,
                    output_tokens=out,
                    estimated_cost_usd=amount,
                    actual_cost_usd=actual,
                    latency_ms=(usage.latency_ms if usage else int((time.monotonic() - started) * 1000)),
                )

        try:
            return await self._retry.run(attempt)
        except ProviderError as exc:
            if attempts:
                self._record_failed_analysis(
                    provider=provider.provider_name,
                    model=provider.embedding_model() if embedding else provider.default_model(),
                    task_type=task_type.value,
                    target_ref=target_ref,
                    exc=exc,
                    retry_count=attempts - 1,
                )
            raise

    @_serialize_budget
    async def _invoke_structured(
        self,
        *,
        provider: AIProvider,
        task_type: AITaskType,
        content: str,
        schema_cls: type[TOut],
        context: dict[str, Any] | None = None,
        target_ref: str = "",
    ) -> GatewayResult[TOut]:
        (resp, parsed), retries_used = await self._run_metered(
            provider,
            task_type,
            content,
            lambda: provider.analyze(task_type.value, content, context=context),
            lambda response: ResultValidator.validate(
                response.raw_text,
                schema_cls,
                provider_name=provider.provider_name,
            ),
            target_ref,
            context=context,
        )
        return GatewayResult[TOut](
            data=parsed,
            provider_name=resp.provider_name,
            model=resp.model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            estimated_cost_usd=resp.estimated_cost_usd,
            actual_cost_usd=resp.actual_cost_usd,
            cost_source=resp.cost_source,
            retries_used=retries_used,
            used_fallback=False,
        )

    async def execute_structured_task(
        self,
        *,
        task_type: AITaskType,
        content: str,
        schema_cls: type[TOut],
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[TOut]:
        """执行带安全筛查、授权校验、预算控制与可选授权回退的结构化 AI 任务。"""
        if not self._ai_consent_granted:
            raise AIConsentRequiredError("当前未开启外部 AI 处理授权，请先在配置中显式同意")

        screen = self._screener.screen_text(content)
        if not screen.allow_ai_processing:
            self._audit.record(
                actor="ai_gateway",
                action="security.block_ai_upload",
                target_type="content",
                target_id=target_ref or "inline",
                details={"classification": screen.classification.value, "findings": screen.findings},
            )
            raise MemoryOSError(
                f"安全策略已拦截外部 AI 上传（分类={screen.classification.value}, 原因={screen.findings}）"
            )

        providers = self._router.resolve_providers(task_type.value, preferred_provider=preferred_provider)
        primary = providers[0]
        try:
            return await self._invoke_structured(
                provider=primary,
                task_type=task_type,
                content=content,
                schema_cls=schema_cls,
                context=context,
                target_ref=target_ref,
            )
        except ProviderError as exc:
            # 预算超限与授权错误严禁回退
            if exc.error_code in ("budget_exceeded", "ai_consent_required"):
                raise
            fallback = self._router.resolve_authorized_fallback(
                primary.provider_name,
                allow_fallback=allow_fallback,
                fallback_provider=fallback_provider,
            )
            if fallback is None:
                raise
            self._logger.warning(
                "主 Provider 失败，切换至已授权回退 Provider",
                extra={"primary": primary.provider_name, "fallback": fallback.provider_name},
            )
            fb_res = await self._invoke_structured(
                provider=fallback,
                task_type=task_type,
                content=content,
                schema_cls=schema_cls,
                context=context,
                target_ref=target_ref,
            )
            return fb_res.model_copy(update={"used_fallback": True})

    async def classify_asset(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[AssetClassificationOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.ASSET_CLASSIFICATION,
            content=content,
            schema_cls=AssetClassificationOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def summarize_asset(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[AssetSummaryOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.ASSET_SUMMARIZATION,
            content=content,
            schema_cls=AssetSummaryOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def extract_knowledge(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[KnowledgeExtractionOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.KNOWLEDGE_EXTRACTION,
            content=content,
            schema_cls=KnowledgeExtractionOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def evaluate_reusability(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[ReusabilityEvaluationOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.REUSABILITY_EVALUATION,
            content=content,
            schema_cls=ReusabilityEvaluationOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def extract_wiki_knowledge(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[WikiKnowledgeExtractionOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.WIKI_EXTRACT,
            content=content,
            schema_cls=WikiKnowledgeExtractionOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def identify_relations(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[RelationIdentificationOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.RELATION_IDENTIFY,
            content=content,
            schema_cls=RelationIdentificationOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def detect_conflicts(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[ConflictDetectionOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.CONFLICT_DETECT,
            content=content,
            schema_cls=ConflictDetectionOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def extract_memories(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[MemoryExtractionOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.MEMORY_EXTRACT,
            content=content,
            schema_cls=MemoryExtractionOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    async def generate_review(
        self,
        content: str,
        *,
        context: dict[str, Any] | None = None,
        preferred_provider: str | None = None,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
        target_ref: str = "",
    ) -> GatewayResult[PeriodicReviewOutput]:
        return await self.execute_structured_task(
            task_type=AITaskType.PERIODIC_REVIEW,
            content=content,
            schema_cls=PeriodicReviewOutput,
            context=context,
            preferred_provider=preferred_provider,
            allow_fallback=allow_fallback,
            fallback_provider=fallback_provider,
            target_ref=target_ref,
        )

    @_serialize_budget
    async def generate_embeddings(
        self,
        content: str,
        *,
        preferred_provider: str = "openai",
    ) -> EmbeddingResponse:
        if not self._ai_consent_granted:
            raise AIConsentRequiredError("当前未开启外部 AI 处理授权")
        screen = self._screener.screen_text(content)
        if not screen.allow_ai_processing:
            raise MemoryOSError(f"敏感内容禁止发送至外部 Embedding API: {screen.findings}")

        provider = self._registry.get(preferred_provider)
        (result, _), _retries = await self._run_metered(
            provider,
            AITaskType.EMBEDDING,
            content,
            lambda: provider.generate_embeddings(content),
            lambda _response: None,
        )
        return result
