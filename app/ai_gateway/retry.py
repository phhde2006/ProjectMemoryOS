"""有界指数退避重试管理器（Retry Manager）。

仅对可恢复瞬时故障（限流、超时、服务中断、无效响应）执行有界重试；
对凭据缺失、密钥非法、预算超限、额度耗尽、上下文超长立即终止，避免浪费请求。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from app.ai_gateway.base import ProviderError

T = TypeVar("T")


class RetryManager:
    """异步指数退避重试调度器。"""

    def __init__(
        self,
        *,
        max_attempts: int = 3,
        base_delay_seconds: float = 0.2,
        max_delay_seconds: float = 4.0,
        logger: logging.Logger | None = None,
    ) -> None:
        self._max_attempts = max(1, max_attempts)
        self._base_delay = max(0.0, base_delay_seconds)
        self._max_delay = max(self._base_delay, max_delay_seconds)
        self._logger = logger or logging.getLogger("pmos.ai_retry")

    async def run(self, operation: Callable[[], Awaitable[T]]) -> tuple[T, int]:
        """执行异步调用，返回 (result, retries_used)。"""
        last_exc: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                result = await operation()
                return result, attempt - 1
            except ProviderError as exc:
                last_exc = exc
                if not exc.retryable or attempt >= self._max_attempts:
                    raise
                delay = min(self._max_delay, self._base_delay * (2 ** (attempt - 1)))
                self._logger.warning(
                    "AI Provider 瞬时异常，准备指数退避重试",
                    extra={
                        "provider": exc.provider,
                        "error_code": exc.error_code,
                        "attempt": attempt,
                        "max_attempts": self._max_attempts,
                        "delay_seconds": delay,
                    },
                )
                if delay > 0:
                    await asyncio.sleep(delay)
        assert last_exc is not None
        raise last_exc
