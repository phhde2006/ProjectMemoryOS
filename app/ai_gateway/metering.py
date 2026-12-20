"""Read provider metering independently of content/schema validation."""

from __future__ import annotations

import math
from contextlib import contextmanager

from app.ai_gateway.base import InvalidResponseError, ProviderError, ProviderResponse
from app.ai_gateway.cost_control import estimate_cost_usd


def _number(value, *, tokens=False):
    try:
        v = float(value)
        if not math.isfinite(v) or v < 0 or (tokens and v > 10**12):
            return None
        return int(v) if tokens else v
    except (ValueError, TypeError, OverflowError):
        return None


def _usage(data, provider, model, latency_ms, embedding):
    raw = data.get("usage") or data.get("usageMetadata")
    raw = raw if isinstance(raw, dict) else {}

    def count(*keys):
        return next((v for k in keys if (v := _number(raw.get(k), tokens=True)) is not None), 0)

    inp = count("prompt_tokens", "promptTokenCount", "input_tokens")
    out = count("completion_tokens", "candidatesTokenCount", "output_tokens")
    total = count("total_tokens", "totalTokenCount")
    if embedding:
        inp, out = inp or total, 0
    elif total > inp + out:
        if inp:
            out = total - inp
        else:
            inp = total - out
    actual = _number(raw.get("cost_usd"))
    billed_model = str(data.get("model") or model)
    return ProviderResponse(
        provider_name=provider,
        model=billed_model,
        raw_text="",
        latency_ms=latency_ms,
        input_tokens=inp,
        output_tokens=out,
        total_tokens=inp + out,
        estimated_cost_usd=estimate_cost_usd(model, inp, out),
        actual_cost_usd=actual,
        cost_source="actual" if actual is not None else "estimated",
    )


@contextmanager
def metered_response(adapter, response, model: str, latency_ms: int, *, embedding=False):
    try:
        data = response.json()
    except (ValueError, UnicodeError):
        data = None
    data = data if isinstance(data, dict) else {}
    usage = _usage(data, adapter.provider_name, model, latency_ms, embedding)
    try:
        if response.status_code >= 400:
            adapter._map_http_error(response)
        yield data, usage
    except ProviderError as exc:
        exc.usage = usage
        raise
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, OverflowError) as exc:
        failure = InvalidResponseError("模型返回的数据结构不完整", provider=adapter.provider_name)
        failure.usage = usage
        raise failure from exc
