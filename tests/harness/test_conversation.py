import asyncio
from collections.abc import AsyncGenerator
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, call

import pytest

from lunia.harness import (
    ConvService,
    HarnessEngine,
    HarnessResult,
    SessionKey,
    SessionStore,
    Turn,
)
from lunia.harness.models import PromptInjection
from lunia.llm import LLMManager, LLMRequest, LLMResponse, Message
from lunia.llm.models import (
    ImagePart,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallDelta,
    ToolDefinition,
    parts_to_text,
)
from lunia.tools.executor import ToolExecutor
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry

KEY = SessionKey("main", "private", "42")
SYSTEM_PROMPT = "You are Lunia."
SYSTEM = Message(role="system", content=(TextPart(SYSTEM_PROMPT),))
INJECTIONS = (PromptInjection(SYSTEM_PROMPT),)
LOOKUP = ToolDefinition("lookup", "Test lookup", {})


@pytest.fixture
def model() -> Mock:
    return Mock(spec=LLMManager)


@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


@pytest.fixture
def engine(model: Mock, registry: ToolRegistry) -> HarnessEngine:
    return HarnessEngine(model, ToolExecutor(registry))


def text_response(message: Message) -> LLMResponse:
    return LLMResponse(message, "offline", finish_reason="stop")


def test_generate_uses_only_supplied_context(
    model: Mock, engine: HarnessEngine
) -> None:
    store = Mock(spec_set=SessionStore)
    harness = ConvService(engine, store)
    context = Message("assistant", (TextPart("Prior reply"),))
    messages = [context]
    hint = Message("user", (TextPart("Continue"),))
    reply = Message("assistant", (TextPart("Next"),))
    response = text_response(reply)
    model.complete.return_value = response

    result = asyncio.run(
        harness.generate(
            messages,
            model="other",
            tools=(LOOKUP,),
            injections=(PromptInjection("Continue", role="user", position=0),),
        )
    )

    model.complete.assert_awaited_once_with(
        LLMRequest("other", [context, hint], tools=(LOOKUP,))
    )
    assert result == HarnessResult(response, (reply,))
    assert messages == [context]
    assert store.mock_calls == []


@pytest.mark.parametrize("inject_next_turn", [False, True])
def test_chat_sends_ordered_injections_without_storing_them(
    model: Mock, engine: HarnessEngine, inject_next_turn: bool
) -> None:
    store = SessionStore()
    harness = ConvService(engine, store)
    first_injections = (*INJECTIONS, PromptInjection("Answer concisely."))
    first_system = Message(
        "system", (TextPart(f"{SYSTEM_PROMPT}\n\nAnswer concisely."),)
    )
    next_injections = (
        (PromptInjection("Answer in Chinese.", position=1),) if inject_next_turn else ()
    )
    next_system = (
        [Message("system", (TextPart("Answer in Chinese."),))]
        if inject_next_turn
        else []
    )
    first_assistant = Message(
        role="assistant", content=(TextPart("Hello"), TextPart("!"))
    )
    second_assistant = Message(role="assistant", content=(TextPart("Of course."),))
    first_response = text_response(first_assistant)
    second_response = text_response(second_assistant)
    model.complete.side_effect = [first_response, second_response]
    first_user = Message(
        role="user", content=(ImagePart("res_offline"), TextPart("What is this?"))
    )
    second_user = Message(role="user", content=(TextPart("Remember me?"),))

    async def scenario() -> None:
        assert await harness.chat(
            KEY, first_user, injections=first_injections
        ) == HarnessResult(first_response, (first_assistant,))
        assert await harness.chat(
            KEY, second_user, model="other", injections=next_injections
        ) == HarnessResult(second_response, (second_assistant,))

    asyncio.run(scenario())

    assert model.complete.await_args_list == [
        call(LLMRequest(model="chat", messages=[first_system, first_user])),
        call(
            LLMRequest(
                model="other",
                messages=[first_user, first_assistant, *next_system, second_user],
            )
        ),
    ]
    turns = store.get_or_create(KEY).turns
    assert turns == [
        Turn((first_user, first_assistant)),
        Turn((second_user, second_assistant)),
    ]


@pytest.mark.parametrize("max_turns", [0, -1])
def test_max_turns_must_be_positive(engine: HarnessEngine, max_turns: int) -> None:
    with pytest.raises(ValueError, match="max_turns must be positive"):
        ConvService(engine, SessionStore(), max_turns=max_turns)


@pytest.mark.parametrize("value", [True, False, 1.5, "2", None])
def test_max_turns_rejects_non_integers(engine: HarnessEngine, value) -> None:
    with pytest.raises(TypeError, match="max_turns"):
        ConvService(engine, SessionStore(), value)


