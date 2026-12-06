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
                    temperature=None,
                    reasoning_effort=None,
                ),
                call(
                    model="deepseek-flash",
                    messages=request.messages,
                    max_tokens=64,
                    tools=(),
                    temperature=None,
                    reasoning_effort=None,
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
    ("outcome", "error_type", "error_message"),
    [
        ("success", None, None),
        ("network", APIConnectionError, None),
        ("rejected", BadRequestError, None),
        ("cancelled", asyncio.CancelledError, None),
        ("truncated_text", None, None),
        ("truncated_tool_arguments", None, None),
        ("truncated_empty", None, None),
        ("filtered_empty", None, None),
        ("filtered_tool_calls", None, None),
        ("provider_terminal", None, None),
        ("stop_with_tool_calls", ValueError, "stop.*工具调用"),
        ("tool_calls_without_calls", ValueError, "tool_calls.*未返回工具调用"),
        ("missing_tool_call_id", ValueError, "ToolCall ID 必须"),
        ("empty_tool_call_id", ValueError, "ToolCall ID 必须"),
        ("whitespace_tool_call_id", ValueError, "ToolCall ID 必须"),
        ("non_string_tool_call_id", ValueError, "ToolCall ID 必须"),
        ("duplicate_tool_call_ids", ValueError, "ToolCall ID 重复"),
        ("missing_finish_reason", ValueError, "有效的 finish_reason"),
        ("blank_finish_reason", ValueError, "有效的 finish_reason"),
        ("function_call", ValueError, "拒绝旧版工具协议"),
        ("truncated_function_call", ValueError, "拒绝旧版工具协议"),
        ("function_call_finish_reason", ValueError, "不支持旧版工具调用协议"),
        ("custom_tool", ValueError, "携带非法字段"),
        ("no_choices", ValueError, "未返回任何候选结果"),
    ],
)
def test_chat_completions_request_and_error_propagation(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    resources: ResourceStore,
    outcome: str,
    error_type: type[BaseException] | None,
    error_message: str | None,
) -> None:
    monkeypatch.setenv("LUNIA_DEBUG", "1")
    caplog.set_level("DEBUG", logger="lunia.llm.protocols.openai")
    requests: list[httpx2.Request] = []
    response_text = " 离线回复\n"
    finish_reason: str | None = "stop"
    if outcome.startswith("truncated_"):
        finish_reason = "length"
    elif outcome.startswith("filtered_"):
        finish_reason = "content_filter"
    elif outcome == "provider_terminal":
        finish_reason = "provider_blocked"
    elif outcome in {
        "tool_calls_without_calls",
        "missing_tool_call_id",
        "empty_tool_call_id",
        "whitespace_tool_call_id",
        "non_string_tool_call_id",
        "duplicate_tool_call_ids",
        "custom_tool",
    }:
        finish_reason = "tool_calls"
    elif outcome == "function_call_finish_reason":
        finish_reason = "function_call"
    elif outcome == "missing_finish_reason":
        finish_reason = None
    elif outcome == "blank_finish_reason":
        finish_reason = " "

    response_content = (
        None
        if outcome in {"truncated_empty", "truncated_tool_arguments", "filtered_empty"}
        else response_text
    )
    response_message: dict[str, object] = {
        "role": "assistant",
        "content": response_content,
    }
    arguments = '{"query":' if outcome == "truncated_tool_arguments" else "{}"
    call_ids = {
        "truncated_tool_arguments": (None,),
        "filtered_tool_calls": ("call_1",),
        "provider_terminal": ("call_1",),
        "stop_with_tool_calls": ("call_1",),
        "missing_tool_call_id": (None,),
        "empty_tool_call_id": ("",),
        "whitespace_tool_call_id": (" \t\n",),
        "non_string_tool_call_id": (123,),
        "duplicate_tool_call_ids": ("call_1", "call_1"),
    }.get(outcome, ())
    if call_ids:
        calls: list[dict[str, object]] = []
        for call_id in call_ids:
            raw_call: dict[str, object] = {
                "type": "function",
                "function": {"name": "lookup", "arguments": arguments},
            }
            if call_id is not None:
                raw_call["id"] = call_id
            calls.append(raw_call)
        response_message["tool_calls"] = calls
    if outcome in {"function_call", "truncated_function_call"}:
        response_message["function_call"] = {"name": "lookup", "arguments": "{}"}
    if outcome == "custom_tool":
        response_message["tool_calls"] = [
            {
                "id": "call_1",
                "type": "custom",
                "custom": {"name": "lookup", "input": "raw input"},
            }
        ]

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
                "model": "offline-model-version",
                "usage": {
                    "prompt_tokens": 7,
                    "completion_tokens": 4,
                    "total_tokens": 11,
                },
                "choices": []
                if outcome == "no_choices"
                else [
                    {
                        "index": 0,
                        **(
                            {"finish_reason": finish_reason}
                            if finish_reason is not None
                            else {}
                        ),
                        "message": response_message,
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
                result = await manager.complete(request)
                assert result.message.role == "assistant"
                assert result.message.content == (
                    (TextPart(response_content),)
                    if response_content is not None
                    else ()
                )
                assert result.message.tool_calls == ()
                assert result.model == "offline-model-version"
                assert result.usage == Usage(
                    input_tokens=7, output_tokens=4, total_tokens=11
                )
                assert result.finish_reason == finish_reason
            else:
                with pytest.raises(error_type, match=error_message):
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
    assert json.loads(payload) == {"messages": expected_messages}
    if outcome == "no_choices":
        assert logs[1].getMessage() == (
            "LLM 响应 response_model=offline-model-version choices=[]"
        )
    elif outcome not in {"network", "rejected", "cancelled"}:
        assert logs[1].levelname == "DEBUG"
        header, body = logs[1].getMessage().split("\n", 1)
        assert header == (
            f"LLM 响应 response_model=offline-model-version finish_reason={finish_reason}"
        )
        assert json.loads(body) == response_message
    if error_type is None:
        assert logs[2].levelname == "INFO"
        assert (
            "response_model=offline-model-version usage=Usage(input_tokens=7, "
            "output_tokens=4, total_tokens=11) elapsed=" in logs[2].getMessage()
        )
    assert request.url.path == "/chat/completions"
    assert json.loads(request.content) == {
        "model": "deepseek-flash",
        "messages": expected_messages,
        "max_tokens": 128,
    }


def test_tool_call_round_trip_preserves_wire_payload_and_debug_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    resources: ResourceStore,
) -> None:
    monkeypatch.setenv("LUNIA_DEBUG", "1")
    logger = "lunia.llm.protocols.openai"
    caplog.set_level("DEBUG", logger=logger)
    api_key = "offline-secret"
    payloads: list[dict[str, object]] = []
    tool = ToolDefinition(
        "get_time",
        "查询当前时间",
        {
            "type": "object",
            "properties": {"timezone": {"type": "string", "description": "IANA 时区"}},
            "required": ["timezone"],
            "additionalProperties": False,
        },
    )
    arguments = ' {\n  "timezone": "Asia/Shanghai"\n} '
    assistant = {
        "role": "assistant",
        "content": " 我先查询时间。\n",
        "tool_calls": [
            {
                "id": "call_time",
                "type": "function",
                "function": {"name": "get_time", "arguments": arguments},
            },
        ],
    }
    final_message = {"role": "assistant", "content": " 上海现在是上午九点。\n"}

    def respond(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["Authorization"] == f"Bearer {api_key}"
        payloads.append(json.loads(request.content))
        first = len(payloads) == 1
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": "offline-version",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls" if first else "stop",
                        "message": assistant if first else final_message,
                    },
                ],
            },
        )

    async def scenario() -> None:
        sdk = AsyncOpenAI(
            base_url="https://offline.invalid",
            api_key=api_key,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )
        monkeypatch.setattr(
            "lunia.llm.protocols.openai.AsyncOpenAI", Mock(return_value=sdk)
        )
        manager = LLMManager(
            providers={"offline": ProviderConfig("https://offline.invalid", api_key)},
            models={"chat": ModelConfig("offline", "offline-model")},
            resources=resources,
        )
        messages = [Message("user", (TextPart("上海现在几点？"),))]
        try:
            first = await manager.complete(LLMRequest("chat", messages, tools=(tool,)))
            assert first == LLMResponse(
                Message(
                    "assistant",
                    (TextPart(" 我先查询时间。\n"),),
                    (ToolCall("call_time", "get_time", arguments),),
                ),
                "offline-version",
                finish_reason="tool_calls",
            )
            messages.extend(
                (
                    first.message,
                    Message(
                        "tool",
                        (TextPart("上午"), TextPart("九点")),
                        tool_call_id="call_time",
                    ),
                )
            )
            final = await manager.complete(LLMRequest("chat", messages, tools=(tool,)))
            assert final == LLMResponse(
                Message("assistant", (TextPart(" 上海现在是上午九点。\n"),)),
                "offline-version",
                finish_reason="stop",
            )
        finally:
            await manager.close()

    asyncio.run(scenario())

    expected_tools = [
        {
            "type": "function",
            "function": {
                "name": "get_time",
                "description": "查询当前时间",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "timezone": {"type": "string", "description": "IANA 时区"}
                    },
                    "required": ["timezone"],
                    "additionalProperties": False,
                },
            },
        }
    ]
    user = {"role": "user", "content": "上海现在几点？"}
    feedback = {"role": "tool", "content": "上午九点", "tool_call_id": "call_time"}
    expected_requests = [
        {"messages": [user], "tools": expected_tools},
        {"messages": [user, assistant, feedback], "tools": expected_tools},
    ]
    assert payloads == [
        {"model": "offline-model", **request} for request in expected_requests
    ]
    logs = [record.getMessage() for record in caplog.records if record.name == logger]
    assert all(
        api_key not in entry and "authorization" not in entry.lower() for entry in logs
    )
    assert [
        json.loads(entry.split("\n", 1)[1])
        for entry in logs
        if entry.startswith("LLM 请求") and "\n" in entry
    ] == expected_requests
    assert [
        (header, json.loads(body))
        for entry in logs
        if entry.startswith("LLM 响应")
        for header, body in [entry.split("\n", 1)]
    ] == [
        ("LLM 响应 response_model=offline-version finish_reason=tool_calls", assistant),
        ("LLM 响应 response_model=offline-version finish_reason=stop", final_message),
    ]


