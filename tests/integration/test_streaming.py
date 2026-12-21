import asyncio
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from unittest.mock import Mock

import httpx2
import pytest
from openai import APIConnectionError, AsyncOpenAI

from lunia.harness import ConvService, HarnessEngine, SessionKey, SessionStore, Turn
from lunia.harness.models import PromptInjection
from lunia.llm import LLMManager, LLMRequest, LLMResponse, Message, Usage
from lunia.llm.aggregator import StreamAggregator
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.models import (
    StreamEnd,
    StreamEvent,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallDelta,
    ToolDefinition,
)
from lunia.resources.store import ResourceStore
from lunia.tools.executor import ToolExecutor
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry

MODEL = "offline-model"
QUESTION = Message("user", (TextPart("Hello"),))
INJECTIONS = (PromptInjection("System"),)
KEY = SessionKey("offline", "private", "stream")
DONE = b"data: [DONE]\n\n"


def chunk(
    delta: dict[str, object] | None = None,
    *,
    finish: str | None = None,
    usage: bool = False,
) -> bytes:
    payload: dict[str, object] = {
        "id": "offline",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": MODEL,
        "choices": []
        if delta is None and finish is None
        else [{"index": 0, "delta": delta or {}, "finish_reason": finish}],
    }
    if usage:
        payload["usage"] = {
            "prompt_tokens": 4,
            "completion_tokens": 2,
            "total_tokens": 6,
        }
    return ("data: " + json.dumps(payload) + "\n\n").encode()


class Body(httpx2.AsyncByteStream):
    def __init__(self, frames: AsyncGenerator[bytes]) -> None:
        self.frames = frames
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for frame in self.frames:
            yield frame

    async def aclose(self) -> None:
        self.closed = True
        await self.frames.aclose()


async def frames(*items: bytes) -> AsyncGenerator[bytes]:
    for item in items:
        yield item


@asynccontextmanager
async def offline_manager(
    monkeypatch: pytest.MonkeyPatch,
    *bodies: Body | httpx2.Response,
    model: ModelConfig | None = None,
) -> AsyncIterator[tuple[LLMManager, list[httpx2.Request]]]:
    url = "https://model.invalid"
    key = "offline-key"
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        body = bodies[len(requests)]
        requests.append(request)
        if isinstance(body, httpx2.Response):
            return body
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, stream=body
        )

    async with AsyncExitStack() as cleanup:
        resources = ResourceStore()
        _ = cleanup.push_async_callback(resources.close)
        sdk = AsyncOpenAI(
            base_url=url,
            api_key=key,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )
        monkeypatch.setattr(
            "lunia.llm.protocols.openai.AsyncOpenAI", Mock(return_value=sdk)
        )
        manager = LLMManager(
            {"offline": ProviderConfig(url, key)},
            {"chat": model or ModelConfig("offline", MODEL)},
            resources,
        )
        _ = cleanup.push_async_callback(manager.close)
        yield manager, requests


