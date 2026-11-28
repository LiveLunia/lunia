import asyncio
from unittest.mock import Mock, call

import pytest

from lunia.harness.conversation import ConversationHarness
from lunia.harness.engine import HarnessEngine
from lunia.harness.session import SessionKey, SessionStore
from lunia.llm import LLMManager, LLMRequest, LLMResponse, Message

KEY = SessionKey("main", "private", "42")
SYSTEM = Message(role="system", content="You are Lunia.")


@pytest.fixture
def model() -> Mock:
    return Mock(spec=LLMManager)


def test_chat_sends_history_without_storing_system_prompt(model: Mock) -> None:
    store = SessionStore()
    harness = ConversationHarness(HarnessEngine(model), store, SYSTEM.content)
    first_response = LLMResponse(content="Hello!", model="offline")
    second_response = LLMResponse(content="Of course.", model="offline")
    model.complete.side_effect = [first_response, second_response]
    first_user = Message(role="user", content="Hello")
    first_assistant = Message(role="assistant", content=first_response.content)
    second_user = Message(role="user", content="Remember me?")

    async def scenario() -> None:
        assert await harness.chat(KEY, first_user.content) is first_response
        assert (
            await harness.chat(KEY, second_user.content, model="other")
            is second_response
        )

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
    assert store.get_or_create(KEY).messages == [
        first_user,
        first_assistant,
        second_user,
        Message(role="assistant", content=second_response.content),
    ]


@pytest.mark.parametrize("max_turns", [0, -1])
def test_max_turns_must_be_positive(model: Mock, max_turns: int) -> None:
    with pytest.raises(ValueError, match="max_turns must be positive"):
        ConversationHarness(
            HarnessEngine(model), SessionStore(), SYSTEM.content, max_turns=max_turns
        )


@pytest.mark.parametrize("value", [True, False, 1.5, "2", None])
def test_max_turns_rejects_non_integers(model: Mock, value) -> None:
    with pytest.raises(TypeError, match="max_turns"):
        ConversationHarness(HarnessEngine(model), SessionStore(), SYSTEM.content, value)


def test_chat_trims_whole_turns_and_uses_trimmed_history(model: Mock) -> None:
    store = SessionStore()
    harness = ConversationHarness(HarnessEngine(model), store, SYSTEM.content, 2)
    model.complete.side_effect = [
        LLMResponse(content=f"reply {number}", model="offline")
        for number in range(1, 5)
    ]

    async def scenario() -> None:
        for number in range(1, 5):
            await harness.chat(KEY, f"turn {number}")

    asyncio.run(scenario())

    assert model.complete.await_args_list[2].args[0].messages == [
        SYSTEM,
        Message(role="user", content="turn 1"),
        Message(role="assistant", content="reply 1"),
        Message(role="user", content="turn 2"),
        Message(role="assistant", content="reply 2"),
        Message(role="user", content="turn 3"),
    ]
    assert model.complete.await_args_list[3].args[0].messages == [
        SYSTEM,
        Message(role="user", content="turn 2"),
        Message(role="assistant", content="reply 2"),
        Message(role="user", content="turn 3"),
        Message(role="assistant", content="reply 3"),
        Message(role="user", content="turn 4"),
    ]
    assert store.get_or_create(KEY).messages == [
        Message(role="user", content="turn 3"),
        Message(role="assistant", content="reply 3"),
        Message(role="user", content="turn 4"),
        Message(role="assistant", content="reply 4"),
    ]


@pytest.mark.parametrize("cancel", [False, True], ids=["error", "cancelled"])
def test_interrupted_model_call_leaves_history_and_lock_intact(
    model: Mock, cancel: bool
) -> None:
    async def scenario() -> None:
        store = SessionStore()
        harness = ConversationHarness(HarnessEngine(model), store, SYSTEM.content)
        response = LLMResponse(content="reply", model="offline")
        model.complete.return_value = response
        await harness.chat(KEY, "first turn")
        session = store.get_or_create(KEY)
        history = session.messages.copy()
        generating = asyncio.Event()

        async def interrupt(_request: LLMRequest) -> LLMResponse:
            if not cancel:
                raise RuntimeError("model unavailable")
            generating.set()
            await asyncio.Future()
            raise AssertionError("the model call should have been cancelled")

        model.complete.side_effect = interrupt
        async with asyncio.timeout(5):
            if cancel:
                task = asyncio.create_task(harness.chat(KEY, "interrupted turn"))
                await generating.wait()
                assert session.lock.locked()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(RuntimeError, match="model unavailable"):
                    await harness.chat(KEY, "interrupted turn")

            assert session.messages == history
            assert not session.lock.locked()
            model.complete.side_effect = None
            assert await harness.chat(KEY, "retry") is response

        retry = Message(role="user", content="retry")
        model.complete.assert_awaited_with(
            LLMRequest(model="chat", messages=[SYSTEM, *history, retry])
        )
        assert session.messages == [
            *history,
            retry,
            Message(role="assistant", content=response.content),
        ]

    asyncio.run(scenario())


def test_concurrent_requests_to_same_session_run_in_order(model: Mock) -> None:
    async def scenario() -> None:
        harness = ConversationHarness(
            HarnessEngine(model), SessionStore(), SYSTEM.content
        )
        first_generating = asyncio.Event()
        second_started = asyncio.Event()
        release_first = asyncio.Event()
        first_user = Message(role="user", content="first")
        second_user = Message(role="user", content="second")
        first_response = LLMResponse(content="first reply", model="offline")
        second_response = LLMResponse(content="second reply", model="offline")

        async def complete(request: LLMRequest) -> LLMResponse:
            if request.messages[-1] == first_user:
                first_generating.set()
                await release_first.wait()
                return first_response
            return second_response

        async def chat_second() -> LLMResponse:
            second_started.set()
            return await harness.chat(KEY, second_user.content)

        model.complete.side_effect = complete
        async with asyncio.timeout(5):
            first = asyncio.create_task(harness.chat(KEY, first_user.content))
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
                    Message(role="assistant", content=first_response.content),
                    second_user,
                ],
            )
        )

    asyncio.run(scenario())


def test_different_sessions_can_call_model_concurrently(
    model: Mock,
) -> None:
    async def scenario() -> None:
        harness = ConversationHarness(
            HarnessEngine(model), SessionStore(), SYSTEM.content
        )
        other_key = SessionKey("main", "private", "43")
        first_generating = asyncio.Event()
        second_generating = asyncio.Event()
        release_model = asyncio.Event()
        first_user = Message(role="user", content="first session")
        second_user = Message(role="user", content="second session")

        async def complete(request: LLMRequest) -> LLMResponse:
            entered = (
                first_generating
                if request.messages[-1] == first_user
                else second_generating
            )
            entered.set()
            await release_model.wait()
            return LLMResponse(content="reply", model="offline")

        model.complete.side_effect = complete
        async with asyncio.timeout(5):
            first = asyncio.create_task(harness.chat(KEY, first_user.content))
            await first_generating.wait()
            second = asyncio.create_task(harness.chat(other_key, second_user.content))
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
