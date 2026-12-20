import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace

from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.models import LLMRequest, LLMResponse, StreamEvent
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.resources.store import ResourceStore


class LLMManager:
    """按别名路由模型、按 Provider 复用协议客户端，提供 complete / stream 双接口。"""

    def __init__(
        self,
        providers: dict[str, ProviderConfig],
        models: dict[str, ModelConfig],
        resources: ResourceStore,
    ) -> None:
        self._models = models.copy()
        self._clients = {
            name: OpenAICompatibleClient(
                provider=name,
                base_url=config.base_url,
                api_key=config.api_key,
                resources=resources,
            )
            for name, config in providers.items()
        }
        self._closed = False

    def _resolve(
        self,
        request: LLMRequest,
    ) -> tuple[LLMRequest, OpenAICompatibleClient]:
        """解析模型别名并合并模型级默认生成参数（请求显式值优先）。"""
        if self._closed:
            raise RuntimeError("LLMManager 已关闭")

        config = self._models.get(request.model)
        if config is None:
            raise LookupError(f"未知模型别名: {request.model}")

        client = self._clients.get(config.provider)
        if client is None:
            raise LookupError(f"未知 LLM Provider: {config.provider}")

        resolved = replace(
            request,
            model=config.model_id,
            max_tokens=request.max_tokens
            if request.max_tokens is not None
            else config.max_tokens,
            temperature=request.temperature
            if request.temperature is not None
            else config.temperature,
            reasoning_effort=request.reasoning_effort
            if request.reasoning_effort is not None
            else config.reasoning_effort,
        )
        return resolved, client

    async def complete(
        self,
        request: LLMRequest,
    ) -> LLMResponse:
        """执行非流式模型请求，直接返回完整的 LLMResponse。"""
        request, client = self._resolve(request)

        return await client.complete(
            model=request.model,
            messages=request.messages,
            max_tokens=request.max_tokens,
            tools=request.tools,
            temperature=request.temperature,
            reasoning_effort=request.reasoning_effort,
        )

    async def stream(
        self,
        request: LLMRequest,
    ) -> AsyncGenerator[StreamEvent]:
        """执行流式模型请求，以异步生成器逐条转发协议层的标准化 StreamEvent。"""
        request, client = self._resolve(request)

        events = client.stream(
            model=request.model,
            messages=request.messages,
            max_tokens=request.max_tokens,
            tools=request.tools,
            temperature=request.temperature,
            reasoning_effort=request.reasoning_effort,
        )

        # 通过 aclosing 确保调用方提前退出、取消或抛错时立即关闭下游生成器与 HTTP 流。
        async with aclosing(events):
            async for event in events:
                yield event

    async def close(self) -> None:
        """幂等关闭全部 Provider 客户端；取消期间仍等待底层连接清理完毕再重新抛出。"""
        if self._closed:
            return

        self._closed = True

        closing = asyncio.gather(
            *(client.close() for client in self._clients.values()),
            return_exceptions=True,
        )
        try:
            # 屏蔽外部取消以避免部分客户端连接未关闭即退出；取消后再补等清理完成。
            results = await asyncio.shield(closing)
        except asyncio.CancelledError:
            await closing
            raise

        failures = [result for result in results if isinstance(result, BaseException)]
        if len(failures) == 1:
            raise failures[0]
        if failures:
            raise BaseExceptionGroup("关闭 LLM 客户端失败", failures)