@pytest.mark.parametrize("context", [False, True])
@pytest.mark.parametrize("output", [False, True])
def test_text_callback_precedes_stream_end_and_turn_commit(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    context: bool,
    output: bool,
) -> None:
    monkeypatch.delenv("LUNIA_LLM_RAW", raising=False)
    monkeypatch.setenv("LUNIA_DEBUG", "1")
    monkeypatch.setenv("LUNIA_LLM_PROMPT_CONTEXT", str(int(context)))
    monkeypatch.setenv("LUNIA_LLM_OUTPUT", str(int(output)))
    caplog.set_level(logging.DEBUG, logger="lunia")

    async def scenario() -> None:
        store = SessionStore()
        session = store.get_or_create(KEY)
        events: list[StreamEvent] = []

        async def receive(event: StreamEvent) -> None:
            assert session.turns == []
            events.append(event)

        async def text_frames() -> AsyncGenerator[bytes]:
            yield chunk()
            yield chunk({"role": "assistant", "content": ""})
            yield chunk({"content": "Hel"})
            # The HTTP body is still open and has not produced its remaining bytes.
            assert events == [TextDelta("Hel")]
            assert (
                "LLM STREAM" not in caplog.text
                and "LLM RAW RESPONSE" not in caplog.text
            )
            yield chunk({"content": "lo"}, finish="stop")
            yield chunk(usage=True)
            yield DONE

        body = Body(text_frames())
        async with offline_manager(monkeypatch, body) as (manager, requests):
            engine = HarnessEngine(manager, ToolExecutor(ToolRegistry()))
            service = ConvService(engine, store)
            result = await service.chat(
                KEY, QUESTION, injections=INJECTIONS, stream=True, on_event=receive
            )
            assert body.closed

        usage = Usage(4, 2, 6)
        reply = Message("assistant", (TextPart("Hello"),))
        assert result.response == LLMResponse(reply, MODEL, usage, "stop")
        assert result.usage == usage
        assert events == [
            TextDelta("Hel"),
            TextDelta("lo"),
            StreamEnd(MODEL, "stop", usage),
        ]
        assert session.turns == [Turn((QUESTION, reply))]
        (request,) = requests
        assert json.loads(request.content) == {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": "System"},
                {"role": "user", "content": "Hello"},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
        }

    asyncio.run(scenario())

    logs = [
        r.getMessage() for r in caplog.records if r.name == "lunia.llm.protocols.openai"
    ]
    assert ("[1] system\nSystem" in caplog.text) == context
    assert ("[2] user\nHello" in caplog.text) == context
    deltas = [
        line.split("\n", 1)[1] for line in logs if line.startswith("LLM RAW RESPONSE")
    ]
    assert deltas == (["Hello"] if output else [])
    assert "LLM 流式响应" not in caplog.text
    entry = logs[-1]
    assert all(entry.split()[2] in line for line in logs)
    assert MODEL in entry and "finish_reason=stop" in entry
    assert "total_tokens=6" in entry and "elapsed=" in entry


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("override", [False, True])
def test_tool_loop_preserves_generation_params(
    monkeypatch: pytest.MonkeyPatch,
    stream: bool,
    override: bool,
) -> None:
    call = {
        "id": "call_lookup",
        "type": "function",
        "function": {"name": "lookup", "arguments": "{}"},
    }
    tool_reply = "Tool result"
    answer = "Done"

    def completion(message: dict[str, object], finish: str) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": MODEL,
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            },
        )

    async def lookup(_arguments: dict[str, object]) -> str:
        return tool_reply

    async def scenario() -> None:
        tool_message: dict[str, object] = {"role": "assistant", "content": None}
        if stream:
            body = Body(
                frames(
                    chunk({"tool_calls": [{"index": 0, **call}]}, finish="tool_calls"),
                    DONE,
                )
            )
            final = Body(frames(chunk({"content": answer}, finish="stop"), DONE))
        else:
            body = completion({**tool_message, "tool_calls": [call]}, "tool_calls")
            final = completion({"role": "assistant", "content": answer}, "stop")

        registry = ToolRegistry()
        tool = ToolDefinition("lookup", "Look up a value", {})
        registry.register(Tool(tool, lookup))
        model = ModelConfig(
            "offline",
            MODEL,
            max_tokens=512,
            temperature=0.7,
            reasoning_effort="high",
        )
        request = LLMRequest(
            "chat",
            [QUESTION],
            tools=(tool,),
            max_tokens=128 if override else None,
            temperature=0 if override else None,
            reasoning_effort="custom-effort" if override else None,
        )
        async with offline_manager(monkeypatch, body, final, model=model) as (
            manager,
            requests,
        ):
            engine = HarnessEngine(manager, ToolExecutor(registry))
            result = await engine.run(request, stream=stream)

        assert result.response.message.content == (TextPart(answer),)
        assert request.messages == [QUESTION]
        assert len(requests) == 2
        payloads = [json.loads(item.content) for item in requests]
        for payload in payloads:
            assert payload["model"] == MODEL
            assert payload["max_tokens"] == (128 if override else 512)
            assert payload["reasoning_effort"] == (
                "custom-effort" if override else "high"
            )
            assert payload.get("stream", False) is stream
            assert payload["temperature"] == (0 if override else 0.7)

        assert payloads[1]["messages"][1:] == [
            {**tool_message, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "call_lookup", "content": tool_reply},
        ]

    asyncio.run(scenario())


