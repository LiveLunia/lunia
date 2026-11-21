import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.llm import (
    LLMManager,
    LLMRequest,
    LLMResponse,
    Message,
    ModelConfig,
    ProviderConfig,
)
from lunia.llm.protocols.openai import OpenAICompatibleClient


def test_llm_manager_routes_model(monkeypatch: pytest.MonkeyPatch) -> None:
    client = AsyncMock(spec=OpenAICompatibleClient)
    client.complete.return_value = LLMResponse(content="你好！", model="deepseek-flash")
    factory = Mock(return_value=client)
    monkeypatch.setattr("lunia.llm.manager.OpenAICompatibleClient", factory)

    async def scenario() -> None:
        manager = LLMManager(
            providers={
                "deepseek": ProviderConfig(
                    base_url="https://api.deepseek.com",
                    api_key="test-key",
                ),
            },
            models={
                "chat": ModelConfig(
                    provider="deepseek",
                    model_id="deepseek-flash",
                ),
            },
        )

        try:
            request = LLMRequest(
                model="chat",
                messages=[
                    Message(role="user", content="你好"),
                ],
            )

            result = await manager.complete(request)

            assert result.content == "你好！"

            client.complete.assert_awaited_once_with(
                model="deepseek-flash",
                messages=request.messages,
            )
        finally:
            await manager.close()

    asyncio.run(scenario())

    factory.assert_called_once_with(
        base_url="https://api.deepseek.com", api_key="test-key"
    )
    client.close.assert_awaited_once()
