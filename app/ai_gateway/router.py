"""AI Provider 注册中心与任务路由器（ProviderRegistry + ModelRouter）。

支持：
- 按任务类型配置路由（config/ai_routing.yaml），支持运行期动态改配而无需修改业务逻辑。
- 严格遵循安全回退策略：禁止在未获明确授权时静默切换至另一个付费 Provider。
"""

from __future__ import annotations

from app.ai_gateway.base import AIProvider, ProviderError
from app.core.config import AIRoutingConfig
from app.core.exceptions import ValidationError


class ProviderRegistry:
    """管理全部已注册的 AIProvider 实例，便于后续无侵入接入更多模型服务商。"""

    def __init__(self) -> None:
        self._providers: dict[str, AIProvider] = {}

    def register(self, provider: AIProvider) -> None:
        self._providers[provider.provider_name.lower()] = provider

    def get(self, name: str) -> AIProvider:
        key = name.strip().lower()
        if key == "gpt":
            key = "openai"
        if key not in self._providers:
            raise ProviderError(f"未注册的 AI Provider: {name!r}", provider=name)
        return self._providers[key]

    def list_names(self) -> list[str]:
        return sorted(self._providers.keys())

    def get_statuses(self) -> list[dict[str, object]]:
        return [
            {
                "provider": name,
                "configured": provider.is_configured(),
                "default_model": provider.default_model(),
            }
            for name, provider in sorted(self._providers.items())
        ]


class ModelRouter:
    """按任务类型解析目标 Provider 与受策略约束的可选回退路径。"""

    def __init__(self, routing_config: AIRoutingConfig, registry: ProviderRegistry) -> None:
        self._config = routing_config
        self._registry = registry

    def get_routing_table(self) -> dict[str, str]:
        return dict(self._config.task_routing)

    def set_task_route(self, task_type: str, target_provider: str) -> None:
        cleaned = target_provider.strip().lower()
        if cleaned == "gpt":
            cleaned = "openai"
        if cleaned != "both" and cleaned not in self._registry.list_names():
            raise ValidationError(f"路由目标 Provider 不存在: {target_provider!r}")
        self._config.task_routing[task_type] = cleaned

    def resolve_providers(
        self,
        task_type: str,
        *,
        preferred_provider: str | None = None,
    ) -> list[AIProvider]:
        target = (preferred_provider or self._config.task_routing.get(task_type) or "openai").strip().lower()
        if target == "both":
            return [self._registry.get("openai"), self._registry.get("gemini")]
        return [self._registry.get(target)]

    def resolve_authorized_fallback(
        self,
        failed_provider_name: str,
        *,
        allow_fallback: bool = False,
        fallback_provider: str | None = None,
    ) -> AIProvider | None:
        """仅当策略与调用方均显式允许时返回授权回退 Provider，绝不静默切换。"""
        if not (allow_fallback and self._config.budget.allow_silent_paid_fallback):
            if not allow_fallback:
                return None
            # 即使调用方传 allow_fallback=True，若全局策略禁止也拒绝静默跨付费商切换，除非指定 fallback_provider
            if fallback_provider is None:
                return None

        if fallback_provider is not None:
            candidate = self._registry.get(fallback_provider)
            return candidate if candidate.provider_name != failed_provider_name else None

        for name in self._registry.list_names():
            if name != failed_provider_name:
                candidate = self._registry.get(name)
                if candidate.is_configured():
                    return candidate
        return None