@pytest.mark.parametrize("reason", ["tool_calls", "length", "content_filter"])
def test_interleaved_tool_calls_wait_for_valid_end_and_usage_tail(
    monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    async def scenario() -> None:
        store = SessionStore()
        session = store.get_or_create(KEY)
        events: list[StreamEvent] = []
        executed: list[object] = []
        usage = Usage(4, 2, 6)

        async def receive(event: StreamEvent) -> None:
            assert session.turns == []
            events.append(event)

        async def tool_frames() -> AsyncGenerator[bytes]:
            yield chunk(
                {
                    "tool_calls": [
                        {"index": 1, "id": "second", "type": "function"},
                        {
                            "index": 0,
                            "id": "first",
                            "function": {"name": "lookup", "arguments": '{"n":'},
                        },
                    ]
                }
            )
            yield chunk(
                {
                    "tool_calls": [
                        {
                            "index": 1,
                            "id": "second",
                            "function": {"name": "lookup", "arguments": '{"n": 2'},
                        },
                        {"index": 0, "function": {"arguments": "1}"}},
                    ]
                }
            )
            yield chunk(
                {"tool_calls": [{"index": 1, "function": {"arguments": "}"}}]},
                finish=reason,
            )
            assert not executed
            assert len(events) == 5
            assert all(isinstance(event, ToolCallDelta) for event in events)
            yield chunk(usage=True)
            yield DONE

        tool_body = Body(tool_frames())

        async def lookup(arguments: dict[str, object]) -> str:
            assert tool_body.closed
            assert events[-1] == StreamEnd(MODEL, reason, usage)
            number = arguments["n"]
            executed.append(number)
            return f"result {number}"

        registry = ToolRegistry()
        registry.register(Tool(ToolDefinition("lookup", "Look up a value", {}), lookup))
        reply_body = Body(
            frames(chunk({"content": "Done"}, finish="stop"), chunk(usage=True), DONE)
        )
        async with offline_manager(monkeypatch, tool_body, reply_body) as (
            manager,
            requests,
        ):
            engine = HarnessEngine(manager, ToolExecutor(registry))
            service = ConvService(engine, store)
            talk = service.chat(
                KEY,
                QUESTION,
                tools=registry.definitions(),
                injections=INJECTIONS,
                stream=True,
                on_event=receive,
            )
            if reason != "tool_calls":
                with pytest.raises(ValueError, match=reason):
                    await talk
                assert executed == []
                assert session.turns == []
                assert len(requests) == 1 and tool_body.closed
                aggregate = StreamAggregator()
                for event in events:
                    aggregate.feed(event)
                assert aggregate.build().message.tool_calls == ()
                return
            result = await talk

        assert executed == [1, 2]
        assert result.usage == Usage(8, 4, 12)
        assistant, first, second, reply = result.messages
        assert assistant.tool_calls == (
            ToolCall("first", "lookup", '{"n":1}'),
            ToolCall("second", "lookup", '{"n": 2}'),
        )
        assert first == Message("tool", (TextPart("result 1"),), tool_call_id="first")
        assert second == Message("tool", (TextPart("result 2"),), tool_call_id="second")
        assert reply == Message("assistant", (TextPart("Done"),))
        assert session.turns == [Turn((QUESTION, *result.messages))]
        _, replay = requests
        assert json.loads(replay.content)["messages"][-2:] == [
            {"role": "tool", "content": "result 1", "tool_call_id": "first"},
            {"role": "tool", "content": "result 2", "tool_call_id": "second"},
        ]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "items, match",
    [
        ((chunk({"content": "partial"}),), "finish_reason"),
        ((chunk(finish=" "),), "finish_reason"),
        ((chunk(finish="function_call"),), "旧版"),
        ((chunk({"function_call": {"name": "legacy"}}),), "旧版"),
        ((chunk({"tool_calls": [{"index": 0, "type": "custom"}]}),), "工具类型"),
        ((chunk(finish="stop"), chunk(finish="tool_calls")), "重复"),
        ((chunk(finish="stop"), chunk({"content": "late"})), "结束后"),
    ],
)
def test_protocol_rejects_invalid_stream(
    monkeypatch: pytest.MonkeyPatch, items: tuple[bytes, ...], match: str
) -> None:
    async def scenario() -> None:
        body = Body(frames(*items, DONE))
        async with offline_manager(monkeypatch, body) as (manager, _):
            events: list[StreamEvent] = []
            with pytest.raises(ValueError, match=match):
                async for event in manager.stream(LLMRequest("chat", [QUESTION])):
                    events.append(event)
            assert not any(isinstance(event, StreamEnd) for event in events)
            assert body.closed

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "mode", ["close", "network", "callback", "cancel-read", "cancel-callback"]
)
def test_stream_cleanup_and_interrupted_turn(
    monkeypatch: pytest.MonkeyPatch, mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("LUNIA_LLM_RAW", "1")
    caplog.set_level(logging.INFO, logger="lunia")

    async def scenario() -> None:
        blocked = asyncio.Event()
        error = RuntimeError("callback failed")

        async def interrupted() -> AsyncGenerator[bytes]:
            yield chunk({"content": "partial"})
            if mode == "network":
                yield chunk(finish="stop")
                raise httpx2.ReadError("interrupted during usage tail")
            blocked.set()
            await asyncio.Future()

        body = Body(interrupted())
        async with offline_manager(monkeypatch, body) as (manager, _):
            if mode == "close":
                events = manager.stream(LLMRequest("chat", [QUESTION]))
                assert await anext(events) == TextDelta("partial")
                await events.aclose()
                assert body.closed
                assert not blocked.is_set()
                return

            async def receive(event: StreamEvent) -> None:
                if mode == "callback":
                    raise error
                if mode == "cancel-callback":
                    assert event == TextDelta("partial")
                    blocked.set()
                    await asyncio.Future()

            store = SessionStore()
            engine = HarnessEngine(manager, ToolExecutor(ToolRegistry()))
            service = ConvService(engine, store)
            talk = service.chat(
                KEY, QUESTION, injections=INJECTIONS, stream=True, on_event=receive
            )
            if mode.startswith("cancel-"):
                async with asyncio.timeout(5):
                    task = asyncio.create_task(talk)
                    await blocked.wait()
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
            elif mode == "callback":
                with pytest.raises(RuntimeError) as raised:
                    await talk
                assert raised.value is error
            else:
                with pytest.raises(APIConnectionError):
                    await talk

            assert body.closed
            session = store.get_or_create(KEY)
            assert session.turns == []
            assert not session.lock.locked()

    asyncio.run(scenario())

    (response,) = [msg for msg in caplog.messages if msg.startswith("LLM RAW RESPONSE")]
    status = {
        "network": "failed",
        "close": "interrupted",
        "callback": "interrupted",
    }.get(mode, "cancelled")
    assert f"status={status}" in response
    (detail,) = [
        record.__dict__["request_detail"]
        for record in caplog.records
        if "request_detail" in record.__dict__
    ]
    assert detail["status"] == status
    assert detail["usage"] is None
    if status == "interrupted":
        assert detail["error"] is None
    else:
        assert detail["error"]
    assert response.endswith("\npartial")


@pytest.mark.parametrize(
    "events, match",
    [
        ((TextDelta("partial"),), "未完成"),
        ((StreamEnd(MODEL, ""),), "finish_reason"),
        ((StreamEnd(MODEL, "stop"), StreamEnd(MODEL, "stop")), "结束后"),
        ((StreamEnd(MODEL, "stop"), TextDelta("late")), "结束后"),
        ((ToolCallDelta(-1, "id", "lookup", "{}"),), "index"),
        ((ToolCallDelta(0, "id"), ToolCallDelta(0, "other")), "冲突"),
        ((ToolCallDelta(0, name="lookup"), ToolCallDelta(0, name="other")), "冲突"),
        ((ToolCallDelta(0, arguments="{}"), StreamEnd(MODEL, "tool_calls")), "id"),
        ((ToolCallDelta(0, "id", "lookup"), StreamEnd(MODEL, "tool_calls")), "参数"),
        (
            (ToolCallDelta(0, "id", "lookup", ""), StreamEnd(MODEL, "tool_calls")),
            "参数",
        ),
        (
            (
                ToolCallDelta(0, "id", "lookup", "{}"),
                ToolCallDelta(1, "id", "lookup", "{}"),
                StreamEnd(MODEL, "tool_calls"),
            ),
            "ID 重复",
        ),
        ((StreamEnd(MODEL, "tool_calls"),), "缺少工具"),
        (
            (ToolCallDelta(0, "id", "lookup", "{}"), StreamEnd(MODEL, "stop")),
            "不应包含工具调用",
        ),
    ],
)
def test_aggregator_rejects_invalid_events(
    events: tuple[StreamEvent, ...], match: str
) -> None:
    aggregate = StreamAggregator()
    with pytest.raises(ValueError, match=match):
        for event in events:
            aggregate.feed(event)
        _ = aggregate.build()
