import asyncio
import json
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, call

import httpx2
import pytest
from openai import APIConnectionError, AsyncOpenAI, BadRequestError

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
                "short": ModelConfig(provider="deepseek", model_id="deepseek-flash"),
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

            short = await manager.complete(
                replace(request, model="short", max_tokens=64)
            )
            assert short == result
            assert client.complete.await_args_list == [
                call(
                    model="deepseek-flash", messages=request.messages, max_tokens=None
                ),
                call(model="deepseek-flash", messages=request.messages, max_tokens=64),
            ]
        finally:
            await manager.close()

    asyncio.run(scenario())

    factory.assert_called_once_with(
        base_url="https://api.deepseek.com", api_key="test-key"
    )
    client.close.assert_awaited_once()


def test_close_attempts_other_clients_after_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = AsyncMock(spec=OpenAICompatibleClient)
    second = AsyncMock(spec=OpenAICompatibleClient)
    first.close.side_effect = RuntimeError("关闭第一个客户端失败")
    monkeypatch.setattr(
        "lunia.llm.manager.OpenAICompatibleClient", Mock(side_effect=[first, second])
    )

    async def scenario() -> None:
        manager = LLMManager(
            providers={
                "first": ProviderConfig(
                    base_url="https://first.invalid", api_key="key"
                ),
                "second": ProviderConfig(
                    base_url="https://second.invalid", api_key="key"
                ),
            },
            models={},
        )
        with pytest.raises(RuntimeError, match="关闭第一个客户端失败"):
            await manager.close()
        await manager.close()
        with pytest.raises(RuntimeError, match="LLMManager 已关闭"):
            await manager.complete(LLMRequest(model="chat", messages=[]))

    asyncio.run(scenario())

    first.close.assert_awaited_once()
    second.close.assert_awaited_once()


def test_close_finishes_before_propagating_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = AsyncMock(spec=OpenAICompatibleClient)
    monkeypatch.setattr(
        "lunia.llm.manager.OpenAICompatibleClient", Mock(return_value=client)
    )

    async def scenario() -> None:
        started = asyncio.Event()
        finish = asyncio.Event()
        closed = asyncio.Event()

        async def close() -> None:
            started.set()
            await finish.wait()
            closed.set()

        client.close.side_effect = close
        manager = LLMManager(
            providers={
                "main": ProviderConfig(base_url="https://main.invalid", api_key="key")
            },
            models={},
        )
        task = asyncio.create_task(manager.close())
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        finish.set()

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)
        assert closed.is_set()
        await manager.close()

    asyncio.run(scenario())
    client.close.assert_awaited_once()


@pytest.mark.parametrize(
    ("outcome", "error_type"),
    [
        ("success", None),
        ("network", APIConnectionError),
        ("rejected", BadRequestError),
        ("cancelled", asyncio.CancelledError),
    ],
)
def test_chat_completions_request_and_error_propagation(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    outcome: str,
    error_type: type[BaseException] | None,
) -> None:
    caplog.set_level("DEBUG", logger="lunia.llm.protocols.openai")
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if outcome == "network":
            raise httpx2.ConnectError("离线连接错误", request=request)
        if outcome == "rejected":
            return httpx2.Response(400, json={"error": {"message": "离线拒绝"}})
        if outcome == "cancelled":
            raise asyncio.CancelledError()
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "离线回复"},
                    }
                ],
            },
        )

    async def scenario() -> None:
        sdk = AsyncOpenAI(
            base_url="https://api.deepseek.com",
            api_key="test-key",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )
        monkeypatch.setattr(
            "lunia.llm.protocols.openai.AsyncOpenAI", Mock(return_value=sdk)
        )
        manager = LLMManager(
            providers={
                "deepseek": ProviderConfig(
                    base_url="https://api.deepseek.com", api_key="test-key"
                ),
            },
            models={
                "chat": ModelConfig(provider="deepseek", model_id="deepseek-flash")
            },
        )
        request = LLMRequest(
            model="chat",
            messages=[Message(role="user", content="你好")],
            max_tokens=128,
        )
        try:
            if error_type is None:
                assert (await manager.complete(request)).content == "离线回复"
            else:
                with pytest.raises(error_type):
                    await manager.complete(request)
        finally:
            await manager.close()

    asyncio.run(scenario())

    (request,) = requests
    logs = [r for r in caplog.records if r.name == "lunia.llm.protocols.openai"]
    assert "test-key" not in "".join(r.getMessage() for r in logs)
    assert logs[0].levelname == "DEBUG"
    header, payload = logs[0].getMessage().split("\n", 1)
    assert "model=deepseek-flash max_tokens=128" in header
    assert json.loads(payload) == [{"role": "user", "content": "你好"}]
    if outcome == "success":
        assert logs[1].levelname == "INFO"
        assert "usage=None elapsed=" in logs[1].getMessage()
        assert logs[2].levelname == "DEBUG"
        assert logs[2].getMessage() == "LLM 响应\n离线回复"
    assert request.url.path == "/chat/completions"
    assert json.loads(request.content) == {
        "model": "deepseek-flash",
        "messages": [{"role": "user", "content": "你好"}],
        "max_tokens": 128,
    }
