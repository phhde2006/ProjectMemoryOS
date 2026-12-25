"""Token 追踪与 API 成本预算控制器（TokenTracker + CostController）。

遵循规范第 4.2 节全部要求：
- 单任务 Token 上限（per_task_max_tokens）
- 日支出上限（daily_spending_limit_usd）与月支出上限（默认保守 USD 10.0）
- 按 Provider 分项追踪与完整历史记录
- 清晰区分 Provider 返回的实际费用（actual_cost_usd）与本地估算费用（estimated_cost_usd）
- 达到预算自动暂停任务（BudgetExceededError），严禁自动提高预算上限
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai_gateway.base import BudgetExceededError
from app.core.config import BudgetConfig
from app.core.exceptions import ValidationError
from app.storage.database import DatabaseManager

# 保守估算参考单价（美元 / 百万 Token）：(input_per_1m, output_per_1m)
_MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "text-embedding-3-small": (0.02, 0.0),
    "text-embedding-3-large": (0.13, 0.0),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "text-embedding-004": (0.02, 0.0),
}
_DEFAULT_PRICING_USD_PER_1M = (5.00, 15.00)
_BUDGET_SAFETY_MULTIPLIER = 1.35


def is_known_model_pricing(model: str) -> bool:
    return model.strip().lower() in _MODEL_PRICING_USD_PER_1M


def estimate_tokens_from_text(text: str, model: str = "") -> int:
    """精确或保守上界 Token 估算（优先使用 tiktoken，不可用时按 CJK 1.5x 保守上界，绝不低估中文长文本）。"""
    if not text:
        return 0
    try:
        import tiktoken  # type: ignore[import-untyped]

        enc = None
        if model:
            try:
                enc = tiktoken.encoding_for_model(model.strip())
            except Exception:
                enc = None
        if enc is None:
            enc = tiktoken.get_encoding("o200k_base")
        return len(enc.encode(text, disallowed_special=())) + 128
    except Exception:
        # 离线/无 tiktoken 回退：中文/全角等非 ASCII 字符在常见 BPE 中常为 1~1.5+ Token，取 1.5 保守上界
        non_ascii = sum(1 for ch in text if ord(ch) > 127)
        ascii_cnt = len(text) - non_ascii
        import math

        return max(1, math.ceil(non_ascii * 1.5 + ascii_cnt * 0.35) + 128)


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    in_price, out_price = _MODEL_PRICING_USD_PER_1M.get(
        model.strip().lower(), _DEFAULT_PRICING_USD_PER_1M
    )
    cost = (input_tokens / 1_000_000.0) * in_price + (output_tokens / 1_000_000.0) * out_price
    return round(max(0.0, cost), 8)


class AIUsageRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    provider: str
    model: str
    task_type: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    actual_cost_usd: float | None = None
    cost_source: Literal["actual", "estimated"]
    request_group: str = ""
    attempt_number: int = 1
    billing_state: str = "legacy"
    status: str
    error_code: str = ""
    latency_ms: int = 0
    created_at: str

    @property
    def effective_cost_usd(self) -> float:
        return self.actual_cost_usd if self.actual_cost_usd is not None else self.estimated_cost_usd


class UsageSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    daily_spend_usd: float
    monthly_spend_usd: float
    daily_limit_usd: float
    monthly_limit_usd: float
    daily_actual_usd: float
    daily_estimated_usd: float
    monthly_actual_usd: float
    monthly_estimated_usd: float
    total_calls: int
    retry_calls: int = 0
    failed_calls: int = 0
    unconfirmed_calls: int = 0
    total_tokens: int
    by_provider: dict[str, dict[str, Any]] = Field(default_factory=dict)
    budget_paused: bool = False


class TokenTracker:
    """持久化记录与查询 AI Token 消耗与实际/估算费用。"""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def record_usage(
        self,
        *,
        provider: str,
        model: str,
        task_type: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: float,
        actual_cost_usd: float | None = None,
        status: str = "success",
        error_code: str = "",
        latency_ms: int = 0,
        request_group: str = "",
        attempt_number: int = 1,
        billing_state: str = "settled",
    ) -> AIUsageRecord:
        record_id = str(uuid.uuid4())
        total_tokens = max(0, int(input_tokens)) + max(0, int(output_tokens))
        cost_source: Literal["actual", "estimated"] = (
            "actual" if actual_cost_usd is not None else "estimated"
        )
        created_at = datetime.now(timezone.utc).isoformat()

        def _insert(conn: sqlite3.Connection) -> AIUsageRecord:
            conn.execute(
                """
                INSERT INTO ai_usage_records (
                    id, provider, model, task_type, input_tokens, output_tokens,
                    total_tokens, estimated_cost_usd, actual_cost_usd, cost_source,
                    status, error_code, latency_ms, created_at, request_group, attempt_number, billing_state
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    provider,
                    model,
                    task_type,
                    int(input_tokens),
                    int(output_tokens),
                    total_tokens,
                    float(estimated_cost_usd),
                    None if actual_cost_usd is None else float(actual_cost_usd),
                    cost_source,
                    status,
                    error_code,
                    int(latency_ms),
                    created_at,
                    request_group,
                    attempt_number,
                    billing_state,
                ),
            )
            return AIUsageRecord(
                id=record_id,
                provider=provider,
                model=model,
                task_type=task_type,
                input_tokens=int(input_tokens),
                output_tokens=int(output_tokens),
                total_tokens=total_tokens,
                estimated_cost_usd=float(estimated_cost_usd),
                actual_cost_usd=None if actual_cost_usd is None else float(actual_cost_usd),
                cost_source=cost_source,
                status=status,
                error_code=error_code,
                latency_ms=int(latency_ms),
                request_group=request_group,
                attempt_number=attempt_number,
                billing_state=billing_state,
                created_at=created_at,
            )

        return self._db.write_transaction(_insert)

    def settle_attempt(
        self,
        reservation: AIUsageRecord,
        *,
        status: str,
        error_code: str,
        billing_state: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: float,
        actual_cost_usd: float | None,
        latency_ms: int,
    ) -> None:
        """Replace a reservation exactly once. An interrupted call stays visible in the budget."""

        def settle(conn):
            applied = conn.execute(
                """UPDATE ai_usage_records SET model=?,input_tokens=?,output_tokens=?,total_tokens=?,
                estimated_cost_usd=?,actual_cost_usd=?,cost_source=?,status=?,error_code=?,latency_ms=?,
                billing_state=? WHERE id=? AND billing_state='reserved'""",
                (
                    model,
                    input_tokens,
                    output_tokens,
                    input_tokens + output_tokens,
                    estimated_cost_usd,
                    actual_cost_usd,
                    "actual" if actual_cost_usd is not None else "estimated",
                    status,
                    error_code,
                    latency_ms,
                    billing_state,
                    reservation.id,
                ),
            )
            if applied.rowcount != 1:
                raise ValidationError("请求已结算或没有匹配的预算记录")

        self._db.write_transaction(settle)

    def list_history(
        self,
        *,
        provider: str | None = None,
        limit: int = 100,
    ) -> list[AIUsageRecord]:
        if provider is not None:
            rows = self._db.query_all(
                """
                SELECT * FROM ai_usage_records
                WHERE provider = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (provider, limit),
            )
        else:
            rows = self._db.query_all(
                "SELECT * FROM ai_usage_records ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [
            AIUsageRecord(
                id=row["id"],
                provider=row["provider"],
                model=row["model"],
                task_type=row["task_type"],
                input_tokens=int(row["input_tokens"]),
                output_tokens=int(row["output_tokens"]),
                total_tokens=int(row["total_tokens"]),
                estimated_cost_usd=float(row["estimated_cost_usd"]),
                actual_cost_usd=(None if row["actual_cost_usd"] is None else float(row["actual_cost_usd"])),
                cost_source=row["cost_source"],
                status=row["status"],
                error_code=row["error_code"],
                latency_ms=int(row["latency_ms"]),
                request_group=row["request_group"],
                attempt_number=row["attempt_number"],
                billing_state=row["billing_state"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def aggregate_spend(self, prefix_iso: str) -> tuple[float, float, float]:
        """按日期前缀（如 YYYY-MM-DD 或 YYYY-MM）汇总 (总有效费用, 实际计费部分, 估算部分)。"""
        row = self._db.query_one(
            """
            SELECT
                COALESCE(SUM(COALESCE(actual_cost_usd, estimated_cost_usd)), 0.0) AS effective_total,
                COALESCE(SUM(CASE WHEN actual_cost_usd IS NOT NULL THEN actual_cost_usd ELSE 0.0 END), 0.0) AS actual_total,
                COALESCE(SUM(CASE WHEN actual_cost_usd IS NULL THEN estimated_cost_usd ELSE 0.0 END), 0.0) AS estimated_total
            FROM ai_usage_records
            WHERE created_at LIKE ?
            """,
            (f"{prefix_iso}%",),
        )
        assert row is not None
        return (
            round(float(row["effective_total"]), 8),
            round(float(row["actual_total"]), 8),
            round(float(row["estimated_total"]), 8),
        )


class CostController:
    """预算守卫：在每次外部 AI 调用前校验 Token 上限与日/月消费上限。"""

    def __init__(
        self,
        budget: BudgetConfig,
        tracker: TokenTracker,
        logger: logging.Logger | None = None,
    ) -> None:
        self._budget = budget
        self._tracker = tracker
        self._logger = logger or logging.getLogger("pmos.cost")

    @property
    def budget(self) -> BudgetConfig:
        return self._budget

    def update_limits(
        self,
        *,
        daily_limit_usd: float | None = None,
        monthly_limit_usd: float | None = None,
        per_task_max_tokens: int | None = None,
        explicit_user_change: bool = False,
    ) -> BudgetConfig:
        """仅允许用户显式调整预算上限，绝不允许系统自动调高。"""
        if not explicit_user_change and not self._budget.allow_automatic_budget_increase:
            raise ValidationError("安全策略禁止自动提高 AI 预算上限，必须由用户显式修改")
        if daily_limit_usd is not None:
            if daily_limit_usd < 0:
                raise ValidationError("日预算上限不能为负数")
            self._budget.daily_spending_limit_usd = float(daily_limit_usd)
        if monthly_limit_usd is not None:
            if monthly_limit_usd < 0:
                raise ValidationError("月预算上限不能为负数")
            self._budget.monthly_spending_limit_usd = float(monthly_limit_usd)
        if per_task_max_tokens is not None:
            if per_task_max_tokens < 256:
                raise ValidationError("单任务 Token 上限不能小于 256")
            self._budget.per_task_max_tokens = int(per_task_max_tokens)
        return self._budget

    def enforce_before_call(
        self,
        *,
        provider: str,
        model: str,
        estimated_input_tokens: int,
        expected_output_tokens: int = 1024,
    ) -> float:
        """执行调用前预算与 Token 强校验，返回本次预估费用（USD）。"""
        planned_tokens = estimated_input_tokens + expected_output_tokens
        if planned_tokens > self._budget.per_task_max_tokens:
            raise BudgetExceededError(
                f"单任务预估 Token ({planned_tokens}) 超过上限 ({self._budget.per_task_max_tokens})，任务已暂停",
                provider=provider,
            )

        planned_cost = round(
            estimate_cost_usd(model, estimated_input_tokens, expected_output_tokens)
            * _BUDGET_SAFETY_MULTIPLIER,
            8,
        )
        # 余额不足保守最小预留底线（含已知/未知价格保护）时直接提前拦截，防止单次超出日/月硬上限
        if not is_known_model_pricing(model):
            planned_cost = max(planned_cost, 0.05)
        now = datetime.now(timezone.utc)
        day_prefix = now.strftime("%Y-%m-%d")
        month_prefix = now.strftime("%Y-%m")

        daily_spend, _, _ = self._tracker.aggregate_spend(day_prefix)
        monthly_spend, _, _ = self._tracker.aggregate_spend(month_prefix)

        if self._budget.auto_pause_on_budget_reached:
            if daily_spend + planned_cost > self._budget.daily_spending_limit_usd:
                self._logger.warning(
                    "已触及 AI 日消费预算上限，自动暂停任务",
                    extra={
                        "provider": provider,
                        "daily_spend_usd": daily_spend,
                        "daily_limit_usd": self._budget.daily_spending_limit_usd,
                    },
                )
                raise BudgetExceededError(
                    f"AI 日支出 (${daily_spend:.4f} + 预估 ${planned_cost:.4f}) "
                    f"超过日上限 (${self._budget.daily_spending_limit_usd:.2f})，任务已自动暂停",
                    provider=provider,
                )
            if monthly_spend + planned_cost > self._budget.monthly_spending_limit_usd:
                self._logger.warning(
                    "已触及 AI 月消费预算上限，自动暂停任务",
                    extra={
                        "provider": provider,
                        "monthly_spend_usd": monthly_spend,
                        "monthly_limit_usd": self._budget.monthly_spending_limit_usd,
                    },
                )
                raise BudgetExceededError(
                    f"AI 月支出 (${monthly_spend:.4f} + 预估 ${planned_cost:.4f}) "
                    f"超过月上限 (${self._budget.monthly_spending_limit_usd:.2f})，任务已自动暂停",
                    provider=provider,
                )

        return planned_cost

    def get_usage_summary(self) -> UsageSummary:
        now = datetime.now(timezone.utc)
        day_prefix = now.strftime("%Y-%m-%d")
        month_prefix = now.strftime("%Y-%m")

        daily_eff, daily_act, daily_est = self._tracker.aggregate_spend(day_prefix)
        monthly_eff, monthly_act, monthly_est = self._tracker.aggregate_spend(month_prefix)

        rows = self._tracker._db.query_all(
            """
            SELECT
                provider,
                COUNT(*) AS calls,
                SUM(attempt_number > 1) AS retries,
                SUM(status='failed') AS failures,
                SUM(billing_state IN ('reserved','unconfirmed')) AS unconfirmed,
                COALESCE(SUM(total_tokens), 0) AS tokens,
                COALESCE(SUM(COALESCE(actual_cost_usd, estimated_cost_usd)), 0.0) AS spend_usd,
                COALESCE(SUM(CASE WHEN actual_cost_usd IS NOT NULL THEN actual_cost_usd ELSE 0.0 END), 0.0) AS actual_usd,
                COALESCE(SUM(CASE WHEN actual_cost_usd IS NULL THEN estimated_cost_usd ELSE 0.0 END), 0.0) AS estimated_usd
            FROM ai_usage_records
            WHERE created_at LIKE ?
            GROUP BY provider
            """,
            (f"{month_prefix}%",),
        )
        by_provider: dict[str, dict[str, Any]] = {}
        total_calls = 0
        total_tokens = 0
        for row in rows:
            calls = int(row["calls"])
            tokens = int(row["tokens"])
            total_calls += calls
            total_tokens += tokens
            by_provider[row["provider"]] = {
                "calls": calls,
                "retries": int(row["retries"]),
                "failures": int(row["failures"]),
                "unconfirmed": int(row["unconfirmed"]),
                "total_tokens": tokens,
                "spend_usd": round(float(row["spend_usd"]), 8),
                "actual_usd": round(float(row["actual_usd"]), 8),
                "estimated_usd": round(float(row["estimated_usd"]), 8),
            }

        paused = (
            daily_eff >= self._budget.daily_spending_limit_usd
            or monthly_eff >= self._budget.monthly_spending_limit_usd
        )
        return UsageSummary(
            daily_spend_usd=daily_eff,
            monthly_spend_usd=monthly_eff,
            daily_limit_usd=self._budget.daily_spending_limit_usd,
            monthly_limit_usd=self._budget.monthly_spending_limit_usd,
            daily_actual_usd=daily_act,
            daily_estimated_usd=daily_est,
            monthly_actual_usd=monthly_act,
            monthly_estimated_usd=monthly_est,
            total_calls=total_calls,
            retry_calls=sum(p["retries"] for p in by_provider.values()),
            failed_calls=sum(p["failures"] for p in by_provider.values()),
            unconfirmed_calls=sum(p["unconfirmed"] for p in by_provider.values()),
            total_tokens=total_tokens,
            by_provider=by_provider,
            budget_paused=paused,
        )