_TOOL_CALL = ToolCall("call_1", "lookup", "{}")


@pytest.mark.parametrize(
    ("message", "error"),
    [
        (Message("system", tool_calls=(_TOOL_CALL,)), "工具调用"),
        (Message("system", tool_call_id="call_1"), "工具调用"),
        (Message("user", (TextPart("hello"),), (_TOOL_CALL,)), "工具调用"),
        (Message("user", (TextPart("hello"),), tool_call_id="call_1"), "工具调用"),
        (Message("assistant", tool_call_id="call_1"), "assistant 携带非法字段"),
        (Message("assistant"), "assistant 消息没有有效内容"),
        (Message("assistant", (TextPart(" \n"),)), "assistant 消息没有有效内容"),
        (Message("assistant", tool_calls=(_TOOL_CALL,)), "缺少工具结果"),
        (Message("tool", (TextPart("result"),)), "tool 未携带有效字段"),
        (
            Message("tool", (TextPart("result"),), tool_call_id=""),
            "tool 未携带有效字段",
        ),
        (
            Message("tool", tool_calls=(_TOOL_CALL,), tool_call_id="call_1"),
            "tool 携带非法字段",
        ),
    ],
)
def test_unsupported_requests_are_rejected_before_transport(
    monkeypatch: pytest.MonkeyPatch,
    resources: ResourceStore,
    message: Message,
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
                await manager.complete(LLMRequest("chat", [message]))
        finally:
            await manager.close()

    asyncio.run(scenario())
