import asyncio
import logging
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from lunia.actor.actor import Actor
from lunia.actor.context import Context
from lunia.actor.state import ActorIdentity, ActorState, Focus
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.cache import ConversationCache, UserNameCache
from lunia.core.events.bus import EventBus
from lunia.core.events.consumer import AsyncConsumer
from lunia.core.events.dispatcher import EventDispatcher
from lunia.core.events.models import (
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    MessagePayload,
    PokeEvent,
    PokePayload,
    TextSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.providers import AdapterProviders, ConversationProvider, UserProvider
from lunia.harness import ConvService, HarnessResult
from lunia.harness.models import PromptInjection, StreamHandler
from lunia.llm.models import LLMResponse, Message, StreamEnd, TextDelta, TextPart
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver

IDENTITY = ActorIdentity("offline-actor", "小鸽子")
SYSTEM_PROMPT = "以小鸽子的身份说话。"
ADAPTER = "qq-offline"
PRIVATE = MessageEvent(
    platform="qq",
    account_id="1",
    conversation_type="private",
    conversation_id="7",
    conversation_name=None,
    actor_id="7",
    actor_name=None,
    actor_alias=None,
    timestamp=123,
    payload=MessagePayload("42", (TextSegment("你好"),)),
)
GROUP = replace(
    PRIVATE,
    conversation_type="group",
    conversation_id="10",
    payload=MessagePayload(
        "43",
        (TextSegment(" PiG"), ImageSegment(None, None), TextSegment("eOn ")),
    ),
)
REPLY = "<speech>Pigeon 收到</speech>"
ANSWER = Message("assistant", (TextPart(REPLY),))
RESULT = HarnessResult(LLMResponse(ANSWER, "offline", finish_reason="stop"), (ANSWER,))


async def stream_reply(
    _messages, *, on_event: StreamHandler, **kwargs
) -> HarnessResult:
    await on_event(TextDelta(REPLY))
    await on_event(StreamEnd("offline", "stop"))
    return RESULT


def fail_first(harness: Mock, detail: str) -> None:
    async def generate(*args, **kwargs):
        if harness.generate.await_count == 1:
            raise RuntimeError(detail)
        return await stream_reply(*args, **kwargs)

    harness.generate.side_effect = generate


@pytest.fixture
def history(tmp_path: Path) -> Iterator[HistoryStore]:
    store = HistoryStore(tmp_path / "history.db")
    asyncio.run(store.start())
    try:
        yield store
    finally:
        asyncio.run(store.close())


@pytest.fixture
def actor_stack(history: HistoryStore) -> tuple[Actor, Mock, Mock, Mock, Mock]:
    harness = Mock(spec=ConvService)
    actions = Mock(spec=ActionRouter)
    user = Mock(spec=UserProvider)
    conversation = Mock(spec=ConversationProvider)
    harness.generate.side_effect = stream_reply
    user.get_user_name.return_value = ("小明", None)
    conversation.get_conversation_name.return_value = "离线群"
    actor = Actor(
        IDENTITY,
        history=history,
        chat_model="configured-chat",
        system_prompt=SYSTEM_PROMPT,
        xmlite_prompt="离线行为协议",
        private_allowlist=("2", "7"),
        group_trigger="Pigeon",
        providers_by_adapter={
            ADAPTER: AdapterProviders(
                message=Mock(), user=user, conversation=conversation
            )
        },
        user_resolver=UserNameResolver(UserNameCache()),
        conversation_resolver=ConversationResolver(ConversationCache()),
        harness=harness,
        actions=actions,
    )
    return actor, harness, actions, user, conversation


async def run_turn(actor: Actor, envelope: EventEnvelope) -> None:
    actor.start()
    try:
        await actor.handle(envelope)
    finally:
        await actor.drain()


def test_actor_retains_activity_and_switches_focus_between_replies(
    actor_stack: tuple[Actor, Mock, Mock, Mock, Mock],
) -> None:
    actor, harness, actions, user, conversation = actor_stack
    assert actor.identity is IDENTITY
    assert actor._state == ActorState()
    private_state = ActorState("online", "chatting", Focus(ADAPTER, "private", "7"))
    group_state = ActorState("online", "chatting", Focus(ADAPTER, "group", "10"))

    async def generate(messages: list[Message], **kwargs) -> HarnessResult:
        assert actor._state == (
            private_state if "[私聊]" in messages[0].content[0].text else group_state
        )
        return await stream_reply(messages, **kwargs)

    harness.generate.side_effect = generate

    async def scenario() -> None:
        image_only = replace(
            PRIVATE, payload=MessagePayload("42", (ImageSegment("photo.jpg", None),))
        )
        await run_turn(actor, EventEnvelope(image_only, ADAPTER))
        assert actor._state == private_state
        await run_turn(actor, EventEnvelope(GROUP, ADAPTER))
        assert actor._state == group_state
        own_message = replace(
            GROUP,
            actor_id=GROUP.account_id,
            payload=MessagePayload("44", (TextSegment("Pigeon 收到"),)),
        )
        await run_turn(actor, EventEnvelope(own_message, ADAPTER))
        assert actor._state == group_state

    asyncio.run(scenario())
    assert harness.generate.await_count == 2
    harness.chat.assert_not_awaited()
    for request, text in zip(
        harness.generate.await_args_list,
        (
            "[QQ][私聊]\n\n小明:\n  · [图片]",
            "[QQ][群聊 | 离线群]\n\n小明:\n  ·  PiG[图片]eOn ",
        ),
        strict=True,
    ):
        (message,) = request.args[0]
        assert message.role == "user"
        assert message.content[0].text.endswith(text)
        assert request.kwargs["model"] == "configured-chat"
        assert request.kwargs["stream"] is True
        assert callable(request.kwargs["on_event"])
        assert request.kwargs["injections"] == (
            PromptInjection(SYSTEM_PROMPT, key="personality"),
            PromptInjection("离线行为协议", key="xmlite"),
        )
    assert actions.execute.await_args_list == [
        call(SendMessage(ADAPTER, "private", "7", "Pigeon 收到")),
        call(SendMessage(ADAPTER, "group", "10", "Pigeon 收到")),
    ]
    assert user.get_user_name.await_args_list == [
        call(conversation_type="private", conversation_id="7", user_id="7"),
        call(conversation_type="group", conversation_id="10", user_id="7"),
        call(conversation_type="group", conversation_id="10", user_id="1"),
    ]
    conversation.get_conversation_name.assert_awaited_once_with(
        conversation_type="group", conversation_id="10"
    )
    actor.stop()
    assert actor._state == ActorState()


@pytest.mark.parametrize(
    "envelope",
    [
        pytest.param(
            EventEnvelope(
                replace(PRIVATE, conversation_id="99", actor_id="99"), ADAPTER
            ),
            id="private-outside-allowlist",
        ),
        pytest.param(
            EventEnvelope(
                replace(GROUP, payload=MessagePayload("43", (TextSegment("Lunia"),))),
                ADAPTER,
            ),
            id="group-without-configured-keyword",
        ),
        pytest.param(
            EventEnvelope(
                replace(
                    GROUP,
                    payload=MessagePayload("43", (ImageSegment("Pigeon.png", None),)),
                ),
                ADAPTER,
            ),
            id="keyword-in-image-filename",
        ),
        pytest.param(EventEnvelope(PRIVATE), id="missing-adapter"),
        pytest.param(
            EventEnvelope(replace(GROUP, actor_id=GROUP.account_id), ADAPTER),
            id="own-group-message",
        ),
        pytest.param(
            EventEnvelope(replace(PRIVATE, payload=MessagePayload("42", ())), ADAPTER),
            id="empty-message",
        ),
        pytest.param(
            EventEnvelope(
                replace(
                    PRIVATE, payload=MessagePayload("42", (TextSegment("  \t\n"),))
                ),
                ADAPTER,
            ),
            id="whitespace-only",
        ),
    ],
)
def test_actor_filters_before_starting_a_turn(
    actor_stack: tuple[Actor, Mock, Mock, Mock, Mock],
    envelope: EventEnvelope,
    history: HistoryStore,
) -> None:
    actor, harness, actions, _, _ = actor_stack

    asyncio.run(run_turn(actor, envelope))

    event = envelope.event
    if envelope.adapter_id:
        event = replace(
            event,
            actor_name="小明",
            conversation_name="离线群" if event.conversation_type == "group" else None,
        )
    assert asyncio.run(history.recent()) == [replace(envelope, event=event)]
    harness.generate.assert_not_awaited()
    actions.execute.assert_not_awaited()


def test_consumer_logs_duplicate_and_processes_next_message(
    actor_stack: tuple[Actor, Mock, Mock, Mock, Mock],
    history: HistoryStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    actor, harness, actions, _, _ = actor_stack
    duplicate = EventEnvelope(PRIVATE, ADAPTER)
    following = EventEnvelope(GROUP, ADAPTER)

    async def scenario() -> None:
        await history.append(duplicate)
        actor.start()
        consumer = AsyncConsumer(actor.handle)
        consumer.start()
        consumer.receive(duplicate)
        consumer.receive(following)
        await asyncio.wait_for(consumer.stop(), timeout=2)
        await actor.drain()
        assert await history.get(duplicate.event_id) == duplicate
        assert await history.get(following.event_id) is not None

    asyncio.run(scenario())
    (failure,) = [
        record
        for record in caplog.records
        if record.name == "lunia.core.events.consumer"
        and record.levelno >= logging.ERROR
    ]
    assert failure.exc_info and isinstance(failure.exc_info[1], sqlite3.IntegrityError)
    harness.generate.assert_awaited_once()
    actions.execute.assert_awaited_once_with(
        SendMessage(ADAPTER, "group", "10", "Pigeon 收到")
    )


@pytest.mark.parametrize("conversation", [PRIVATE, GROUP], ids=["private", "group"])
@pytest.mark.parametrize(
    ("actor_id", "target_id", "should_reply"),
    [
        pytest.param("2", "1", True, id="incoming"),
        pytest.param("1", "1", False, id="own"),
        pytest.param("2", "3", False, id="other-target"),
    ],
)
def test_actor_only_replies_to_others_poking_its_account(
    actor_stack: tuple[Actor, Mock, Mock, Mock, Mock],
    conversation: MessageEvent,
    actor_id: str,
    target_id: str,
    should_reply: bool,
) -> None:
    actor, harness, actions, _, _ = actor_stack
    event = PokeEvent(
        platform=conversation.platform,
        account_id=conversation.account_id,
        conversation_type=conversation.conversation_type,
        conversation_id=conversation.conversation_id,
        conversation_name=None,
        actor_id=actor_id,
        actor_name=None,
        actor_alias=None,
        timestamp=123,
        payload=PokePayload(target_id, None, None, "戳了戳", ""),
    )

    asyncio.run(run_turn(actor, EventEnvelope(event, ADAPTER)))

    if should_reply:
        harness.generate.assert_awaited_once()
        assert "小明戳了戳你" in harness.generate.await_args.args[0][0].content[0].text
        actions.execute.assert_awaited_once_with(
            SendMessage(
                ADAPTER,
                conversation.conversation_type,
                conversation.conversation_id,
                "Pigeon 收到",
            )
        )
    else:
        harness.generate.assert_not_awaited()
        actions.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("failure", "expected_log", "attempted_actions"),
    [
        (
            "model",
            "Actor 行为执行失败 event_type=chat.message error_type=RuntimeError",
            1,
        ),
        ("rejected", "Actor 行动被拒绝 event_type=chat.message", 2),
        (
            "action",
            "Actor 行为执行失败 event_type=chat.message error_type=RuntimeError",
            2,
        ),
    ],
)
@pytest.mark.parametrize("debug", [False, True])
def test_actor_logs_failures_and_handles_the_next_message(
    actor_stack: tuple[Actor, Mock, Mock, Mock, Mock],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    expected_log: str,
    attempted_actions: int,
    debug: bool,
) -> None:
    monkeypatch.setenv("LUNIA_DEBUG", "1" if debug else "0")
    actor, harness, actions, _, _ = actor_stack
    private_detail = "上游响应中的私有正文"
    if failure == "model":
        fail_first(harness, private_detail)
    elif failure == "rejected":
        actions.execute.side_effect = [ActionRejectedError(private_detail), None]
    else:
        actions.execute.side_effect = [RuntimeError(private_detail), None]

    async def scenario() -> None:
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        assert actor._state == ActorState(
            "online", "chatting", Focus(ADAPTER, "private", "7")
        )
        await run_turn(actor, EventEnvelope(GROUP, ADAPTER))

    asyncio.run(scenario())

    (record,) = [
        record
        for record in caplog.records
        if record.name == "lunia.actor.actor" and record.levelno >= logging.ERROR
    ]
    assert record.getMessage().splitlines()[0] == expected_log
    assert bool(record.exc_info) is debug
    assert (private_detail in logging.Formatter().format(record)) is debug
    assert harness.generate.await_count == 2
    assert actions.execute.await_count == attempted_actions
    actions.execute.assert_awaited_with(
        SendMessage(ADAPTER, "group", "10", "Pigeon 收到")
    )
    assert actor._state == ActorState(
        "online", "chatting", Focus(ADAPTER, "group", "10")
    )


def feedback(message_id: str, text: str) -> SendMessageResult:
    event = replace(
        PRIVATE,
        actor_id=PRIVATE.account_id,
        payload=MessagePayload(message_id, (TextSegment(text),)),
    )
    return SendMessageResult(message_id, EventEnvelope(event, ADAPTER))


async def run_feedback_turn(actor, actions, envelope, replies):
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    dispatcher.subscribe("chat.message", consumer.receive)
    results = iter(replies)

    async def send(action):
        result = next(results)
        if isinstance(result, Exception):
            raise result
        bus.publish(result.feedback)
        bus.publish(EventEnvelope(result.feedback.event, ADAPTER))
        return result

    actions.execute.side_effect = send
    await bus.start()
    consumer.start()
    actor.start()
    try:
        bus.publish(envelope)
        await bus.queue.join()
        await consumer.mailbox.join()
        await actor.drain()
    finally:
        await bus.stop()
        await consumer.stop()


def test_streamed_speeches_record_only_confirmed_messages(actor_stack, history, caplog):
    actor, harness, actions, _, _ = actor_stack
    sent = [feedback("51", "第一条"), feedback("52", "第二条")]
    caplog.set_level(logging.DEBUG, logger="lunia.actor.actor")

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(TextDelta("游离<intent>测试意图</intent><spe"))
            await on_event(TextDelta("ech>第一条</speech><speech>第二条</speech>"))
            await on_event(TextDelta("<action>非法</action><speech>残缺"))
        await on_event(StreamEnd("offline", "stop"))
        return RESULT

    harness.generate.side_effect = generate

    async def scenario():
        envelope = EventEnvelope(PRIVATE, ADAPTER)
        await run_feedback_turn(actor, actions, envelope, sent)
        rows = await history.conversation(ConversationKey.of(envelope), after=0)
        assert [e.event.payload for _, e in rows] == [
            PRIVATE.payload,
            *(r.feedback.event.payload for r in sent),
        ]
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        context = harness.generate.await_args.args[0]
        assert [m.role for m in context] == ["user", "assistant", "user"]
        assert context[1].content[0].text == "你:\n  · 第一条\n  · 第二条"

    asyncio.run(scenario())
    assert actions.execute.await_args_list == [
        call(SendMessage(ADAPTER, "private", "7", "第一条")),
        call(SendMessage(ADAPTER, "private", "7", "第二条")),
    ]
    assert "测试意图" in caplog.text
    assert "游离文本" in caplog.text and "非法标签" in caplog.text
    assert caplog.text.count("未闭合标签") == 1


@pytest.mark.parametrize("failure", ["send", "generate", "cancel"])
def test_stream_interruption_preserves_confirmed_speech(
    actor_stack, history, failure, caplog
):
    actor, harness, actions, _, _ = actor_stack
    first = feedback("51", "已发送")
    results = [first, RuntimeError("发送失败")]

    async def generate(messages, *, on_event, **kwargs):
        await on_event(TextDelta("<speech>已发送</speech><speech>未完成"))
        if failure == "send":
            await on_event(TextDelta("</speech><speech>不应重试</speech>"))
        elif failure == "generate":
            raise RuntimeError("生成中断")
        else:
            raise asyncio.CancelledError

    harness.generate.side_effect = generate

    async def scenario():
        envelope = EventEnvelope(PRIVATE, ADAPTER)
        if failure == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await run_feedback_turn(actor, actions, envelope, results)
        else:
            await run_feedback_turn(actor, actions, envelope, results)
        rows = await history.conversation(ConversationKey.of(envelope), after=0)
        assert [e.event.payload for _, e in rows] == [
            PRIVATE.payload,
            first.feedback.event.payload,
        ]
        assert actions.execute.await_count == (2 if failure == "send" else 1)
        if failure != "send":
            assert "未闭合标签" in caplog.text
        harness.generate.side_effect = stream_reply
        actions.execute.side_effect = None
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        assert (
            harness.generate.await_args.args[0][-2].content[0].text == "你:\n  · 已发送"
        )
        actions.execute.assert_awaited_with(
            SendMessage(ADAPTER, "private", "7", "Pigeon 收到")
        )

    asyncio.run(scenario())


def xmlite_reply(harness, raw):
    async def generate(messages, *, on_event, **kwargs):
        for char in raw:
            await on_event(TextDelta(char))
        await on_event(StreamEnd("offline", "stop"))
        return RESULT

    harness.generate.side_effect = generate


@pytest.mark.parametrize("source", [PRIVATE, GROUP], ids=["private", "group"])
def test_xmlite_poke_sequence(actor_stack, history, caplog, source):
    actor, harness, actions, _, _ = actor_stack
    source = replace(source, account_id="99", actor_name="Tlipoca", actor_alias="")
    xmlite_reply(
        harness,
        "<speech>前</speech><poke/><poke>Tlipoca</poke>"
        "<poke>tlipoca</poke><pokeself/><speech>后</speech>",
    )
    asyncio.run(run_turn(actor, EventEnvelope(source, ADAPTER)))
    address = (ADAPTER, source.conversation_type, source.conversation_id)
    expected = [call(SendMessage(*address, "前"))]
    if source.conversation_type == "private":
        expected.append(call(Poke(*address, "7")))
    else:
        assert "仅限私聊" in caplog.text
    assert actions.execute.await_args_list == [
        *expected,
        call(Poke(*address, "7")),
        call(Poke(*address, "99")),
        call(SendMessage(*address, "后")),
    ]
    assert "未找到" in caplog.text
    assert len(asyncio.run(history.recent())) == 1


def test_unsupported_poke_does_not_block_speech(actor_stack, caplog):
    actor, harness, actions, _, _ = actor_stack
    xmlite_reply(harness, "<pokeself/><speech>继续</speech>")
    channel = replace(GROUP, conversation_type="channel")
    asyncio.run(run_turn(actor, EventEnvelope(channel, ADAPTER)))
    actions.execute.assert_awaited_once_with(
        SendMessage(ADAPTER, "channel", "10", "继续")
    )
    assert "不支持戳一戳" in caplog.text


def test_poke_recent_display_name_in_current_conversation(actor_stack, history):
    actor, harness, actions, _, _ = actor_stack
    xmlite_reply(
        harness, "<poke>(小明)群名片</poke><poke>群名片</poke><poke>别群</poke>"
    )

    async def run():
        for user_id in ("8", "9"):
            event = replace(
                GROUP, actor_id=user_id, actor_name="小明", actor_alias="群名片"
            )
            await history.append(EventEnvelope(event, ADAPTER))
        await history.append(
            EventEnvelope(
                replace(GROUP, conversation_id="11", actor_name="别群"), ADAPTER
            )
        )
        for _ in range(100):
            await history.append(
                EventEnvelope(replace(GROUP, actor_name="其他人"), ADAPTER)
            )
        await run_turn(actor, EventEnvelope(GROUP, ADAPTER))

    asyncio.run(run())
    actions.execute.assert_awaited_once_with(Poke(ADAPTER, "group", "10", "9"))


@pytest.mark.parametrize("rejected", [True, False])
def test_poke_history_only_from_self_notice(actor_stack, history, rejected):
    actor, harness, actions, _, _ = actor_stack
    xmlite_reply(harness, "<poke/>")
    if rejected:
        actions.execute.side_effect = ActionRejectedError("拒绝")
    else:
        actions.execute.return_value = None

    async def run():
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        assert len(await history.recent()) == 1
        if not rejected:
            own = PokeEvent(
                "qq",
                "1",
                "private",
                "7",
                None,
                "1",
                None,
                None,
                124,
                PokePayload("7", None, None, "戳了戳", ""),
            )
            notice = EventEnvelope(own, ADAPTER)
            await run_turn(actor, notice)
            await run_turn(actor, notice)
            assert len(await history.recent()) == 2
            assert (await history.get(notice.event_id)).event.actor_id == "1"
        harness.generate.assert_awaited_once()
        actions.execute.assert_awaited_once_with(Poke(ADAPTER, "private", "7", "7"))

    asyncio.run(run())


def test_context_trims_and_restores_complete_rounds(history: HistoryStore) -> None:
    async def scenario() -> None:
        context = Context(max_turns=1)
        own = replace(GROUP, actor_id="1")
        events = [
            EventEnvelope(event, ADAPTER)
            for event in (
                GROUP,
                own,
                GROUP,
                replace(GROUP, actor_id="3"),
                own,
                own,
                *([GROUP] * 101),
            )
        ]
        key = ConversationKey.of(events[0])
        for event in events[:3]:
            await history.append(event)
        await context.sync(history, key)
        for event in events[3:]:
            await history.append(event)
        messages = await context.sync(history, key)
        assert [m.role for m in messages] == ["user", "user", "assistant", "user"]
        assert messages[0].content[0].text.startswith("—— ")
        await history.close()
        await history.start()
        restored = Context(max_turns=1)
        recovered = await restored.sync(history, key)
        assert [m.role for m in recovered] == ["user", "assistant", "user"]
        for ctx in (context, restored):
            await ctx.sync(history, key)
            assert [
                eid
                for entry in ctx.entries
                for block in entry.blocks
                for eid in block.event_ids
            ] == [e.event_id for e in events[2:]]

    asyncio.run(scenario())


@pytest.mark.parametrize("fail", [False, True])
def test_feedback_barrier_after_last_action(actor_stack, history, monkeypatch, fail):
    actor, harness, actions, _, _ = actor_stack
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    dispatcher.subscribe("chat.message", consumer.receive)
    blocked = asyncio.Event()
    release = asyncio.Event()
    confirming = asyncio.Event()
    append = history.append
    confirm = actor._confirm_speech
    results = [feedback("51", "A"), feedback("52", "C")]
    b = replace(PRIVATE, payload=MessagePayload("B", (TextSegment("B"),)))

    async def delayed_append(envelope):
        if envelope.event.payload.message_id == "51":
            blocked.set()
            await release.wait()
        await append(envelope)

    async def observe_confirmation(key, pending):
        confirming.set()
        await confirm(key, pending)

    async def send(action):
        result = results[0 if action.content == "A" else 1]
        bus.publish(result.feedback)
        return result

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(TextDelta("<speech>A</speech>"))
            await blocked.wait()
            bus.publish(EventEnvelope(b, ADAPTER))
            await on_event(TextDelta("<speech>C</speech>"))
            if fail:
                raise RuntimeError("流中断")
        await on_event(StreamEnd("offline", "stop"))
        return RESULT

    monkeypatch.setattr(history, "append", delayed_append)
    monkeypatch.setattr(actor, "_confirm_speech", observe_confirmation)
    harness.generate.side_effect = generate
    actions.execute.side_effect = send

    async def scenario():
        await bus.start()
        consumer.start()
        actor.start()
        initial = EventEnvelope(PRIVATE, ADAPTER)
        try:
            bus.publish(initial)
            await confirming.wait()
            assert actions.execute.await_count == 2
            assert harness.generate.await_count == 1
            assert len(await history.recent()) == 1
        finally:
            release.set()
            await bus.stop()
            await consumer.stop()
            await actor.drain()
        rows = await history.conversation(ConversationKey.of(initial), after=0)
        assert [e.event.payload.message_id for _, e in rows] == ["42", "51", "B", "52"]
        assert harness.generate.await_count == 2
        messages = harness.generate.await_args.args[0]
        assert [m.role for m in messages] == ["user", "assistant", "user", "assistant"]
        assert [m.content[0].text[-1] for m in messages[1:]] == ["A", "B", "C"]

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_missing_published_feedback_stops_before_next_snapshot(
    actor_stack, history, monkeypatch, caplog
):
    actor, harness, actions, _, _ = actor_stack
    actions.execute.return_value = feedback("51", "Pigeon 收到")
    monkeypatch.setattr("lunia.actor.actor.FEEDBACK_TIMEOUT", 0.05)

    async def scenario():
        await actor.handle(EventEnvelope(PRIVATE, ADAPTER))
        await actor.handle(EventEnvelope(GROUP, ADAPTER))
        actor.start()
        with pytest.raises(TimeoutError):
            await actor.drain()
        assert len(await history.recent()) == 2
        actions.execute.assert_awaited_once()
        harness.generate.assert_awaited_once()

    asyncio.run(scenario())
    assert "入库确认超时" in caplog.text


def test_cancel_during_generation_preserves_cancellation_with_missing_feedback(
    actor_stack, monkeypatch, caplog
):
    actor, harness, actions, _, _ = actor_stack
    actions.execute.return_value = feedback("51", "已发送")
    monkeypatch.setattr("lunia.actor.actor.FEEDBACK_TIMEOUT", 0.05)
    sent = asyncio.Event()

    async def generate(messages, *, on_event, **kwargs):
        await on_event(TextDelta("<speech>已发送</speech>"))
        sent.set()
        await asyncio.Future()

    harness.generate.side_effect = generate

    async def scenario():
        worker = actor.start()
        await actor.handle(EventEnvelope(PRIVATE, ADAPTER))
        await sent.wait()
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await actor.drain()
        assert worker.cancelled()
        assert actor._worker is None

    asyncio.run(asyncio.wait_for(scenario(), 2))
    assert "入库确认超时" in caplog.text


def test_feedback_timeout_does_not_wait_for_stalled_perception(
    actor_stack, history, monkeypatch
):
    actor, _, actions, _, _ = actor_stack
    actions.execute.return_value = feedback("51", "Pigeon 收到")
    monkeypatch.setattr("lunia.actor.actor.FEEDBACK_TIMEOUT", 0.1)
    checking = asyncio.Event()
    blocked = asyncio.Event()
    release = asyncio.Event()
    append = history.append

    async def missing(key, message_id):
        checking.set()
        return False

    async def delayed_append(envelope):
        if envelope.event.conversation_type == "group":
            blocked.set()
            await release.wait()
        await append(envelope)

    monkeypatch.setattr(history, "has_self_message", missing)
    monkeypatch.setattr(history, "append", delayed_append)

    async def scenario():
        consumer = AsyncConsumer(actor.handle)
        consumer.start()
        worker = actor.start()
        try:
            consumer.receive(EventEnvelope(PRIVATE, ADAPTER))
            await checking.wait()
            consumer.receive(EventEnvelope(GROUP, ADAPTER))
            await blocked.wait()
            with pytest.raises(TimeoutError):
                await worker
        finally:
            release.set()
            await consumer.stop()
            await actor.cancel_responses()

    asyncio.run(asyncio.wait_for(scenario(), 3))


@pytest.mark.parametrize("pause", ["generate", "send"])
def test_perceive_and_merge_during_response(actor_stack, history, pause):
    actor, harness, actions, _, _ = actor_stack

    async def scenario():
        entered = asyncio.Event()
        release = asyncio.Event()
        requests = []

        async def generate(messages, *, on_event, **kwargs):
            requests.append(messages)
            if len(requests) == 1 and pause == "generate":
                entered.set()
                await release.wait()
            return await stream_reply(messages, on_event=on_event)

        async def send(action):
            if pause == "send" and not entered.is_set():
                entered.set()
                await release.wait()

        harness.generate.side_effect = generate
        actions.execute.side_effect = send
        consumer = AsyncConsumer(actor.handle)
        actor.start()
        consumer.start()
        try:
            consumer.receive(EventEnvelope(PRIVATE, ADAPTER))
            await entered.wait()
            snapshot = list(requests[0])
            consumer.receive(EventEnvelope(GROUP, ADAPTER))
            for text in ("B", "C"):
                message = replace(
                    PRIVATE, payload=MessagePayload(text, (TextSegment(text),))
                )
                consumer.receive(EventEnvelope(message, ADAPTER))
            consumer.receive(EventEnvelope(GROUP, ADAPTER))
            await consumer.mailbox.join()
            assert len(await history.recent()) == 5
            assert requests == [snapshot]
            assert actor._state.focus == Focus(ADAPTER, "private", "7")
        finally:
            release.set()
            await consumer.stop()
            await actor.drain()

        assert [c.args[0].conversation_id for c in actions.execute.await_args_list] == [
            "7",
            "10",
            "7",
        ]
        assert requests[0] == snapshot
        assert requests[2][0] is snapshot[0]
        assert requests[2][-1].content[0].text.endswith("· B\n  · C")

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_concurrent_triggers_and_duplicate_feedback(actor_stack, history, monkeypatch):
    actor, harness, actions, _, _ = actor_stack
    background = replace(GROUP, payload=MessagePayload("5", (TextSegment("背景"),)))
    ignored = EventEnvelope(background, ADAPTER)
    monkeypatch.setattr(actor, "_should_perceive", lambda e: e is not ignored)
    own = replace(
        GROUP, actor_id="1", payload=MessagePayload("6", (TextSegment("真实发送"),))
    )
    actions.execute.side_effect = [RuntimeError("failed"), None, None]
    fail_first(harness, "failed")

    async def scenario():
        await run_turn(actor, ignored)
        await run_turn(actor, EventEnvelope(background, ADAPTER))
        await asyncio.gather(
            *(actor.handle(EventEnvelope(GROUP, ADAPTER)) for _ in range(3))
        )
        actor.start()
        await actor.drain()
        requests = [call.args[0] for call in harness.generate.await_args_list]
        assert [len(r) for r in requests] == [1]
        assert requests[0][0].content[0].text.count("背景") == 1
        assert all(m.role == "user" for m in requests[-1])
        assert len(await history.recent()) == 4
        await run_turn(actor, EventEnvelope(own, ADAPTER))
        await run_turn(actor, EventEnvelope(own, ADAPTER))
        await run_turn(actor, EventEnvelope(GROUP, ADAPTER))
        last = harness.generate.await_args.args[0]
        assert [m.role for m in last] == ["user", "assistant", "user"]
        assert last[-2].content[0].text == "你:\n  · 真实发送"
        assert len(await history.recent()) == 6

    asyncio.run(scenario())
