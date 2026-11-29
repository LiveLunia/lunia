import asyncio
from unittest.mock import Mock, call

import pytest

from lunia.harness.conversation import ConvService
from lunia.harness.engine import HarnessEngine
from lunia.harness.session import SessionKey, SessionStore
from lunia.llm import LLMManager, LLMRequest, LLMResponse, Message
from lunia.llm.models import ImagePart, TextPart

KEY = SessionKey("main", "private", "42")
SYSTEM_PROMPT = "You are Lunia."
SYSTEM = Message(role="system", content=(TextPart(SYSTEM_PROMPT),))


@pytest.fixture
def model() -> Mock:
    return Mock(spec=LLMManager)


def test_chat_sends_history_without_storing_system_prompt(model: Mock) -> None:
    store = SessionStore()
    harness = ConvService(HarnessEngine(model), store, SYSTEM_PROMPT)
    first_assistant = Message(
        role="assistant", content=(TextPart("Hello"), TextPart("!"))
    )
    second_assistant = Message(role="assistant", content=(TextPart("Of course."),))
    first_response = LLMResponse(message=first_assistant, model="offline")
    second_response = LLMResponse(message=second_assistant, model="offline")
    model.complete.side_effect = [first_response, second_response]
    first_user = Message(
        role="user", content=(ImagePart("res_offline"), TextPart("What is this?"))
    )
    second_user = Message(role="user", content=(TextPart("Remember me?"),))

    async def scenario() -> None:
        assert await harness.chat(KEY, first_user) is first_response
        assert await harness.chat(KEY, second_user, model="other") is second_response

    asyncio.run(scenario())

    assert model.complete.await_args_list == [
        call(LLMRequest(model="chat", messages=[SYSTEM, first_user])),
        call(
            LLMRequest(
                model="other",
                messages=[SYSTEM, first_user, first_assistant, second_user],
            )
        ),
    ]
    history = store.get_or_create(KEY).messages
    assert history == [
        first_user,
        first_assistant,
        second_user,
        second_assistant,
    ]
    assert history[0] is first_user
    assert history[1] is first_response.message
    assert history[3] is second_response.message


@pytest.mark.parametrize("max_turns", [0, -1])
def test_max_turns_must_be_positive(model: Mock, max_turns: int) -> None:
    with pytest.raises(ValueError, match="max_turns must be positive"):
        ConvService(
            HarnessEngine(model), SessionStore(), SYSTEM_PROMPT, max_turns=max_turns
        )


@pytest.mark.parametrize("value", [True, False, 1.5, "2", None])
def test_max_turns_rejects_non_integers(model: Mock, value) -> None:
    with pytest.raises(TypeError, match="max_turns"):
        ConvService(HarnessEngine(model), SessionStore(), SYSTEM_PROMPT, value)


def test_chat_trims_whole_turns_and_uses_trimmed_history(model: Mock) -> None:
    store = SessionStore()
    harness = ConvService(HarnessEngine(model), store, SYSTEM_PROMPT, 2)
    model.complete.side_effect = [
        LLMResponse(
            message=Message(role="assistant", content=(TextPart(f"reply {number}"),)),
            model="offline",
        )
        for number in range(1, 5)
    ]

    async def scenario() -> None:
        for number in range(1, 5):
            message = Message(role="user", content=(TextPart(f"turn {number}"),))
            await harness.chat(KEY, message)

    asyncio.run(scenario())

    assert model.complete.await_args_list[2].args[0].messages == [
        SYSTEM,
        Message(role="user", content=(TextPart("turn 1"),)),
        Message(role="assistant", content=(TextPart("reply 1"),)),
        Message(role="user", content=(TextPart("turn 2"),)),
        Message(role="assistant", content=(TextPart("reply 2"),)),
        Message(role="user", content=(TextPart("turn 3"),)),
    ]
    assert model.complete.await_args_list[3].args[0].messages == [
        SYSTEM,
        Message(role="user", content=(TextPart("turn 2"),)),
        Message(role="assistant", content=(TextPart("reply 2"),)),
        Message(role="user", content=(TextPart("turn 3"),)),
        Message(role="assistant", content=(TextPart("reply 3"),)),
        Message(role="user", content=(TextPart("turn 4"),)),
    ]
    assert store.get_or_create(KEY).messages == [
        Message(role="user", content=(TextPart("turn 3"),)),
        Message(role="assistant", content=(TextPart("reply 3"),)),
        Message(role="user", content=(TextPart("turn 4"),)),
        Message(role="assistant", content=(TextPart("reply 4"),)),
    ]