def test_chat_rejects_non_user_message_before_running_model(
    model: Mock, engine: HarnessEngine
) -> None:
    store = SessionStore()
    harness = ConvService(engine, store)
    assistant = Message("assistant", (TextPart("Not a user input"),))
    model.complete.return_value = text_response(assistant)

    with pytest.raises(ValueError, match="Expected a user message"):
        asyncio.run(harness.chat(KEY, assistant, injections=INJECTIONS))

    model.complete.assert_not_awaited()
    session = store.get_or_create(KEY)
    assert session.turns == []
    assert not session.lock.locked()


def test_chat_rejects_invalid_injection_without_changing_history(
    model: Mock, engine: HarnessEngine
) -> None:
    store = SessionStore()
    session = store.get_or_create(KEY)
    original = Turn(
        (
            Message("user", (TextPart("Previous question"),)),
            Message("assistant", (TextPart("Previous answer"),)),
        )
    )
    session.turns.append(original)
    harness = ConvService(engine, store)
    question = Message("user", (TextPart("Next question"),))

    with pytest.raises(ValueError, match="Invalid injection position"):
        asyncio.run(
            harness.chat(
                KEY,
                question,
                injections=(*INJECTIONS, PromptInjection("Extra", position=-1)),
            )
        )

    model.complete.assert_not_awaited()
    assert session.turns == [original]
    assert not session.lock.locked()


@pytest.mark.parametrize("stream", [False, True], ids=["complete", "stream"])
def test_chat_trims_whole_turns_and_uses_trimmed_history(
    model: Mock, engine: HarnessEngine, registry: ToolRegistry, stream: bool
) -> None:
    store = SessionStore()
    harness = ConvService(engine, store, max_turns=2)
    registry.register(Tool(LOOKUP, AsyncMock(return_value="tool result")))
    tools = registry.definitions()
    turns: list[Turn] = []
    responses: list[LLMResponse] = []
    for number in range(1, 5):
        user = Message("user", (TextPart(f"turn {number}"),))
        call_id = f"call_{number}"
        assistant = Message(
            "assistant", tool_calls=(ToolCall(call_id, "lookup", "{}"),)
        )
        tool = Message("tool", (TextPart("tool result"),), tool_call_id=call_id)
        reply = Message("assistant", (TextPart(f"reply {number}"),))
        turns.append(Turn((user, assistant, tool, reply)))
        responses.extend(
            (
                LLMResponse(assistant, "offline", finish_reason="tool_calls"),
                text_response(reply),
            )
        )
    requests: list[LLMRequest] = []

    def next_response(request: LLMRequest) -> LLMResponse:
        requests.append(replace(request, messages=request.messages.copy()))
        return responses[len(requests) - 1]

    async def stream_response(request: LLMRequest) -> AsyncGenerator[StreamEvent]:
        response = next_response(request)
        for index, tool_call in enumerate(response.message.tool_calls):
            yield ToolCallDelta(
                index, tool_call.id, tool_call.name, tool_call.arguments
            )
        if response.message.content:
            yield TextDelta(parts_to_text(response.message.content))
        assert response.finish_reason is not None
        yield StreamEnd(response.model, response.finish_reason, response.usage)

    model.complete.side_effect = next_response
    model.stream.side_effect = stream_response

    async def scenario() -> None:
        for turn in turns:
            result = await harness.chat(
                KEY, turn.messages[0], tools=tools, injections=INJECTIONS, stream=stream
            )
            assert result.messages == turn.messages[1:]

    asyncio.run(scenario())

    assert requests[4] == LLMRequest(
        "chat",
        [SYSTEM, *turns[0].messages, *turns[1].messages, turns[2].messages[0]],
        tools=tools,
    )
    assert requests[6:] == [
        LLMRequest(
            "chat",
            [SYSTEM, *turns[1].messages, *turns[2].messages, *messages],
            tools=tools,
        )
        for messages in (turns[3].messages[:1], turns[3].messages[:-1])
    ]
    assert store.get_or_create(KEY).turns == turns[-2:]


