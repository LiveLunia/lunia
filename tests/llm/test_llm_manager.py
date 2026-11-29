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
    Usage,
)
from lunia.llm.models import TextPart, ToolCall, ToolDefinition
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.resources.store import ResourceStore


@pytest.fixture
def resources() -> ResourceStore:
    return Mock(spec=ResourceStore)


def test_llm_manager_routes_model(
    monkeypatch: pytest.MonkeyPatch, resources: ResourceStore
) -> None:
    client = AsyncMock(spec=OpenAICompatibleClient)
    response = LLMResponse(
        message=Message(role="assistant", content=(TextPart("你好！"),)),
        model="deepseek-flash",
    )
    client.complete.return_value = response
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
            resources=resources,
        )

        try:
            request = LLMRequest(
                model="chat",
                messages=[
                    Message(role="user", content=(TextPart("你好"),)),
                ],
            )

            result = await manager.complete(request)

            assert result is response

            short = await manager.complete(
                replace(request, model="short", max_tokens=64)
            )
            assert short == result
            assert client.complete.await_args_list == [
                call(
                    model="deepseek-flash",
                    messages=request.messages,
                    max_tokens=None,
                    tools=(),
                ),
                call(
                    model="deepseek-flash",
                    messages=request.messages,
                    max_tokens=64,
                    tools=(),
                ),
            ]
        finally:
            await manager.close()

    asyncio.run(scenario())

    factory.assert_called_once_with(
        base_url="https://api.deepseek.com", api_key="test-key", resources=resources
    )
    client.close.assert_awaited_once()


def test_close_attempts_other_clients_after_failure(
    monkeypatch: pytest.MonkeyPatch,
    resources: ResourceStore,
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
            resources=resources,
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
    resources: ResourceStore,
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
            resources=resources,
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
        ("tool_calls", ValueError),
        ("function_call", ValueError),
        ("tool_finish_reason", ValueError),
    ],
)
def test_chat_completions_request_and_error_propagation(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    resources: ResourceStore,
    outcome: str,
    error_type: type[BaseException] | None,
) -> None:
    caplog.set_level("DEBUG", logger="lunia.llm.protocols.openai")
    requests: list[httpx2.Request] = []
    response_text = " 离线回复\n"

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if outcome == "network":
            raise httpx2.ConnectError("离线连接错误", request=request)
        if outcome == "rejected":
            return httpx2.Response(400, json={"error": {"message": "离线拒绝"}})
        if outcome == "cancelled":
            raise asyncio.CancelledError()
        message: dict[str, object] = {"role": "assistant", "content": response_text}
        function = {"name": "lookup", "arguments": "{}"}
        finish_reason = "length"
        if outcome == "tool_calls":
            message["tool_calls"] = [
                {"id": "call_1", "type": "function", "function": function}
            ]
        if outcome == "function_call":
            message["function_call"] = function
        if outcome == "tool_finish_reason":
            finish_reason = "tool_calls"
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": "offline-model-version",
                "usage": {
                    "prompt_tokens": 7,
                    "completion_tokens": 4,
                    "total_tokens": 11,
                },
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": finish_reason,
                        "message": message,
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
            resources=resources,
        )
        request = LLMRequest(
            model="chat",
            messages=[
                Message(role="system", content=(TextPart("你是"), TextPart(" Lunia"))),
                Message(role="assistant", content=(TextPart("你好"), TextPart("！"))),
                Message(role="user", content=(TextPart("请"), TextPart("\n继续"))),
            ],
            max_tokens=128,
        )
        try:
            if error_type is None:
                assert await manager.complete(request) == LLMResponse(
                    message=Message(
                        role="assistant", content=(TextPart(response_text),)
                    ),
                    model="offline-model-version",
                    usage=Usage(input_tokens=7, output_tokens=4, total_tokens=11),
                    finish_reason="length",
                )
            elif error_type is ValueError:
                with pytest.raises(ValueError, match="不支持工具调用"):
                    await manager.complete(request)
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
    expected_messages = [
        {"role": "system", "content": "你是 Lunia"},
        {"role": "assistant", "content": "你好！"},
        {"role": "user", "content": "请\n继续"},
    ]
    assert json.loads(payload) == expected_messages
    if outcome == "success":
        assert logs[1].levelname == "INFO"
        assert (
            "response_model=offline-model-version usage=Usage(" in logs[1].getMessage()
        )
        assert logs[2].levelname == "DEBUG"
        assert logs[2].getMessage() == f"LLM 响应\n{response_text}"
    assert request.url.path == "/chat/completions"
    assert json.loads(request.content) == {
        "model": "deepseek-flash",
        "messages": expected_messages,
        "max_tokens": 128,
    }


@pytest.mark.parametrize(
    ("messages", "tools", "error"),
    [
        (
            [
                Message(
                    "assistant", (TextPart("hello"),), (ToolCall("1", "lookup", "{}"),)
                )
            ],
            (),
            "工具调用",
        ),
        ([Message("assistant", tool_call_id="1")], (), "工具调用"),
        ([Message("tool", (TextPart("result"),), tool_call_id="1")], (), "tool 角色"),
        (
            [Message("user", (TextPart("hello"),))],
            (ToolDefinition("lookup", "", {}),),
            "tools",
        ),
    ],
)
def test_unsupported_requests_are_rejected_before_transport(
    monkeypatch: pytest.MonkeyPatch,
    resources: ResourceStore,
    messages: list[Message],
    tools: tuple[ToolDefinition, ...],
    error: str,
) -> None:
    def respond(_request: httpx2.Request) -> httpx2.Response:
        pytest.fail("不支持的请求进入了 HTTP transport")

    async def scenario() -> None:
        sdk = AsyncOpenAI(
            base_url="https://offline.invalid",
            api_key="test-key",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )
        monkeypatch.setattr(
            "lunia.llm.protocols.openai.AsyncOpenAI", Mock(return_value=sdk)
        )
        manager = LLMManager(
            providers={"offline": ProviderConfig("https://offline.invalid", "key")},
            models={"chat": ModelConfig("offline", "offline-model")},
            resources=resources,
        )
        try:
            with pytest.raises(ValueError, match=error):
                await manager.complete(LLMRequest("chat", messages, tools=tools))
        finally:
            await manager.close()

    asyncio.run(scenario())
