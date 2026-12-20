"""All transports are local mocks. A schema rejection can still be billable."""

import asyncio
import json

import httpx
import pytest

from app.ai_gateway.base import BudgetExceededError, InvalidResponseError
from app.ai_gateway.gemini_provider import GeminiProvider
from app.ai_gateway.openai_provider import OpenAIProvider
from app.ai_gateway.retry import RetryManager
from app.security.credentials import CredentialManager


def register(rt, tmp_path, handler, kind=OpenAIProvider):
    cm = CredentialManager(
        vault_path=tmp_path / "ephemeral.json",
        env={"PMOS_OPENAI_API_KEY": "test-only", "PMOS_GEMINI_API_KEY": "test-only"},
    )
    rt.ai_registry.register(kind(cm, transport=httpx.MockTransport(handler)))
    rt.ai_gateway._retry = RetryManager(max_attempts=3, base_delay_seconds=0)


def answer(content, price):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 23, "completion_tokens": 9, "cost_usd": price},
        },
    )


def classify(rt):
    return asyncio.run(rt.ai_gateway.classify_asset("一段说明", preferred_provider="openai"))


def test_retries_charge_each_response_before_next_call(runtime, tmp_path):
    sent = []

    def handler(_):
        sent.append(1)
        if len(sent) == 1:
            return answer("格式不对", 0.013)
        if len(sent) == 2:
            # Missing choices must not hide a usable provider receipt.
            return httpx.Response(200, json={"usage": {"cost_usd": 0.014, "total_tokens": 17}})
        return answer(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "asset_type": "script",
                    "summary": "第三次读入",
                    "tags": [],
                    "confidence": 0.8,
                    "security_flags": [],
                }
            ),
            0.015,
        )

    register(runtime, tmp_path, handler)
    assert classify(runtime).retries_used == 2
    history = sorted(runtime.token_tracker.list_history(), key=lambda x: x.attempt_number)
    assert len(history) == 3 and len({r.request_group for r in history}) == 1
    assert [r.attempt_number for r in history] == [1, 2, 3]
    assert [r.status for r in history] == ["failed", "failed", "success"]
    assert [r.total_tokens for r in history] == [32, 17, 32]
    summary = runtime.ai_gateway.get_usage_summary()
    assert summary.daily_actual_usd == pytest.approx(0.042)
    assert (summary.total_calls, summary.retry_calls, summary.failed_calls) == (3, 2, 2)


def test_retry_budget_gate_and_terminal_failure_count(runtime, tmp_path):
    seen = []

    def handler(_):
        seen.append(1)
        return answer("不是合法数据", 0.025)

    register(runtime, tmp_path, handler)
    runtime.cost_controller.update_limits(daily_limit_usd=0.025, explicit_user_change=True)
    with pytest.raises(BudgetExceededError):
        classify(runtime)
    assert len(seen) == 1
    assert len(runtime.token_tracker.list_history()) == 1
    assert runtime.ai_gateway.get_usage_summary().daily_spend_usd == 0.025
    runtime.cost_controller.update_limits(daily_limit_usd=2, explicit_user_change=True)
    with pytest.raises(InvalidResponseError):
        classify(runtime)
    assert len(seen) == 4
    assert runtime.ai_gateway.get_usage_summary().daily_spend_usd == 0.1
    assert runtime.ai_gateway.list_failed_analyses()[0].retry_count == 2


def test_embedding_receipts_and_unknown_timeout(runtime, tmp_path):
    seq = iter([1, 2, 3])

    def handler(req):
        n = next(seq)
        if n == 1:
            raise httpx.ReadTimeout("interrupted", request=req)
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 13, "cost_usd": 0.002},
                "data": [] if n == 2 else [{"embedding": [0.25]}],
            },
        )

    register(runtime, tmp_path, handler)
    result = asyncio.run(runtime.ai_gateway.generate_embeddings("一次向量请求"))
    rows = sorted(runtime.token_tracker.list_history(), key=lambda t: t.attempt_number)
    assert result.vector == [0.25]
    assert [r.actual_cost_usd for r in rows] == [None, 0.002, 0.002]
    assert rows[0].billing_state == "unconfirmed" and rows[0].estimated_cost_usd > 0
    assert all(r.model == "text-embedding-3-small" for r in rows)
    assert runtime.ai_gateway.get_usage_summary().unconfirmed_calls == 1


def test_gemini_malformed_response_and_rate_limit(runtime, tmp_path):
    seq = iter([1, 2, 3])

    def handler(_):
        n = next(seq)
        if n == 1:
            return httpx.Response(429, text="rate limit")
        return httpx.Response(
            200,
            json={
                "usageMetadata": {"promptTokenCount": 8, "totalTokenCount": 8},
                "embedding": {"values": [] if n == 2 else [0.5]},
            },
        )

    register(runtime, tmp_path, handler, GeminiProvider)
    asyncio.run(runtime.ai_gateway.generate_embeddings("文稿", preferred_provider="gemini"))
    records = sorted(runtime.token_tracker.list_history(), key=lambda r: r.attempt_number)
    assert records[0].billing_state == "rejected" and records[0].effective_cost_usd == 0
    assert sum(x.input_tokens for x in records) == 16
    assert len(records) == 3 and records[1].estimated_cost_usd > 0