@pytest.mark.parametrize("cancel", [False, True], ids=["error", "cancelled"])
def test_interrupted_model_call_leaves_history_and_lock_intact(
    model: Mock, cancel: bool
) -> None:
    async def scenario() -> None:
        store = SessionStore()
        harness = ConvService(HarnessEngine(model), store, SYSTEM_PROMPT)
        response = LLMResponse(
            message=Message(role="assistant", content=(TextPart("reply"),)),
            model="offline",
        )
        model.complete.return_value = response
        await harness.chat(KEY, Message("user", (TextPart("first turn"),)))
        session = store.get_or_create(KEY)
        history = session.messages.copy()
        generating = asyncio.Event()
        interrupted = Message("user", (TextPart("interrupted turn"),))
        retry = Message("user", (TextPart("retry"),))

        async def interrupt(_request: LLMRequest) -> LLMResponse:
            if not cancel:
                raise RuntimeError("model unavailable")
            generating.set()
            await asyncio.Future()
            raise AssertionError("the model call should have been cancelled")

        model.complete.side_effect = interrupt
        async with asyncio.timeout(5):
            if cancel:
                task = asyncio.create_task(harness.chat(KEY, interrupted))
                await generating.wait()
                assert session.lock.locked()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(RuntimeError, match="model unavailable"):
                    await harness.chat(KEY, interrupted)

            assert session.messages == history
            assert not session.lock.locked()
            model.complete.side_effect = None
            assert await harness.chat(KEY, retry) is response

        model.complete.assert_awaited_with(
            LLMRequest(model="chat", messages=[SYSTEM, *history, retry])
        )
        assert session.messages == [
            *history,
            retry,
            response.message,
        ]

    asyncio.run(scenario())


def test_concurrent_requests_to_same_session_run_in_order(model: Mock) -> None:
    async def scenario() -> None:
        harness = ConvService(HarnessEngine(model), SessionStore(), SYSTEM_PROMPT)
        first_generating = asyncio.Event()
        second_started = asyncio.Event()
        release_first = asyncio.Event()
        first_user = Message(role="user", content=(TextPart("first"),))
        second_user = Message(role="user", content=(TextPart("second"),))
        first_response = LLMResponse(
            message=Message(role="assistant", content=(TextPart("first reply"),)),
            model="offline",
        )
        second_response = LLMResponse(
            message=Message(role="assistant", content=(TextPart("second reply"),)),
            model="offline",
        )

        async def complete(request: LLMRequest) -> LLMResponse:
            if request.messages[-1] == first_user:
                first_generating.set()
                await release_first.wait()
                return first_response
            return second_response

        async def chat_second() -> LLMResponse:
            second_started.set()
            return await harness.chat(KEY, second_user)

        model.complete.side_effect = complete
        async with asyncio.timeout(5):
            first = asyncio.create_task(harness.chat(KEY, first_user))
            await first_generating.wait()
            second = asyncio.create_task(chat_second())
            await second_started.wait()
            model.complete.assert_awaited_once()
            assert not second.done()
            release_first.set()
            assert await asyncio.gather(first, second) == [
                first_response,
                second_response,
            ]

        model.complete.assert_awaited_with(
            LLMRequest(
                model="chat",
                messages=[
                    SYSTEM,
                    first_user,
                    first_response.message,
                    second_user,
                ],
            )
        )

    asyncio.run(scenario())


def test_different_sessions_can_call_model_concurrently(
    model: Mock,
) -> None:
    async def scenario() -> None:
        harness = ConvService(HarnessEngine(model), SessionStore(), SYSTEM_PROMPT)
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
            return LLMResponse(
                message=Message(role="assistant", content=(TextPart("reply"),)),
                model="offline",
            )

        model.complete.side_effect = complete
        async with asyncio.timeout(5):
            first = asyncio.create_task(harness.chat(KEY, first_user))
            await first_generating.wait()
            second = asyncio.create_task(harness.chat(other_key, second_user))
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
