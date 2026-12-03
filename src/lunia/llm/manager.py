import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing

from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.models import LLMRequest, LLMResponse, StreamEvent
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.resources.store import ResourceStore


class LLMManager:
    """管理模型别名与 Provider 客户端。"""

    def __init__(
        self,
        providers: dict[str, ProviderConfig],
        models: dict[str, ModelConfig],
        resources: ResourceStore,
    ) -> None:
        self._models = models.copy()
        self._clients = {
            name: OpenAICompatibleClient(
                base_url=config.base_url,
                api_key=config.api_key,
                resources=resources,
            )
            for name, config in providers.items()
        }
        self._closed = False

    def _resolve(
        self,
        model: str,
    ) -> tuple[ModelConfig, OpenAICompatibleClient]:
        """根据模型别名查找模型配置与协议客户端。"""
        if self._closed:
            raise RuntimeError("LLMManager 已关闭")

        config = self._models.get(model)
        if config is None:
            raise LookupError(f"未知模型别名: {model}")

        client = self._clients.get(config.provider)
        if client is None:
            raise LookupError(f"未知 LLM Provider: {config.provider}")

        return config, client

    async def complete(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """执行非流式模型请求。"""
        config, client = self._resolve(request.model)

        return await client.complete(
            model=config.model_id,
            messages=request.messages,
            max_tokens=request.max_tokens,
            tools=request.tools,
        )

    async def stream(
        self,
        request: LLMRequest,
    ) -> AsyncGenerator[StreamEvent]:
        """执行流式模型请求，转发协议层的增量事件。"""
        config, client = self._resolve(request.model)

        events = client.stream(
            model=config.model_id,
            messages=request.messages,
            max_tokens=request.max_tokens,
            tools=request.tools,
        )

        async with aclosing(events):
            async for event in events:
                yield event

    async def close(self) -> None:
        if self._closed:
            return

        self._closed = True

        closing = asyncio.gather(
            *(client.close() for client in self._clients.values()),
            return_exceptions=True,
        )
        try:
            results = await asyncio.shield(closing)
        except asyncio.CancelledError:
            await closing
            raise

        failures = [result for result in results if isinstance(result, BaseException)]
        if len(failures) == 1:
            raise failures[0]
        if failures:
            raise BaseExceptionGroup("关闭 LLM 客户端失败", failures)