@pytest.mark.parametrize("cancel", [False, True], ids=["error", "cancelled"])
def test_interrupted_model_call_after_tool_execution_leaves_history_and_lock_intact(
    model: Mock, engine: HarnessEngine, registry: ToolRegistry, cancel: bool
) -> None:
    async def scenario() -> None:
        store = SessionStore()
        harness = ConvService(engine, store)
        handler = AsyncMock(return_value="tool result")
        registry.register(Tool(LOOKUP, handler))
        tools = registry.definitions()
        response = text_response(Message("assistant", (TextPart("reply"),)))
        model.complete.return_value = response
        await harness.chat(
            KEY, Message("user", (TextPart("first turn"),)), injections=INJECTIONS
        )
        session = store.get_or_create(KEY)
        history = session.turns.copy()
        history_messages = session.get_messages()
        generating = asyncio.Event()
        interrupted = Message("user", (TextPart("interrupted turn"),))
        retry = Message("user", (TextPart("retry"),))

        assistant = Message(
            "assistant", tool_calls=(ToolCall("call_1", "lookup", "{}"),)
        )
        tool = Message("tool", (TextPart("tool result"),), tool_call_id="call_1")

        async def interrupt(request: LLMRequest) -> LLMResponse:
            if request.messages[-1] is interrupted:
                return LLMResponse(assistant, "offline", finish_reason="tool_calls")
            assert request.messages == [
                SYSTEM,
                *history_messages,
                interrupted,
                assistant,
                tool,
            ]
            if not cancel:
                raise RuntimeError("model unavailable")
            generating.set()
            await asyncio.Future()
            raise AssertionError("the model call should have been cancelled")

        model.complete.side_effect = interrupt
        async with asyncio.timeout(5):
            if cancel:
                task = asyncio.create_task(
                    harness.chat(KEY, interrupted, tools=tools, injections=INJECTIONS)
                )
                await generating.wait()
                assert session.lock.locked()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(RuntimeError, match="model unavailable"):
                    await harness.chat(
                        KEY, interrupted, tools=tools, injections=INJECTIONS
                    )

            handler.assert_awaited_once_with({})
            assert session.turns == history
            assert not session.lock.locked()
            model.complete.side_effect = None
            assert (
                await harness.chat(KEY, retry, injections=INJECTIONS)
            ).response is response

        model.complete.assert_awaited_with(
            LLMRequest(model="chat", messages=[SYSTEM, *history_messages, retry])
        )
        assert session.turns == [*history, Turn((retry, response.message))]

    asyncio.run(scenario())


def test_same_session_holds_lock_through_tool_execution_and_turn_commit(
    model: Mock, engine: HarnessEngine, registry: ToolRegistry
) -> None:
    async def scenario() -> None:
        store = SessionStore()
        harness = ConvService(engine, store)
        tool_started = asyncio.Event()
        second_started = asyncio.Event()
        release_tool = asyncio.Event()
        first_user = Message(role="user", content=(TextPart("first"),))
        second_user = Message(role="user", content=(TextPart("second"),))
        first_response = text_response(Message("assistant", (TextPart("first reply"),)))
        second_response = text_response(
            Message("assistant", (TextPart("second reply"),))
        )
        assistant = Message(
            "assistant", tool_calls=(ToolCall("call_1", "lookup", "{}"),)
        )
        tool = Message("tool", (TextPart("tool result"),), tool_call_id="call_1")

        async def lookup(_arguments: dict[str, object]) -> str:
            tool_started.set()
            await release_tool.wait()
            return "tool result"

        registry.register(Tool(LOOKUP, lookup))

        async def complete(request: LLMRequest) -> LLMResponse:
            if request.messages[-1] == first_user:
                return LLMResponse(assistant, "offline", finish_reason="tool_calls")
            if request.messages[-1] == tool:
                return first_response
            return second_response

        async def chat_second() -> HarnessResult:
            second_started.set()
            return await harness.chat(KEY, second_user, injections=INJECTIONS)

        model.complete.side_effect = complete
        async with asyncio.timeout(5):
            first = asyncio.create_task(
                harness.chat(
                    KEY, first_user, tools=registry.definitions(), injections=INJECTIONS
                )
            )
            await tool_started.wait()
            second = asyncio.create_task(chat_second())
            await second_started.wait()
            model.complete.assert_awaited_once()
            assert not second.done()
            assert store.get_or_create(KEY).turns == []
            release_tool.set()
            assert [
                result.response for result in await asyncio.gather(first, second)
            ] == [
                first_response,
                second_response,
            ]

        model.complete.assert_awaited_with(
            LLMRequest(
                model="chat",
                messages=[
                    SYSTEM,
                    first_user,
                    assistant,
                    tool,
                    first_response.message,
                    second_user,
                ],
            )
        )

    asyncio.run(scenario())


def test_different_sessions_can_call_model_concurrently(
    model: Mock, engine: HarnessEngine
) -> None:
    async def scenario() -> None:
        harness = ConvService(engine, SessionStore())
        other_key = SessionKey("main", "private", "43")
        first_generating = asyncio.Event()
        second_generating = asyncio.Event()
        release_model = asyncio.Event()
        first_user = Message(role="user", content=(TextPart("first session"),))
        second_user = Message(role="user", content=(TextPart("second session"),))

        async def complete(request: LLMRequest) -> LLMResponse:
            entered = (
                first_generating
                if request.messages[-1] == first_user
                else second_generating
            )
            entered.set()
            await release_model.wait()
            return text_response(Message("assistant", (TextPart("reply"),)))

        model.complete.side_effect = complete
        async with asyncio.timeout(5):
            first = asyncio.create_task(
                harness.chat(KEY, first_user, injections=INJECTIONS)
            )
            await first_generating.wait()
            second = asyncio.create_task(
                harness.chat(other_key, second_user, injections=INJECTIONS)
            )
            await second_generating.wait()
            assert not first.done()
            assert not second.done()
            release_model.set()
            await asyncio.gather(first, second)

        assert model.complete.await_args_list == [
            call(LLMRequest(model="chat", messages=[SYSTEM, first_user])),
            call(LLMRequest(model="chat", messages=[SYSTEM, second_user])),
        ]

    asyncio.run(scenario())
