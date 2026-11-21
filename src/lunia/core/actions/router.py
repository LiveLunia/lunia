from lunia.core.providers import AdapterProviders

from .executor import ActionExecutor
from .models import Action, ActionResult


class ActionRouter:
    """根据 Adapter 实例标识查找能力并转发行动。"""

    def __init__(
        self, providers_by_adapter: dict[str, AdapterProviders] | None = None
    ) -> None:
        self._providers = {} if providers_by_adapter is None else providers_by_adapter

    def register(self, adapter_id: str, providers: AdapterProviders) -> None:
        if adapter_id in self._providers:
            raise ValueError(f"Adapter 已注册: {adapter_id}")
        self._providers[adapter_id] = providers

    def unregister(self, adapter_id: str) -> None:
        self._providers.pop(adapter_id, None)

    async def execute(self, action: Action) -> ActionResult:
        providers = self._providers.get(action.adapter_id)
        if providers is None:
            raise LookupError(f"未找到 Adapter: {action.adapter_id}")
        return await ActionExecutor.execute(action, providers)
