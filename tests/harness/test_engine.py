import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.harness import HarnessEngine, HarnessResult
from lunia.llm import LLMManager, LLMRequest, LLMResponse, Message, Usage
from lunia.llm.models import TextPart, ToolCall, ToolDefinition
from lunia.tools.executor import ToolExecutor
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry

DEFINITION = ToolDefinition("lookup", "Test lookup", {})
QUESTION = Message("user", (TextPart("Look it up"),))
FINAL = Message("assistant", (TextPart("Finished"),))
USAGE = Usage(4, 2, 6)


@pytest.fixture
def model() -> Mock:
    return Mock(spec=LLMManager)


def tool_response(*calls: ToolCall, usage: Usage | None = USAGE) -> LLMResponse:
    return LLMResponse(
        Message("assistant", tool_calls=calls), "offline", usage, "tool_calls"
    )


@pytest.mark.parametrize(
    "batch_sizes", [(), (1,), (2,), (1, 2)], ids=["text", "one", "batch", "multi-step"]
)
def test_engine_replays_tools_in_order_and_returns_only_generated_messages(
    model: Mock, batch_sizes: tuple[int, ...]
) -> None:
    registry = ToolRegistry()
    executed: list[object] = []

    async def lookup(arguments: dict[str, object]) -> str:
        number = arguments["number"]
        assert number == len(executed) + 1
        await asyncio.sleep(0)
        executed.append(number)
        return f"result {number}"

    registry.register(Tool(DEFINITION, lookup))
    history = [Message("system", (TextPart("Use the tools if needed"),)), QUESTION]
    request = LLMRequest(
        "chat",
        history,
        max_tokens=64,
        tools=registry.definitions() if batch_sizes else (),
    )
    expected_requests: list[LLMRequest] = []
    expected_messages: list[Message] = []
    responses: list[LLMResponse] = []
    first = 1
    for size in batch_sizes:
        expected_requests.append(
            replace(request, messages=[*history, *expected_messages])
        )
        calls = tuple(
            ToolCall(f"call_{number}", "lookup", f'{{"number": {number}}}')
            for number in range(first, first + size)
        )
        response = tool_response(*calls)
        responses.append(response)
        expected_messages.append(response.message)
        expected_messages.extend(
            Message("tool", (TextPart(f"result {number}"),), tool_call_id=call.id)
            for number, call in enumerate(calls, first)
        )
        first += size

    final_response = LLMResponse(FINAL, "offline", USAGE, "stop")
    expected_requests.append(replace(request, messages=[*history, *expected_messages]))
    expected_messages.append(FINAL)
    responses.append(final_response)
    actual_requests: list[LLMRequest] = []

    async def complete(current: LLMRequest) -> LLMResponse:
        assert current.messages is not history
        actual_requests.append(replace(current, messages=current.messages.copy()))
        return responses[len(actual_requests) - 1]

    model.complete.side_effect = complete
    engine = HarnessEngine(model, ToolExecutor(registry), max_steps=len(responses))
    result = asyncio.run(engine.run(request))

    assert request.messages is history
    assert history == [
        Message("system", (TextPart("Use the tools if needed"),)),
        QUESTION,
    ]
    assert actual_requests == expected_requests
    assert executed == list(range(1, first))
    steps = len(responses)
    assert result == HarnessResult(
        final_response, tuple(expected_messages), Usage(4 * steps, 2 * steps, 6 * steps)
    )


@pytest.mark.parametrize(
    "authorized", [True, False], ids=["handler-error", "unauthorized"]
)
def test_engine_replays_tool_failure_and_model_finishes(
    model: Mock, authorized: bool
) -> None:
    registry = ToolRegistry()
    handler = AsyncMock(side_effect=RuntimeError("private details"))
    registry.register(Tool(DEFINITION, handler))
    calls = tool_response(ToolCall("call_failure", "lookup", "{}"))
    final = LLMResponse(FINAL, "offline", finish_reason="stop")
    model.complete.side_effect = [calls, final]

    request = LLMRequest(
        "chat", [QUESTION], tools=registry.definitions() if authorized else ()
    )
    result = asyncio.run(HarnessEngine(model, ToolExecutor(registry)).run(request))

    text = "工具执行失败" if authorized else "工具未授权"
    feedback = Message("tool", (TextPart(text),), tool_call_id="call_failure")
    model.complete.assert_awaited_with(
        replace(request, messages=[QUESTION, calls.message, feedback])
    )
    assert result.messages == (calls.message, feedback, FINAL)
    assert result.response is final
    if authorized:
        handler.assert_awaited_once_with({})
    else:
        handler.assert_not_called()


@pytest.mark.parametrize("max_steps", [1, 2])
def test_engine_skips_tool_batch_at_model_step_limit(
    model: Mock, max_steps: int
) -> None:
    registry = ToolRegistry()
    handler = AsyncMock(return_value="result")
    registry.register(Tool(DEFINITION, handler))
    model.complete.side_effect = [
        tool_response(ToolCall("first", "lookup", '{"number": 1}')),
        tool_response(ToolCall("second", "lookup", '{"number": 2}')),
    ]
    request = LLMRequest("chat", [QUESTION], tools=registry.definitions())

    with pytest.raises(RuntimeError, match="最大执行步数"):
        asyncio.run(
            HarnessEngine(model, ToolExecutor(registry), max_steps).run(request)
        )

    assert model.complete.await_count == max_steps
    if max_steps == 1:
        handler.assert_not_called()
    else:
        handler.assert_awaited_once_with({"number": 1})
    assert request.messages == [QUESTION]


@pytest.mark.parametrize("missing_step", [0, 1, 2])
def test_engine_usage_is_none_if_any_step_omits_it(
    model: Mock, missing_step: int
) -> None:
    registry = ToolRegistry()
    registry.register(Tool(DEFINITION, AsyncMock(return_value="result")))
    responses = [
        tool_response(ToolCall("first", "lookup", "{}")),
        tool_response(ToolCall("second", "lookup", "{}")),
        LLMResponse(FINAL, "offline", USAGE, "stop"),
    ]
    responses[missing_step] = replace(responses[missing_step], usage=None)
    model.complete.side_effect = responses

    request = LLMRequest("chat", [QUESTION], tools=registry.definitions())
    result = asyncio.run(HarnessEngine(model, ToolExecutor(registry)).run(request))

    assert result.usage is None
    assert result.response is responses[-1]


@pytest.mark.parametrize(
    "reason", ["length", "content_filter", "provider_blocked", None]
)
def test_engine_rejects_abnormal_finish_reason(model: Mock, reason: str | None) -> None:
    model.complete.return_value = LLMResponse(
        Message("assistant"), "offline", finish_reason=reason
    )
    executor = Mock(spec=ToolExecutor)

    with pytest.raises(ValueError, match="异常结束") as error:
        asyncio.run(HarnessEngine(model, executor).run(LLMRequest("chat", [QUESTION])))

    assert repr(reason) in str(error.value)
    model.complete.assert_awaited_once()
    executor.execute.assert_not_called()
