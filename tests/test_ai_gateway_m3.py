"""Milestone 3 统一 AI 网关、DPAPI 凭据隔离、预算上限、结构校验与故障恢复测试。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.ai_gateway.base import (
    BudgetExceededError,
    InvalidAPIKeyError,
    InvalidResponseError,
    MissingCredentialsError,
)
from app.ai_gateway.gemini_provider import GeminiProvider
from app.ai_gateway.openai_provider import OpenAIProvider
from app.ai_gateway.retry import RetryManager
from app.core.container import MemoryOSRuntime
from app.core.exceptions import MemoryOSError, ValidationError
from app.core.models import AssetType
from app.security.credentials import CredentialManager


def test_dpapi_credential_vault_encrypts_and_masks_secret(tmp_path: Path) -> None:
    vault_file = tmp_path / "vault" / "credentials.dpapi.json"
    cm = CredentialManager(vault_path=vault_file, env={}, allow_env_fallback=True)
    secret = "sk-test-" "dpapi-roundtrip-9876543210"

    assert cm.has_credential("openai") is False
    cm.set_credential("openai", secret)

    # 磁盘文件必须是 DPAPI 密文，绝不可出现明文密钥
    raw_disk = vault_file.read_text(encoding="utf-8")
    assert secret not in raw_disk
    assert cm.get_credential("openai") == secret

    status = cm.get_status("openai")
    assert status["configured"] is True
    assert status["source"] == "dpapi_vault"
    assert status["masked_preview"] == "sk-***3210"
    assert secret not in status["masked_preview"]

    assert cm.delete_credential("openai") is True
    assert cm.has_credential("openai") is False


def test_missing_credentials_do_not_crash_app_and_raise_clean_error(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    # 使用无凭据隔离 CredentialManager 替换测试
    empty_cm = CredentialManager(vault_path=tmp_path / "empty_vault.json", env={}, allow_env_fallback=False)
    runtime.ai_registry.register(OpenAIProvider(empty_cm))
    runtime.ai_registry.register(GeminiProvider(empty_cm))

    # 非 AI 功能完全正常
    proj = runtime.projects.create_project(name="OfflineWorks")
    assert runtime.projects.get_project(proj.id) is not None

    # 调用 AI 时优雅报错，不崩溃
    with pytest.raises(MissingCredentialsError):
        asyncio.run(runtime.ai_gateway.classify_asset("def hello(): return 1"))


def test_openai_and_gemini_providers_independent_mocked_and_tracked(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    cm = CredentialManager(
        vault_path=tmp_path / "mock_vault.json",
        env={
            "PMOS_OPENAI_API_KEY": "sk-mock-" "openai-1234567890",
            "PMOS_GEMINI_API_KEY": "AIzaMock" "GeminiKeyValue1234567890",
        },
    )

    def _openai_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/chat/completions"):
            body = {
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "schema_version": "1.0",
                                    "asset_type": "reusable_component",
                                    "summary": "Reusable Python retry decorator",
                                    "tags": ["python", "retry"],
                                    "confidence": 0.91,
                                    "security_flags": [],
                                }
                            )
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 220,
                    "completion_tokens": 80,
                    "total_tokens": 300,
                    "cost_usd": 0.00025,
                },
            }
            return httpx.Response(200, json=body)
        if req.url.path.endswith("/embeddings"):
            return httpx.Response(
                200,
                json={
                    "model": "text-embedding-3-small",
                    "data": [{"embedding": [0.1, 0.2, 0.3]}],
                    "usage": {"prompt_tokens": 25},
                },
            )
        return httpx.Response(404)

    def _gemini_handler(req: httpx.Request) -> httpx.Response:
        if ":generateContent" in req.url.path:
            # 校验 API Key 仅通过请求头传递，不暴露在 URL 参数中
            assert "key=" not in str(req.url)
            assert req.headers.get("x-goog-api-key") == "AIzaMock" "GeminiKeyValue1234567890"
            body = {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "schema_version": "1.0",
                                            "title": "3D Render Guide",
                                            "summary": "Cycles render settings for anime figurines",
                                            "key_points": ["128 samples", "denoising enabled"],
                                            "usage_instructions": "Open in Blender 4.x",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 400,
                    "candidatesTokenCount": 120,
                    "totalTokenCount": 520,
                },
            }
            return httpx.Response(200, json=body)
        if ":embedContent" in req.url.path:
            return httpx.Response(200, json={"embedding": {"values": [0.4, 0.5, 0.6]}})
        return httpx.Response(404)

    runtime.ai_registry.register(
        OpenAIProvider(cm, transport=httpx.MockTransport(_openai_handler))
    )
    runtime.ai_registry.register(
        GeminiProvider(cm, transport=httpx.MockTransport(_gemini_handler))
    )

    # 独立测试 OpenAI 分类与实际计费标记
    oai_res = asyncio.run(
        runtime.ai_gateway.classify_asset("def retry_fn(): pass", preferred_provider="openai")
    )
    assert oai_res.provider_name == "openai"
    assert oai_res.data.asset_type == AssetType.REUSABLE_COMPONENT
    assert oai_res.cost_source == "actual"
    assert oai_res.actual_cost_usd == pytest.approx(0.00025)

    # 独立测试 Gemini 摘要与估算计费标记
    gem_res = asyncio.run(
        runtime.ai_gateway.summarize_asset("Long Blender render documentation...", preferred_provider="gemini")
    )
    assert gem_res.provider_name == "gemini"
    assert gem_res.data.title == "3D Render Guide"
    assert gem_res.cost_source == "estimated"
    assert gem_res.actual_cost_usd is None

    # 独立测试两家 Embedding 向量生成
    emb_oai = asyncio.run(runtime.ai_gateway.generate_embeddings("hello", preferred_provider="openai"))
    emb_gem = asyncio.run(runtime.ai_gateway.generate_embeddings("hello", preferred_provider="gemini"))
    assert emb_oai.vector == [0.1, 0.2, 0.3]
    assert emb_gem.vector == [0.4, 0.5, 0.6]

    # 验证费用汇总严格区分 actual 与 estimated，并按 provider 分项统计
    summary = runtime.ai_gateway.get_usage_summary()
    assert summary.total_calls == 4
    assert "openai" in summary.by_provider and "gemini" in summary.by_provider
    assert summary.monthly_actual_usd > 0
    assert summary.monthly_estimated_usd > 0


def test_budget_limits_enforced_and_auto_increase_blocked(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    # 禁止系统自动提高预算
    with pytest.raises(ValidationError):
        runtime.cost_controller.update_limits(monthly_limit_usd=999.0, explicit_user_change=False)

    # 显式设低日预算为 $0.001 并写入已用费用
    runtime.cost_controller.update_limits(daily_limit_usd=0.001, explicit_user_change=True)
    runtime.token_tracker.record_usage(
        provider="openai",
        model="gpt-4.1-mini",
        task_type="asset_classification",
        input_tokens=1000,
        output_tokens=500,
        estimated_cost_usd=0.0015,
        status="success",
    )

    cm = CredentialManager(vault_path=tmp_path / "b.json", env={"PMOS_OPENAI_API_KEY": "sk-mock-" "123456789012"})
    runtime.ai_registry.register(OpenAIProvider(cm))

    with pytest.raises(BudgetExceededError):
        asyncio.run(runtime.ai_gateway.classify_asset("def compute(): pass"))


def test_retry_recovery_invalid_schema_queue_and_no_silent_fallback(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    cm = CredentialManager(
        vault_path=tmp_path / "r.json",
        env={
            "PMOS_OPENAI_API_KEY": "sk-mock-" "openai-1234567890",
            "PMOS_GEMINI_API_KEY": "AIzaMock" "GeminiKeyValue1234567890",
        },
    )
    runtime.ai_gateway._retry = RetryManager(max_attempts=3, base_delay_seconds=0.0)

    # 1. 瞬时 429 限流 -> 自动重试恢复成功
    attempts = {"count": 0}

    def _flaky_openai(req: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] < 2:
            return httpx.Response(429, text="rate limit reached")
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "schema_version": "1.0",
                                    "asset_type": "script",
                                    "summary": "Recovered after rate limit",
                                    "tags": ["script"],
                                    "confidence": 0.85,
                                    "security_flags": [],
                                }
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 30},
            },
        )

    runtime.ai_registry.register(OpenAIProvider(cm, transport=httpx.MockTransport(_flaky_openai)))
    recovered = asyncio.run(runtime.ai_gateway.classify_asset("print('ok')", preferred_provider="openai"))
    assert recovered.retries_used == 1
    assert recovered.data.asset_type == AssetType.SCRIPT

    # 2. 非法 JSON 响应 -> 重试耗尽后写入 failed_ai_analyses 队列
    def _bad_json_openai(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": "gpt-4.1-mini", "choices": [{"message": {"content": "NOT VALID JSON"}}]},
        )

    runtime.ai_registry.register(OpenAIProvider(cm, transport=httpx.MockTransport(_bad_json_openai)))
    with pytest.raises(InvalidResponseError):
        asyncio.run(runtime.ai_gateway.classify_asset("print('bad')", preferred_provider="openai", target_ref="asset-x"))

    failed = runtime.ai_gateway.list_failed_analyses()
    assert len(failed) >= 1
    assert failed[0].error_type == "invalid_response"
    assert failed[0].target_ref == "asset-x"

    # 3. 401 无效密钥 -> 立即失败且默认绝不静默切换至 Gemini；显式授权回退才可切换
    auth_calls = {"count": 0}

    def _unauth_openai(req: httpx.Request) -> httpx.Response:
        auth_calls["count"] += 1
        return httpx.Response(401, text="invalid api key")

    def _ok_gemini(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "schema_version": "1.0",
                                            "asset_type": "script",
                                            "summary": "Authorized fallback worked",
                                            "tags": ["fallback"],
                                            "confidence": 0.8,
                                            "security_flags": [],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 20},
            },
        )

    runtime.ai_registry.register(OpenAIProvider(cm, transport=httpx.MockTransport(_unauth_openai)))
    runtime.ai_registry.register(GeminiProvider(cm, transport=httpx.MockTransport(_ok_gemini)))

    with pytest.raises(InvalidAPIKeyError):
        asyncio.run(runtime.ai_gateway.classify_asset("print('auth')", preferred_provider="openai"))
    assert auth_calls["count"] == 1  # 401 不浪费重试，也不静默切到 Gemini

    # 显式授权回退到 Gemini -> 成功并标记 used_fallback=True
    fb_res = asyncio.run(
        runtime.ai_gateway.classify_asset(
            "print('auth')",
            preferred_provider="openai",
            allow_fallback=True,
            fallback_provider="gemini",
        )
    )
    assert fb_res.used_fallback is True
    assert fb_res.provider_name == "gemini"


def test_sensitive_content_blocked_from_ai_upload(runtime: MemoryOSRuntime) -> None:
    secret_code = "OPENAI_API_KEY=sk-proj-" "supersecretkey1234567890abcdef"
    with pytest.raises(MemoryOSError, match="安全策略已拦截"):
        asyncio.run(runtime.ai_gateway.classify_asset(secret_code))

    logs = runtime.audit.list_logs(action="security.block_ai_upload")
    assert len(logs) >= 1
