import asyncio
import logging
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import pytest

from lunia.actor.actor import Actor
from lunia.actor.context import Context
from lunia.actor.pacing import Pacing, PacingConfig
from lunia.actor.quotes import QuoteConfig, RemoteQuotes
from lunia.actor.state import ActorIdentity, ActorState, Focus
from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import (
    Poke,
    RecallMessage,
    SendMessage,
    SendMessageResult,
)
from lunia.core.actions.router import ActionRouter
from lunia.core.actions.segments import SendAt, SendFace, SendImage, SendReply
from lunia.core.cache import ConversationCache, UserNameCache
from lunia.core.events.bus import EventBus
from lunia.core.events.consumer import AsyncConsumer
from lunia.core.events.dispatcher import EventDispatcher
from lunia.core.events.models import (
    AtSegment,
    EventEnvelope,
    FaceSegment,
    ImageSegment,
    MessageEvent,
    MessagePayload,
    ObservationEvent,
    ObservationPayload,
    PokeEvent,
    PokePayload,
    RecallEvent,
    RecallPayload,
    RecordSegment,
    ReplySegment,
    TextSegment,
    VideoSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.identity import MessageKey
from lunia.core.providers import AdapterProviders, ConversationProvider, UserProvider
from lunia.harness import ConvService, HarnessEngine, HarnessResult, SessionStore
from lunia.harness.models import PromptInjection, StreamHandler
from lunia.llm.models import (
    ImagePart,
    LLMResponse,
    Message,
    StreamEnd,
    TextDelta,
    TextPart,
    to_text,
)
from lunia.llm.protocols.openai import to_openai_messages
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver
from lunia.resources.models import BytesSource, ResourceOrigin
from lunia.resources.repository import ResourceRepository
from lunia.resources.storage import LocalBlobStorage
from lunia.resources.store import ResourceStore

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


@pytest.mark.parametrize("early", [True, False])
def test_structured_echo_race(actor_stack, history, early, monkeypatch, tmp_path):
    actor = actor_stack[0]
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    dispatcher.subscribe("chat.message", consumer.receive)
    adapter = NapCatAdapter(ADAPTER, bus, "ws://unused.invalid", "offline")
    adapter.on_event(dict(post_type="meta_event", self_id=1))
    router = ActionRouter({ADAPTER: adapter.providers})
    key = ConversationKey(ADAPTER, "1", "group", "10")
    text = TextSegment("[CQ:at,qq=all] 你好")
    resources = ResourceStore(
        repository=ResourceRepository(tmp_path / "media.db"),
        storage=LocalBlobStorage(tmp_path / "blobs"),
    )
    actor._resources = resources
    adapter.bind_stores(history, resources)
    echo = dict(
        post_type="message_sent",
        self_id=1,
        user_id=1,
        group_id=10,
        message_id=51,
        time=123,
        message=[{"type": "text", "data": {"text": "平台简化上报"}}],
    )

    async def flush():
        await bus.queue.join()
        await consumer.mailbox.join()

    async def send(name, params, **kwargs):
        assert name == "send_msg"
        assert params["message"] == [
            {"type": "at", "data": {"qq": "7"}},
            {"type": "text", "data": {"text": text.text}},
            {"type": "image", "data": {"file": "base64://iVBORw0KGgo="}},
            {"type": "face", "data": {"id": "14"}},
        ]
        if early:
            adapter.on_event(echo)
            await flush()
        return {"status": "ok", "retcode": 0, "data": {"message_id": 51}}

    monkeypatch.setattr(adapter._client, "call_api", send)

    async def scenario():
        await bus.start()
        consumer.start()
        try:
            await resources.start()
            record = await resources.register_persistent(
                BytesSource(b"\x89PNG\r\n\x1a\n"),
                media_type="image",
                origin=ResourceOrigin("qq", ADAPTER, "1", "group", "10", "42"),
            )
            action = SendMessage(
                ADAPTER,
                "group",
                "10",
                (SendAt("7"), text, SendImage(record.id), SendFace("14")),
                account_id="1",
            )
            result = await router.execute(action)
            if not early:
                await flush()
                adapter.on_event(echo)
            await flush()
            ((_, saved),) = await history.conversation(key)
            assert isinstance(result, SendMessageResult) and result.feedback is not None
            assert saved.event_id == result.feedback.event_id
            assert saved.is_lunia_message
            assert saved.event.payload == MessagePayload(
                "51",
                (
                    AtSegment("7", "小明"),
                    text,
                    ImageSegment(None, None, record.id),
                    FaceSegment("14"),
                ),
            )
        finally:
            await resources.close()
            await bus.stop()
            await consumer.stop()

    asyncio.run(asyncio.wait_for(scenario(), 3))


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
            private_state if "[私聊]" in to_text(messages[0]) else group_state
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
            "[QQ][私聊]\n\n小明:\n  [m1] [图片]",
            "[QQ][群聊 | 离线群]\n\n小明:\n  [m1]  PiG[图片]eOn ",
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
        call(
            SendMessage(
                ADAPTER, "private", "7", (TextSegment("Pigeon 收到"),), account_id="1"
            )
        ),
        call(
            SendMessage(
                ADAPTER, "group", "10", (TextSegment("Pigeon 收到"),), account_id="1"
            )
        ),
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
        SendMessage(
            ADAPTER, "group", "10", (TextSegment("Pigeon 收到"),), account_id="1"
        )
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
                (TextSegment("Pigeon 收到"),),
                account_id="1",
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
    monkeypatch.setenv("LUNIA_LLM_FORMATTED", "1")
    monkeypatch.setenv("LUNIA_LLM_RAW", "0")
    caplog.set_level(logging.INFO, logger="lunia.trace")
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
    first, second = [m for m in caplog.messages if m.startswith("LLM FORMATTED")]
    assert ("status=rejected" if failure == "rejected" else "status=failed") in first
    assert private_detail not in first and "status=unconfirmed" in second
    assert first.split()[2] != second.split()[2]
    assert harness.generate.await_count == 2
    assert actions.execute.await_count == attempted_actions
    actions.execute.assert_awaited_with(
        SendMessage(
            ADAPTER, "group", "10", (TextSegment("Pigeon 收到"),), account_id="1"
        )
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
    return SendMessageResult(message_id, EventEnvelope(event, ADAPTER, lunia_sent=True))


def receipt(result: SendMessageResult) -> EventEnvelope:
    assert result.feedback is not None
    return result.feedback


async def run_feedback_turn(actor, actions, envelope, replies):
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    dispatcher.subscribe("chat.message", consumer.receive)
    dispatcher.subscribe("actor.observation", consumer.receive)
    actor._publish = bus.publish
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


def test_perceive_closes_stream_before_feedback_and_resumes(
    actor_stack, history, monkeypatch
):
    actor, _, actions, *_ = actor_stack
    actor._responses._pacing = PacingConfig(enabled=True, jitter=0, chars_per_minute=60)
    sleep = AsyncMock()
    now = 0
    monkeypatch.setattr("lunia.actor.pacing.monotonic", lambda: now)
    monkeypatch.setattr("lunia.actor.pacing.sleep", sleep)
    envelope = EventEnvelope(
        replace(
            PRIVATE,
            payload=MessagePayload("42", (ImageSegment(None, None, "res_first"),)),
        ),
        ADAPTER,
    )
    sent = [feedback("51", "先发"), feedback("52", "再答")]
    order = []

    async def stream(request):
        nonlocal now
        if not order:
            try:
                yield TextDelta("<speech>先发</speech><perce")
                yield TextDelta("ive>#1</perceive><poke/><speech>禁止</speech>")
                pytest.fail("继续读取了终止后的流")
            finally:
                order.append("closed")
        else:
            assert order == ["closed"]
            assert await history.has_self_message(ConversationKey.of(envelope), "51")
            assert request.messages[-2].role == "assistant"
            assert "先发" in to_text(request.messages[-2])
            assert request.messages[-1].content[-1] == ImagePart("res_first")
            order.append("resumed")
            now += 2
            yield TextDelta("<observation>一张图片</observation><speech>再答</speech>")
            yield StreamEnd("offline", "stop")

    actor._harness = ConvService(
        HarnessEngine(Mock(stream=stream), Mock()), SessionStore()
    )

    async def scenario():
        await history.append(envelope)
        await run_feedback_turn(
            actor,
            actions,
            EventEnvelope(
                replace(PRIVATE, payload=MessagePayload("43", (TextSegment("看图"),))),
                ADAPTER,
            ),
            sent,
        )
        rows = await history.conversation(ConversationKey.of(envelope), after=0)
        assert [
            e.event.payload.message_id
            for _, e in rows
            if isinstance(e.event, MessageEvent)
        ] == ["42", "43", "51", "52"]

    asyncio.run(asyncio.wait_for(scenario(), 3))
    assert order == ["closed", "resumed"]
    sleep.assert_awaited_once_with(0.5)
    assert [c.args[0].segments[0].text for c in actions.execute.await_args_list] == [
        "先发",
        "再答",
    ]


@pytest.mark.parametrize("index,reason", [(2, "索引无效"), (1, "仅支持图片")])
def test_temporary_perceive_failure(actor_stack, history, index, reason):
    actor, harness, actions, *_ = actor_stack
    event = replace(
        PRIVATE, payload=MessagePayload("42", (VideoSegment(None, None, "res_video"),))
    )
    envelope = EventEnvelope(event, ADAPTER)

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(TextDelta(f"<perceive>#{index}</perceive><poke/>"))

    harness.generate.side_effect = generate

    async def scenario():
        await run_turn(actor, envelope)
        context = actor._responses._contexts[ConversationKey.of(envelope)]
        assert len(context.entries) == len(await history.recent()) == 1
        assert "感知失败" not in to_text(context.entries[0].message)

    asyncio.run(scenario())
    assert harness.generate.await_count == 2
    assert reason in to_text(harness.generate.await_args.args[0][-1])
    actions.execute.assert_not_awaited()


@pytest.mark.parametrize("prior", [False, True])
def test_perceive_keeps_original_image_when_context_reuses_index(
    actor_stack, history, prior
):
    actor, harness, actions, *_ = actor_stack
    actor._responses._max_turns = 1
    store = ResourceStore()
    first, second = [
        store.register(BytesSource(data), mime_type="image/png").id
        for data in (b"first", b"second")
    ]

    def image(rid: str, number: str) -> EventEnvelope:
        payload = MessagePayload(number, (ImageSegment(None, None, rid),))
        return EventEnvelope(replace(PRIVATE, payload=payload), ADAPTER)

    async def send(action):
        result = feedback("52", action.segments[0].text)
        assert result.feedback is not None
        assert bus.publish(result.feedback)
        assert bus.publish(image(second, "53"))
        await bus.queue.join()
        await consumer.mailbox.join()
        return result

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(TextDelta("<speech>等等</speech><perceive>#1</perceive>"))
        elif harness.generate.await_count == 2:
            await on_event(
                TextDelta("<observation>第一张</observation><perceive>#1</perceive>")
            )
        else:
            await on_event(StreamEnd("offline", "stop"))

    actions.execute.side_effect = send
    harness.generate.side_effect = generate
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    dispatcher.subscribe("chat.message", consumer.receive)
    dispatcher.subscribe("actor.observation", consumer.receive)
    actor._publish = bus.publish

    async def scenario():
        await bus.start()
        consumer.start()
        try:
            previous = feedback("51", "之前").feedback
            assert previous is not None
            original = image(first, "40")
            if prior:
                await history.append(original)
                await history.append(
                    EventEnvelope(
                        ObservationEvent(
                            platform="qq",
                            account_id="1",
                            conversation_type="private",
                            conversation_id="7",
                            conversation_name=None,
                            actor_id="1",
                            actor_name="我",
                            actor_alias=None,
                            timestamp=123,
                            payload=ObservationPayload(
                                first, "之前的感知", original.event_id
                            ),
                        ),
                        ADAPTER,
                    )
                )
            for envelope in (
                *(() if prior else (original,)),
                previous,
                EventEnvelope(PRIVATE, ADAPTER),
            ):
                assert bus.publish(envelope)
            await bus.queue.join()
            await consumer.mailbox.join()
            actor.start()
            await actor.drain()
            initial, resumed, again = [
                c.args[0] for c in harness.generate.await_args_list
            ]
            assert "[图片 #1]" in to_text(initial[0])
            assert "[图片 #1]" in to_text(resumed[-2])
            assert "等等" in to_text(resumed[-3])
            assert ("[我的感知] 之前的感知" in str(resumed[-1])) == prior
            assert "之前的感知" not in str(resumed[-2])
            for request, expected in ((resumed, b"first"), (again, b"second")):
                part = request[-1].content[-1]
                assert isinstance(part, ImagePart)
                assert part.resource_id == (first if expected == b"first" else second)
                assert await store.read(part.resource_id) == expected
                assert all(
                    isinstance(p, TextPart) for m in request[:-1] for p in m.content
                )
            assert not actor._responses._pending
            rows = await history.recent()
            assert len(rows) == 6 + int(prior)
            assert [
                e.event.payload.resource_id
                for e in rows
                if isinstance(e.event, ObservationEvent)
            ] == [first] * (1 + int(prior))
            assert "第一张" not in str(again)
            actions.execute.assert_awaited_once()
        finally:
            await bus.stop()
            await consumer.stop()
            actor.stop()
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 4))


def test_cancel_perceive_does_not_resume(actor_stack, monkeypatch):
    actor, harness, actions, *_ = actor_stack
    entered = asyncio.Event()
    closed = asyncio.Event()

    store = ResourceStore()

    async def read(rid):
        entered.set()
        try:
            await asyncio.Future()
        finally:
            closed.set()

    async def generate(messages, *, on_event, **kwargs):
        await to_openai_messages(messages, store)
        await on_event(TextDelta("<speech>禁止</speech>"))

    monkeypatch.setattr(store, "read_with_mime", read)
    harness.generate.side_effect = generate

    async def scenario():
        worker = actor.start()
        payload = MessagePayload("42", (ImageSegment(None, None, "res_a"),))
        await actor.handle(EventEnvelope(replace(PRIVATE, payload=payload), ADAPTER))
        await entered.wait()
        await actor.cancel_responses()
        assert closed.is_set() and worker.cancelled()
        actions.execute.assert_not_awaited()
        harness.generate.assert_awaited_once()
        await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_missing_message_fetch_is_scoped_and_temporary(actor_stack, history, tmp_path):
    actor, harness, actions, *_ = actor_stack
    resources = ResourceStore(
        repository=ResourceRepository(tmp_path / "media.db"),
        storage=LocalBlobStorage(tmp_path / "blobs"),
    )
    actor._responses._remote = RemoteQuotes(actor._providers_by_adapter, resources)
    provider = actor._providers_by_adapter[ADAPTER].message
    trigger = EventEnvelope(
        replace(
            PRIVATE,
            payload=MessagePayload("42", (ReplySegment("41"), TextSegment("看一下"))),
        ),
        ADAPTER,
    )
    incoming = feedback("53", "仍在感知").feedback
    assert incoming is not None
    remote = replace(
        PRIVATE,
        payload=MessagePayload(
            "41", (ImageSegment("base64://aW1n", None), TextSegment("远端原文"))
        ),
    )
    requests = []
    outputs = iter(
        [
            "<perceive>m2</perceive>",
            "<perceive>m2</perceive>",
            "<perceive>#1</perceive>",
            "<observation>图片</observation>",
        ]
    )

    async def fetch(scope, mid):
        assert len(requests) == 1
        assert not actor._responses.snapshot_lock.locked()
        await actor.handle(incoming)
        assert await history.get(incoming.event_id)
        return remote

    provider.read_message = AsyncMock(side_effect=fetch)

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        await on_event(TextDelta(next(outputs)))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        await resources.start()
        try:
            await run_feedback_turn(actor, actions, trigger, [])
            assert len(requests) == 4
            assert "[引用消息 m2]" in to_text(requests[0][-1])
            assert "[图片 #1]远端原文" in to_text(requests[1][-1])
            assert "本轮已尝试" in to_text(requests[2][-1])
            assert "远端原文" in to_text(requests[2][-1])
            image = requests[3][-1].content[-1]
            assert isinstance(image, ImagePart)
            origin = (await resources.metadata(image.resource_id)).origin
            assert (origin.message_id, origin.event_id, origin.segment_index) == (
                "41",
                None,
                0,
            )
            assert origin.adapter_id == ADAPTER
            notes = await history.recent(category="actor")
            assert (
                len(notes) == 1
                and notes[0].event.payload.source_event_id == trigger.event_id
            )
            key = ConversationKey.of(trigger)
            provider.read_message.assert_awaited_once_with(key, "41")
            assert (await history.lookup_message(key, "41")).status == "missing"
            assert not actor._responses._contexts[key].resources.snapshot()
            assert "远端原文" not in str(await history.recent())
        finally:
            await resources.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


@pytest.mark.parametrize(
    "failure", ["timeout", "mismatch", "recall", "late_recall", "local", "cancel"]
)
def test_message_fetch_failure_and_local_precedence(actor_stack, history, failure):
    actor, harness, actions, *_ = actor_stack
    provider = actor._providers_by_adapter[ADAPTER].message
    trigger = EventEnvelope(
        replace(
            PRIVATE,
            payload=MessagePayload("42", (ReplySegment("41"), TextSegment("查一下"))),
        ),
        ADAPTER,
    )
    recall = EventEnvelope(
        RecallEvent(
            "qq",
            "1",
            "private",
            "7",
            None,
            "7",
            None,
            None,
            123,
            RecallPayload("41", "7", None, None),
        ),
        ADAPTER,
    )
    source = replace(
        PRIVATE, payload=MessagePayload("41", (TextSegment("被引用的消息"),))
    )

    async def fetch(scope, mid):
        if failure == "timeout":
            raise TimeoutError
        if failure == "cancel":
            raise asyncio.CancelledError
        if failure == "late_recall":
            await actor.handle(recall)
            return source
        return replace(source, conversation_id="another")

    provider.read_message = AsyncMock(side_effect=fetch)
    requests = []

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        if len(requests) == 1:
            index = 1 if failure == "local" else 2
            await on_event(TextDelta(f"<perceive>m{index}</perceive>"))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        if failure == "recall":
            await history.append(recall)
        if failure == "local":
            await history.append(EventEnvelope(source, ADAPTER))
        if failure == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await run_turn(actor, trigger)
            assert len(requests) == 1
            return
        await run_turn(actor, trigger)
        assert len(requests) == 2
        if failure in ("local", "recall"):
            provider.read_message.assert_not_awaited()
        else:
            provider.read_message.assert_awaited_once()
        if failure == "local":
            assert "被引用的消息" in to_text(requests[-1][-1])
        else:
            assert "被引用的消息" not in str(requests)
            assert "消息读取失败" in to_text(requests[-1][-1])
        actions.execute.assert_not_awaited()

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_message_read_then_image_then_message(actor_stack, history, caplog):
    caplog.set_level(logging.INFO, logger="lunia.perception")
    actor, harness, actions, *_ = actor_stack
    actor._responses._max_turns = 1
    actor._responses._quotes = QuoteConfig(max_depth=1)

    def item(mid, *segments):
        return EventEnvelope(
            replace(PRIVATE, actor_name="Minai", payload=MessagePayload(mid, segments)),
            ADAPTER,
        )

    photo = item(
        "41", ReplySegment("40"), ImageSegment(None, None, "cat"), TextSegment("小猫")
    )
    current = item("46", ReplySegment("42"), TextSegment("还记得吗？"))
    requests = []
    outputs = iter(
        [
            "<perceive>m5</perceive><speech>丢弃</speech>",
            "<perceive>#2</perceive>",
            "<observation>橘猫</observation><perceive>m6</perceive>",
            "<intent>结束</intent>",
        ]
    )

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        await on_event(TextDelta(next(outputs)))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        for event in [
            item("40", TextSegment("猫叫面包")),
            photo,
            item("42", ReplySegment("41"), TextSegment("看这里")),
            feedback("43", "收到").feedback,
            item("44", ImageSegment(None, None, "other")),
            feedback("45", "好").feedback,
        ]:
            await history.append(event)
        await run_feedback_turn(actor, actions, current, [])
        assert len(requests) == 4
        assert (
            to_text(requests[0][-1])
            == "Minai:\n  [m3]\n    │ [m4] Minai:\n    │ [引用消息 m5]\n    │ 看这里\n    还记得吗？"
        )
        assert (
            to_text(requests[1][-1])
            == "[消息读取]\n[m5] Minai:\n    [引用消息 m6]\n    [图片 #2]小猫"
        )
        assert requests[1][0] is requests[0][0]
        assert requests[2][-1].content[-1] == ImagePart("cat")
        assert "[我的感知] 橘猫" in to_text(requests[3][-1])
        assert "[m6] Minai: 猫叫面包" in to_text(requests[3][-1])
        assert "[QQ][私聊] [我的感知] 橘猫" in caplog.messages
        projections = [
            r.getMessage() for r in caplog.records if getattr(r, "projection", False)
        ]
        assert projections == [
            "[QQ][私聊] " + to_text(requests[i][-1]) for i in (0, 1, 3)
        ]
        actions.execute.assert_not_awaited()
        context = actor._responses._contexts[ConversationKey.of(current)]
        assert context.resources.snapshot() == {1: "other"}
        assert 6 not in context.messages.snapshot()
        assert "猫叫面包" not in str([e.message for e in context.entries])
        notes = await history.recent(category="actor")
        assert (
            len(notes) == 1 and notes[0].event.payload.source_event_id == photo.event_id
        )
        assert len(await history.recent(category="chat")) == 7

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_message_read_attempts_share_turn_limit(actor_stack, history):
    actor, harness, actions, *_ = actor_stack
    requests = []
    outputs = iter(["m999", "m1", "m1", "m2"])

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        await on_event(TextDelta(f"<perceive>{next(outputs)}</perceive>"))

    harness.generate.side_effect = generate
    event = replace(
        PRIVATE, payload=MessagePayload("42", (TextSegment("[m999]" + "哈" * 5000),))
    )
    asyncio.run(run_turn(actor, EventEnvelope(event, ADAPTER)))
    assert len(requests) == 4
    assert "编号无效" in to_text(requests[1][-1])
    assert "[已截断]" in to_text(requests[2][-1])
    assert to_text(requests[2][-1]).count("哈") == 4090
    assert "本轮已尝试" in to_text(requests[3][-1])
    assert to_text(requests[3][-1]).count("[消息读取]") == 1
    actions.execute.assert_not_awaited()
    assert len(asyncio.run(history.recent())) == 1


def test_message_snapshot_survives_window_change(actor_stack, history):
    actor, harness, actions, *_ = actor_stack
    actor._responses._max_turns = 1
    trigger = EventEnvelope(
        replace(PRIVATE, payload=MessagePayload("44", (TextSegment("现在"),))), ADAPTER
    )
    requests = []

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        if len(requests) == 1:
            await on_event(TextDelta("<speech>等等</speech><perceive>m1</perceive>"))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        await history.append(EventEnvelope(PRIVATE, ADAPTER))
        await history.append(feedback("43", "之前").feedback)
        await run_feedback_turn(actor, actions, trigger, [feedback("45", "等等")])
        assert len(requests) == 2
        assert "你好" not in str(requests[1][:-1])
        assert "[m1]" in to_text(requests[1][-1]) and "你好" in to_text(requests[1][-1])
        context = actor._responses._contexts[ConversationKey.of(trigger)]
        assert 1 not in context.messages.snapshot()
        assert "你好" in str(requests[0])

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_message_and_image_share_perception_limit(actor_stack, history, monkeypatch):
    actor, harness, actions, *_ = actor_stack
    monkeypatch.setattr("lunia.actor.response.MAX_PERCEPTIONS", 3)
    outputs = iter(["m1", "#1", "m1", "#1"])

    async def generate(messages, *, on_event, **kwargs):
        target = next(outputs)
        prefix = (
            "<observation>小猫</observation>"
            if isinstance(messages[-1].content[-1], ImagePart)
            else ""
        )
        await on_event(TextDelta(f"{prefix}<perceive>{target}</perceive>"))

    harness.generate.side_effect = generate

    async def scenario():
        await history.append(
            EventEnvelope(
                replace(
                    PRIVATE,
                    payload=MessagePayload("41", (ImageSegment(None, None, "cat"),)),
                ),
                ADAPTER,
            )
        )
        await run_feedback_turn(actor, actions, EventEnvelope(PRIVATE, ADAPTER), [])
        assert harness.generate.await_count == 4
        assert len(await history.recent(category="actor")) == 1

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_perceive_limit(actor_stack):
    actor, harness, *_ = actor_stack

    async def generate(messages, *, on_event, **kwargs):
        await on_event(TextDelta("<perceive>#1</perceive>"))

    harness.generate.side_effect = generate
    asyncio.run(run_turn(actor, EventEnvelope(PRIVATE, ADAPTER)))
    assert harness.generate.await_count == 9


def test_perceive_does_not_resume_without_speech_feedback(actor_stack):
    actor, harness, actions, *_ = actor_stack

    async def generate(messages, *, on_event, **kwargs):
        await on_event(TextDelta("<speech>先发</speech><perceive>#1</perceive>"))

    harness.generate.side_effect = generate
    actions.execute.return_value = SendMessageResult()
    actor._responses._observe = Mock()
    asyncio.run(run_turn(actor, EventEnvelope(PRIVATE, ADAPTER)))
    actor._responses._observe.assert_not_called()
    harness.generate.assert_awaited_once()


@pytest.mark.parametrize("formatted", [False, True])
def test_streamed_speeches_record_only_confirmed_messages(
    actor_stack, history, caplog, monkeypatch, formatted
):
    monkeypatch.setenv("LUNIA_LLM_FORMATTED", str(int(formatted)))
    caplog.set_level(logging.INFO, logger="lunia.trace")
    actor, harness, actions, _, _ = actor_stack
    sent = [feedback("51", "第一条"), feedback("52", "第二条")]
    actor._responses._pacing = PacingConfig(enabled=True, jitter=0)
    sleep = AsyncMock()
    monkeypatch.setattr("lunia.actor.pacing.monotonic", lambda: 0)
    monkeypatch.setattr("lunia.actor.pacing.sleep", sleep)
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
            *(receipt(r).event.payload for r in sent),
        ]
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        context = harness.generate.await_args.args[0]
        assert [m.role for m in context] == ["user", "assistant", "user"]
        assert context[1].content[0].text == "你:\n  [m2] 第一条\n  [m3] 第二条"

    asyncio.run(scenario())
    assert actions.execute.await_args_list == [
        call(
            SendMessage(
                ADAPTER, "private", "7", (TextSegment("第一条"),), account_id="1"
            )
        ),
        call(
            SendMessage(
                ADAPTER, "private", "7", (TextSegment("第二条"),), account_id="1"
            )
        ),
    ]
    assert ("测试意图" in caplog.text) == formatted
    sleep.assert_awaited_once_with(0.7)
    assert (
        "pacing: chars=3 target=0.70s elapsed=0.00s wait=0.70s" in caplog.text
    ) == formatted
    if formatted:
        (detail,) = [m for m in caplog.messages if m.startswith("LLM FORMATTED")]
        assert "游离文本" in detail and "非法标签" in detail
        assert detail.count("未闭合标签") == 1 and detail.count("status=sent") == 2
    assert "游离文本" in caplog.text and "非法标签" in caplog.text
    assert (
        sum(
            "未闭合标签" in r.getMessage()
            for r in caplog.records
            if r.levelno == logging.WARNING
        )
        == 1
    )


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
            receipt(first).event.payload,
        ]
        assert actions.execute.await_count == (2 if failure == "send" else 1)
        if failure != "send":
            assert "未闭合标签" in caplog.text
        harness.generate.side_effect = stream_reply
        actions.execute.side_effect = None
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        assert (
            harness.generate.await_args.args[0][-2].content[0].text
            == "你:\n  [m2] 已发送"
        )
        actions.execute.assert_awaited_with(
            SendMessage(
                ADAPTER, "private", "7", (TextSegment("Pigeon 收到"),), account_id="1"
            )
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
    expected = [call(SendMessage(*address, (TextSegment("前"),), account_id="99"))]
    if source.conversation_type == "private":
        expected.append(call(Poke(*address, "7", account_id="99")))
    else:
        assert "仅限私聊" in caplog.text
    assert actions.execute.await_args_list == [
        *expected,
        call(Poke(*address, "7", account_id="99")),
        call(Poke(*address, "99", account_id="99")),
        call(SendMessage(*address, (TextSegment("后"),), account_id="99")),
    ]
    assert "未找到" in caplog.text
    assert len(asyncio.run(history.recent())) == 1


def test_pacing_only_tracks_successful_speech(actor_stack, monkeypatch):
    actor, harness, actions, *_ = actor_stack
    actor._responses._pacing = PacingConfig(enabled=True, first_delay=1, jitter=0)
    now = 0
    events = []

    async def sleep(seconds):
        nonlocal now
        events.append(seconds)
        now += seconds

    async def execute(action):
        nonlocal now
        if isinstance(action, Poke):
            events.append(action.user_id)
            now += 0.125
            return None
        events.append(action.segments[0].text)
        result = feedback(
            str(100 + actions.execute.await_count), action.segments[0].text
        )
        saved = receipt(result)
        envelope = replace(
            saved,
            event=replace(saved.event, conversation_id=action.conversation_id),
        )
        await actor.handle(envelope)
        return replace(result, feedback=envelope)

    monkeypatch.setattr("lunia.actor.pacing.monotonic", lambda: now)
    monkeypatch.setattr("lunia.actor.pacing.sleep", sleep)
    actions.execute.side_effect = execute
    xmlite_reply(
        harness,
        "<intent>想</intent><speech>甲</speech><poke/><pokeself/><speech>乙乙乙</speech>",
    )

    async def scenario():
        for source in (PRIVATE, replace(PRIVATE, conversation_id="2"), PRIVATE):
            await run_turn(actor, EventEnvelope(source, ADAPTER))
            assert events == [
                1,
                "甲",
                source.conversation_id,
                "1",
                pytest.approx(0.45),
                "乙乙乙",
            ]
            events.clear()

    asyncio.run(scenario())


def test_failed_send_does_not_mark_sent(actor_stack, monkeypatch):
    actor, _, actions, *_ = actor_stack
    mark = Mock()
    monkeypatch.setattr(Pacing, "mark_sent", mark)
    actions.execute.side_effect = RuntimeError("发送失败")
    asyncio.run(run_turn(actor, EventEnvelope(PRIVATE, ADAPTER)))
    actions.execute.assert_awaited_once()
    mark.assert_not_called()


def test_cancel_pacing_keeps_perception_and_sent_feedback(
    actor_stack, history, monkeypatch
):
    actor, harness, actions, *_ = actor_stack
    actor._responses._pacing = PacingConfig(enabled=True, base_delay=60)
    entered = asyncio.Event()
    first = feedback("51", "已发")
    actions.execute.return_value = first
    xmlite_reply(harness, "<speech>已发</speech><speech>取消</speech>")

    async def sleep(seconds):
        entered.set()
        await asyncio.Future()

    monkeypatch.setattr("lunia.actor.pacing.sleep", sleep)

    async def scenario():
        worker = actor.start()
        trigger = EventEnvelope(PRIVATE, ADAPTER)
        key = ConversationKey.of(trigger)
        await actor.handle(trigger)
        await entered.wait()
        await actor.handle(first.feedback)
        for source in (PRIVATE, GROUP):
            incoming = EventEnvelope(
                replace(source, payload=MessagePayload("55", (TextSegment("新消息"),))),
                ADAPTER,
            )
            await actor.handle(incoming)
            assert await history.get(incoming.event_id) is not None
        confirm = AsyncMock(wraps=history.get)
        monkeypatch.setattr(history, "get", confirm)
        await actor.cancel_responses()
        assert worker.cancelled()
        confirm.assert_awaited_once_with(receipt(first).event_id)
        actions.execute.assert_awaited_once_with(
            SendMessage(ADAPTER, "private", "7", (TextSegment("已发"),), account_id="1")
        )
        rows = await history.conversation(key, after=0)
        assert [e.event.payload.message_id for _, e in rows] == ["42", "51", "55"]

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_unsupported_poke_does_not_block_speech(actor_stack, caplog):
    actor, harness, actions, _, _ = actor_stack
    xmlite_reply(harness, "<pokeself/><speech>继续</speech>")
    channel = replace(GROUP, conversation_type="channel")
    asyncio.run(run_turn(actor, EventEnvelope(channel, ADAPTER)))
    actions.execute.assert_awaited_once_with(
        SendMessage(ADAPTER, "channel", "10", (TextSegment("继续"),), account_id="1")
    )
    assert "不支持戳一戳" in caplog.text


def test_poke_rejects_ambiguous_display_name_in_current_conversation(
    actor_stack, history
):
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
    actions.execute.assert_not_awaited()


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
        actions.execute.assert_awaited_once_with(
            Poke(ADAPTER, "private", "7", "7", account_id="1")
        )

    asyncio.run(run())


def test_context_indices_follow_visible_window(history):
    async def scenario():
        context = Context(1)
        key = ConversationKey.of(EventEnvelope(PRIVATE, ADAPTER))
        a = ImageSegment(None, None, "res_a")
        b = VideoSegment(None, None, "res_b")
        c = RecordSegment(None, None, None, "res_c")

        async def append(*segments, own=False):
            event = replace(
                PRIVATE,
                actor_id="1" if own else "7",
                payload=MessagePayload("42", segments),
            )
            await history.append(EventEnvelope(event, ADAPTER, lunia_sent=own))

        await append(TextSegment("[图片]"), a, b, a, ImageSegment(None, None))
        await append(TextSegment("收到"), own=True)
        first = await context.sync(history, key)
        assert "[图片][图片 #1][视频 #2][图片 #1][图片]" in to_text(first[0])
        session = context.resources
        assert session.resolve(1) == "res_a"
        assert session.resolve(2) == "res_b"
        await append(b, c)
        await append(TextSegment("下一轮"), own=True)
        second = await context.sync(history, key)
        assert "[视频 #2][语音 #1]" in to_text(second[0])
        assert session.resolve(1) == "res_c"
        with pytest.raises(KeyError):
            session.resolve(3)
        await append(a)
        third = await context.sync(history, key)
        assert third[0] is second[0]
        assert "[图片 #3]" in to_text(third[-1])
        assert session.resolve(3) == "res_a"
        assert "res_" not in str(third)
        assert await context.sync(history, key) == third
        await append(TextSegment("完成"), own=True)
        await append(c)
        await append(TextSegment("完成"), own=True)
        await append(b)
        last = await context.sync(history, key)
        assert "[语音 #1]" in to_text(last[0])
        assert "[视频 #2]" in to_text(last[-1])
        with pytest.raises(KeyError):
            session.resolve(3)

    asyncio.run(scenario())


def test_context_indices_isolate_accounts(history):
    async def scenario():
        contexts = []
        for account in ("1", "2"):
            resource_id = f"res_{account}"
            event = replace(
                PRIVATE,
                account_id=account,
                payload=MessagePayload("42", (ImageSegment(None, None, resource_id),)),
            )
            envelope = EventEnvelope(event, ADAPTER)
            await history.append(envelope)
            context = Context(1)
            key = ConversationKey.of(envelope)
            await context.sync(history, key)
            contexts.append(context)
        assert [ctx.resources.resolve(1) for ctx in contexts] == ["res_1", "res_2"]
        with pytest.raises(ValueError):
            await contexts[0].sync(history, contexts[1].key)
        contexts[0].close()
        assert contexts[1].resources.resolve(1) == "res_2"

    asyncio.run(scenario())


def test_context_trims_and_restores_complete_rounds(history: HistoryStore) -> None:
    async def scenario() -> None:
        context = Context(max_turns=1)
        own = replace(GROUP, actor_id="1")
        events = [
            EventEnvelope(event, ADAPTER, lunia_sent=event is own)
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
        assert to_text(messages[0]).startswith("—— ")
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
    confirm = actor._responses._confirm_feedback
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
        result = results[0 if action.segments[0].text == "A" else 1]
        bus.publish(receipt(result))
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
    monkeypatch.setattr(actor._responses, "_confirm_feedback", observe_confirmation)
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


def test_missing_feedback_allows_next_turn_and_late_receipt(
    actor_stack, history, monkeypatch, caplog
):
    actor, harness, actions, *_ = actor_stack
    sent = feedback("51", "已发送")
    actions.execute.side_effect = [sent, None, None]
    monkeypatch.setattr("lunia.actor.response.FEEDBACK_TIMEOUT", 0.05)

    async def scenario():
        trigger = EventEnvelope(PRIVATE, ADAPTER)
        key = ConversationKey.of(trigger)
        await actor.handle(trigger)
        await actor.handle(EventEnvelope(GROUP, ADAPTER))
        actor.start()
        await actor.drain()
        assert key not in actor._responses._confirming
        assert harness.generate.await_count == 2
        later = EventEnvelope(
            replace(PRIVATE, payload=MessagePayload("52", (TextSegment("稍后"),))),
            ADAPTER,
        )
        await run_turn(actor, later)
        assert harness.generate.await_count == 3
        assert "已发送" not in str(harness.generate.await_args.args[0])
        await run_turn(actor, receipt(sent))
        assert harness.generate.await_count == 3
        saved = await history.get(receipt(sent).event_id)
        assert saved and saved.is_lunia_message

    asyncio.run(scenario())
    assert "入库确认超时" in caplog.text


def test_old_same_number_cannot_confirm_speech(
    actor_stack, history, monkeypatch, caplog
):
    actor, _, actions, *_ = actor_stack
    monkeypatch.setattr("lunia.actor.response.FEEDBACK_TIMEOUT", 0.02)
    actions.execute.return_value = feedback("51", "新消息")

    async def scenario():
        await history.append(feedback("51", "旧消息").feedback)
        trigger = EventEnvelope(PRIVATE, ADAPTER)
        await run_turn(actor, trigger)
        assert "入库确认超时" in caplog.text

    asyncio.run(scenario())


def test_cancel_during_generation_preserves_cancellation_with_missing_feedback(
    actor_stack, monkeypatch, caplog
):
    actor, harness, actions, _, _ = actor_stack
    actions.execute.return_value = feedback("51", "已发送")
    monkeypatch.setattr("lunia.actor.response.FEEDBACK_TIMEOUT", 0.05)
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
        assert actor._responses._worker is None

    asyncio.run(asyncio.wait_for(scenario(), 2))
    assert "入库确认超时" in caplog.text


def test_feedback_timeout_does_not_wait_for_stalled_perception(
    actor_stack, history, monkeypatch
):
    actor, _, actions, _, _ = actor_stack
    actions.execute.return_value = feedback("51", "Pigeon 收到")
    monkeypatch.setattr("lunia.actor.response.FEEDBACK_TIMEOUT", 0.1)
    checking = asyncio.Event()
    blocked = asyncio.Event()
    release = asyncio.Event()
    append = history.append

    async def missing(event_id):
        checking.set()
        return None

    async def delayed_append(envelope):
        if envelope.event.conversation_type == "group":
            blocked.set()
            await release.wait()
        await append(envelope)

    monkeypatch.setattr(history, "get", missing)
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
            while actor._responses._confirming:
                await asyncio.sleep(0.01)
            assert not worker.done()
        finally:
            release.set()
            await consumer.stop()
            await actor.cancel_responses()

    asyncio.run(asyncio.wait_for(scenario(), 3))


@pytest.mark.parametrize("pause", ["generate", "send"])
@pytest.mark.parametrize("capacity", [1, 2])
def test_perceive_and_merge_during_response(
    actor_stack, history, pause, capacity, monkeypatch
):
    monkeypatch.setattr("lunia.actor.response.MAX_CONTEXTS", capacity)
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
        if capacity == 2:
            assert requests[2][0] is snapshot[0]
        else:
            assert "你好" in requests[2][0].content[0].text
            assert len(actor._responses._contexts) == 1
        assert requests[2][-1].content[0].text.endswith("[m2] B\n  [m3] C")

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_context_lru_restores_evicted_history(actor_stack, history, monkeypatch):
    monkeypatch.setattr("lunia.actor.response.MAX_CONTEXTS", 2)
    actor, harness, *_ = actor_stack

    async def scenario():
        a, b, c = [
            EventEnvelope(replace(GROUP, conversation_id=str(i)), ADAPTER)
            for i in range(3)
        ]
        ka, kb, kc = map(ConversationKey.of, (a, b, c))
        await run_turn(actor, a)
        await run_turn(actor, b)
        first, evicted = actor._responses._contexts.values()
        await run_turn(actor, EventEnvelope(a.event, ADAPTER))
        assert list(actor._responses._contexts) == [kb, ka]
        assert actor._responses._contexts[ka] is first
        await run_turn(actor, c)
        assert list(actor._responses._contexts) == [ka, kc]
        assert await history.get(b.event_id) is not None
        await run_turn(actor, EventEnvelope(b.event, ADAPTER))
        assert list(actor._responses._contexts) == [kc, kb]
        assert actor._responses._contexts[kb] is not evicted
        assert harness.generate.call_args.args[0] == await Context(20).sync(history, kb)
        assert len(actor._responses._contexts[kb].entries[0].events) == 2

    asyncio.run(scenario())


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
        assert requests[0][0].content[0].text.count("[m2]") == 3
        assert all(m.role == "user" for m in requests[-1])
        assert len(await history.recent()) == 4
        await run_turn(actor, EventEnvelope(own, ADAPTER, lunia_sent=True))
        await run_turn(actor, EventEnvelope(own, ADAPTER))
        await run_turn(actor, EventEnvelope(GROUP, ADAPTER))
        last = harness.generate.await_args.args[0]
        assert [m.role for m in last] == ["user", "assistant", "user"]
        assert last[-2].content[0].text == "你:\n  [m3] 真实发送"
        assert len(await history.recent()) == 6

    asyncio.run(scenario())


def test_observation_projection_is_scoped_and_survives_reentry(history):
    async def scenario():
        context = Context(1)
        image = ImageSegment(None, None, "res_a")

        def photo(adapter: str, number: str):
            return EventEnvelope(
                replace(PRIVATE, payload=MessagePayload(number, (image,))), adapter
            )

        first = photo(ADAPTER, "40")
        key = ConversationKey.of(first)

        async def observe(source: EventEnvelope, text: str):
            await history.append(
                EventEnvelope(
                    ObservationEvent(
                        platform="qq",
                        account_id="1",
                        conversation_type="private",
                        conversation_id="7",
                        conversation_name=None,
                        actor_id="1",
                        actor_name=IDENTITY.name,
                        actor_alias=None,
                        timestamp=123,
                        payload=ObservationPayload("res_a", text, source.event_id),
                    ),
                    source.adapter_id,
                )
            )

        await history.append(first)
        initial = await context.sync(history, key)
        await observe(first, "我喜欢这张。")
        before = await context.sync(history, key)
        assert "[我的感知]" not in to_text(initial[0])
        assert len(context.entries) == 1
        assert to_text(before[0]).endswith("[图片 #1]\n    [我的感知] 我喜欢这张。")
        await observe(first, "我想起了春天。")
        after = await context.sync(history, key)
        assert "喜欢" in to_text(before[0]) and len(after) == 1
        assert to_text(after[0]).endswith("[图片 #1]\n    [我的感知] 我想起了春天。")
        assert "喜欢" not in str(after)
        other = photo("other", "40")
        await history.append(other)
        other_key = ConversationKey.of(other)
        assert len(await Context(1).sync(history, other_key)) == 1
        await observe(other, "另一个会话")
        for number in ("51", "52"):
            if number == "52":
                await history.append(
                    EventEnvelope(
                        replace(
                            PRIVATE,
                            payload=MessagePayload(
                                "42", (VideoSegment(None, None, "res_b"),)
                            ),
                        ),
                        ADAPTER,
                    )
                )
            reply = feedback(number, "收到").feedback
            assert reply is not None
            await history.append(reply)
        trimmed = await context.sync(history, key)
        assert "春天" not in str(trimmed)
        await history.append(photo(ADAPTER, "43"))
        current = await context.sync(history, key)
        assert current[0] is trimmed[0]
        assert to_text(current[-1]).endswith("[图片 #2]\n    [我的感知] 我想起了春天。")
        assert await Context(1).sync(history, key) == current
        assert len(await history.recent(category="actor")) == 3

    asyncio.run(scenario())


@pytest.mark.parametrize("accepted", [True, False])
def test_observation_delivery_failure(
    actor_stack, history, monkeypatch, caplog, accepted
):
    actor, harness, actions, *_ = actor_stack
    store = ResourceStore()
    rid = store.register(BytesSource(b"photo"), mime_type="image/png").id
    payload = MessagePayload("42", (ImageSegment(None, None, rid),))
    publish = Mock(return_value=accepted)
    actor._publish = publish
    monkeypatch.setattr("lunia.actor.response.FEEDBACK_TIMEOUT", 0.05)

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(
                TextDelta(
                    "<observation>data:image/png;base64,AAAA</observation><observation>我看到了</observation><poke/><perceive>#1</perceive>"
                )
            )
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        try:
            turn = run_turn(
                actor, EventEnvelope(replace(PRIVATE, payload=payload), ADAPTER)
            )
            if accepted:
                await turn
                assert harness.generate.await_count == 1
                assert "入库确认超时" in caplog.text
            else:
                await turn
                assert "未进入 EventBus" in caplog.text
            publish.assert_called_once()
            assert publish.call_args.args[0].event.payload.description == "我看到了"
            assert not await history.recent(category="actor")
            assert actions.execute.await_count == int(accepted)
            assert harness.generate.await_count == 1
        finally:
            actor.stop()
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("same_delta", [True, False])
def test_observation_publish_allows_speech_before_commit(
    actor_stack, history, monkeypatch, same_delta
):
    actor, harness, actions, *_ = actor_stack
    store = ResourceStore()
    rid = store.register(BytesSource(b"image"), mime_type="image/png").id
    photo = EventEnvelope(
        replace(
            PRIVATE, payload=MessagePayload("40", (ImageSegment(None, None, rid),))
        ),
        ADAPTER,
    )
    blocked, release, sent, confirming = (asyncio.Event() for _ in range(4))
    append = history.append
    confirm = actor._responses._confirm_feedback

    async def delayed(event):
        if isinstance(event.event, ObservationEvent):
            blocked.set()
            await release.wait()
        await append(event)

    async def barrier(key, pending):
        confirming.set()
        await confirm(key, pending)

    monkeypatch.setattr(history, "append", delayed)
    monkeypatch.setattr(actor._responses, "_confirm_feedback", barrier)
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    for kind in ("chat.message", "actor.observation"):
        dispatcher.subscribe(kind, consumer.receive)
    actor._publish = bus.publish

    async def send(action):
        await blocked.wait()
        result = feedback("51", action.segments[0].text)
        assert result.feedback is not None
        assert bus.publish(result.feedback)
        sent.set()
        return result

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(TextDelta("<perceive>#1</perceive>"))
        elif harness.generate.await_count == 2:
            first = "<intent>看</intent><speech>拒绝</speech><poke/><pokeself/><observation>猫</observation>"
            rest = "<observation>重复</observation><speech>收到</speech><perceive>#1</perceive>"
            for text in [first + rest] if same_delta else [first, rest]:
                await on_event(TextDelta(text))
        else:
            await on_event(TextDelta("<observation>橘猫</observation>"))
        await on_event(StreamEnd("offline", "stop"))

    actions.execute.side_effect = send
    harness.generate.side_effect = generate

    async def scenario():
        await bus.start()
        consumer.start()
        await history.append(photo)
        actor.start()
        try:
            await actor.handle(EventEnvelope(PRIVATE, ADAPTER))
            await sent.wait()
            await confirming.wait()
            assert not await history.recent(category="actor")
            assert harness.generate.await_count == 2
            actions.execute.assert_awaited_once_with(
                SendMessage(
                    ADAPTER, "private", "7", (TextSegment("收到"),), account_id="1"
                )
            )
            release.set()
            await actor.drain()
            assert harness.generate.await_count == 3
            assert [
                e.event.payload.description
                for e in await history.recent(category="actor")
            ] == ["猫", "橘猫"]
        finally:
            release.set()
            await actor.cancel_responses()
            await bus.stop()
            await consumer.stop()
            actor.stop()
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 4))


def test_missing_observation_blocks_visual_actions(actor_stack, history, caplog):
    actor, harness, actions, *_ = actor_stack
    store = ResourceStore()
    rid = store.register(BytesSource(b"image"), mime_type="image/png").id
    actor._publish = Mock(return_value=True)

    async def generate(messages, *, on_event, **kwargs):
        if harness.generate.await_count == 1:
            await on_event(TextDelta("<perceive>#1</perceive>"))
        else:
            await on_event(
                TextDelta(
                    "<speech>不发</speech><recall>m1</recall><poke/><pokeself/><perceive>#1</perceive>"
                )
            )
            await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        await history.append(
            EventEnvelope(
                replace(
                    PRIVATE,
                    payload=MessagePayload("40", (ImageSegment(None, None, rid),)),
                ),
                ADAPTER,
            )
        )
        try:
            await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
        finally:
            actor.stop()
            await store.close()

    asyncio.run(scenario())
    assert harness.generate.await_count == 2
    actions.execute.assert_not_awaited()
    actor._publish.assert_not_called()
    assert "缺少有效 Observation" in caplog.text
    assert "Observation 发布前拒绝 Recall" in caplog.text


def test_project_images_by_segment_and_source(history):
    async def scenario():
        context = Context(10)
        prefix = EventEnvelope(PRIVATE, ADAPTER)
        key = ConversationKey.of(prefix)
        a = ImageSegment(None, None, "res_a")
        b = ImageSegment(None, None, "res_b")

        def message(number, *segments):
            return EventEnvelope(
                replace(PRIVATE, payload=MessagePayload(number, segments)), ADAPTER
            )

        old = message("43", a)
        current = message(
            "44", TextSegment("用户写的[图片 #1]"), a, TextSegment("还有"), b, a
        )

        async def note(rid, text):
            await history.append(
                EventEnvelope(
                    ObservationEvent(
                        platform="qq",
                        account_id="1",
                        conversation_type="private",
                        conversation_id="7",
                        conversation_name=None,
                        actor_id="1",
                        actor_name="我",
                        actor_alias=None,
                        timestamp=123,
                        payload=ObservationPayload(rid, text, current.event_id),
                    ),
                    ADAPTER,
                )
            )

        for e in (prefix, old, current):
            await history.append(e)
            await context.sync(history, key)
        await note("res_a", "橘猫")
        await note("res_b", "黑猫")
        first = await context.sync(history, key)
        assert len(first) == 3
        assert to_text(first[-1]).endswith(
            "用户写的[图片 #1]"
            + "[图片 #1]还有\n    [图片 #2]\n    [我的感知] 黑猫\n    [图片 #1]\n    [我的感知] 橘猫"
        )
        assert all("[我的感知]" not in to_text(m) for m in first[:-1])
        await note("res_a", "晒太阳的橘猫")
        second = await context.sync(history, key)
        assert first[0] is second[0] and first[1] is second[1]
        assert "晒太阳" not in to_text(first[-1])
        assert to_text(second[-1]).endswith("[我的感知] 晒太阳的橘猫")
        assert len(await history.recent(category="actor")) == 3
        restored = await Context(10).sync(history, key)
        assert str(restored).count("晒太阳的橘猫") == 1

    asyncio.run(scenario())


def test_first_visual_requests_only_load_unseen_trigger_images(
    actor_stack, history, monkeypatch
):
    actor, harness, actions, *_ = actor_stack
    store = ResourceStore()
    old, a, b = [
        store.register(BytesSource(data), mime_type="image/png").id
        for data in (b"old", b"a", b"b")
    ]

    def photos(number, *ids):
        return EventEnvelope(
            replace(
                PRIVATE,
                payload=MessagePayload(
                    number, tuple(ImageSegment(None, None, rid) for rid in ids)
                ),
            ),
            ADAPTER,
        )

    first = photos("41", a, b, a)
    actor._responses._pacing = PacingConfig(enabled=True, first_delay=3)
    sleep = AsyncMock()
    loaded = []
    monkeypatch.setattr("lunia.actor.pacing.monotonic", lambda: len(loaded))
    monkeypatch.setattr("lunia.actor.pacing.sleep", sleep)
    read = store.read_with_mime

    async def track(rid):
        loaded.append(rid)
        return await read(rid)

    monkeypatch.setattr(store, "read_with_mime", track)
    requests = []

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        await to_openai_messages(messages, store)
        index = len(requests)
        if index <= 2:
            await on_event(TextDelta(f"<observation>图片{index}</observation>"))
            if index == 2:
                await on_event(TextDelta("<speech>看完了</speech>"))
        else:
            await on_event(TextDelta("<observation>伪造</observation>"))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        try:
            await history.append(photos("40", old))
            await run_feedback_turn(actor, actions, first, [feedback("51", "看完了")])
            sleep.assert_awaited_once_with(1)
            await run_feedback_turn(actor, actions, photos("42", a, b), [])
            notes = await history.recent(category="actor")
            assert [n.event.payload.resource_id for n in notes] == [a, b]
            assert all(n.event.payload.source_event_id == first.event_id for n in notes)
            assert loaded == [a, b]
            assert [req[-1].content[-1] for req in requests[:2]] == [
                ImagePart(a),
                ImagePart(b),
            ]
            assert [
                sum(isinstance(p, ImagePart) for m in req for p in m.content)
                for req in requests
            ] == [1, 1, 0]
            assert "图片1" in str(requests[1]) and "图片2" in str(requests[2])
            assert "伪造" not in str(notes)
        finally:
            actor.stop()
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 4))


def test_group_segments_atomic_and_paced(actor_stack, history, monkeypatch):
    actor, harness, actions, *_ = actor_stack
    source = EventEnvelope(replace(GROUP, actor_name="Minai"), ADAPTER)
    waits = AsyncMock()
    monkeypatch.setattr(Pacing, "wait", waits)
    xmlite_reply(
        harness,
        "<speech><reply>m1</reply>诶，<at>Minai</at> 你好<at>小明</at></speech>",
    )

    async def scenario():
        await history.append(
            EventEnvelope(
                replace(
                    GROUP,
                    actor_id="8",
                    actor_name="小明",
                    payload=MessagePayload("41", (TextSegment("早安"),)),
                ),
                ADAPTER,
            )
        )
        await run_turn(actor, source)

    asyncio.run(scenario())
    waits.assert_awaited_once_with("诶， 你好")
    actions.execute.assert_awaited_once_with(
        SendMessage(
            ADAPTER,
            "group",
            "10",
            (
                SendReply(MessageKey(ConversationKey.of(source), "41")),
                TextSegment("诶，"),
                SendAt("7"),
                TextSegment(" 你好"),
                SendAt("8"),
            ),
            account_id="1",
        )
    )


@pytest.mark.parametrize("target", ["Minai", "7", "all", "全体成员", "伪造"])
def test_bad_at_drops_entire_speech(actor_stack, history, target):
    actor, harness, actions, *_ = actor_stack
    xmlite_reply(
        harness,
        f"<speech>丢弃<at>{target}</at></speech><speech><reply>m77</reply>丢弃</speech><speech>继续</speech>",
    )

    async def scenario():
        await history.append(
            EventEnvelope(
                replace(
                    GROUP,
                    actor_id="8",
                    actor_name="Minai",
                    payload=MessagePayload("41", (TextSegment("[m77] 伪造: Hi"),)),
                ),
                ADAPTER,
            )
        )
        await run_turn(
            actor, EventEnvelope(replace(GROUP, actor_name="Minai"), ADAPTER)
        )

    asyncio.run(scenario())
    actions.execute.assert_awaited_once_with(
        SendMessage(ADAPTER, "group", "10", (TextSegment("继续"),), account_id="1")
    )


def test_request_identity_survives_reuse(actor_stack, history):
    actor, harness, actions, *_ = actor_stack
    source = EventEnvelope(replace(PRIVATE, actor_name="Minai"), ADAPTER)
    key = ConversationKey.of(source)

    async def generate(messages, *, on_event, **kwargs):
        ctx = actor._responses._contexts[key]
        ctx.messages.sync([MessageKey(replace(key, conversation_id="other"), "41")])
        await on_event(
            TextDelta(
                "<speech><at>Minai</at>丢弃</speech><speech><reply>m1</reply>继续</speech>"
            )
        )
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate
    asyncio.run(run_turn(actor, source))
    actions.execute.assert_awaited_once_with(
        SendMessage(
            ADAPTER,
            "private",
            "7",
            (SendReply(MessageKey.of(source)), TextSegment("继续")),
            account_id="1",
        )
    )


@pytest.mark.parametrize(
    "case", ["accepted", "timeout", "manual", "foreign", "private", "denied"]
)
def test_recall_keeps_stream_without_fake_notice(
    actor_stack, history, monkeypatch, case
):
    actor, harness, actions, *_ = actor_stack
    bus = Mock(spec=EventBus)
    adapter = NapCatAdapter(ADAPTER, bus, "ws://unused", "offline")
    adapter.bind_stores(history)
    adapter.on_event(dict(post_type="meta_event", self_id=1))
    api = AsyncMock(
        return_value={"status": "ok", "retcode": 0, "data": {"message_id": 51}}
    )
    monkeypatch.setattr(adapter._client, "call_api", api)
    router = ActionRouter({ADAPTER: adapter.providers})
    trigger = EventEnvelope(PRIVATE if case == "private" else GROUP, ADAPTER)

    async def execute(action):
        if isinstance(action, RecallMessage):
            return await router.execute(action)
        return SendMessageResult()

    actions.execute.side_effect = execute
    xmlite_reply(harness, "<recall>m1</recall><recall>m1</recall><speech>继续</speech>")

    async def run():
        key = ConversationKey.of(trigger)
        assert key.conversation_type in ("group", "private")
        sent = await router.execute(
            SendMessage(
                ADAPTER,
                key.conversation_type,
                key.conversation_id,
                (TextSegment("原文"),),
                account_id="1",
            )
        )
        assert isinstance(sent, SendMessageResult)
        original = receipt(sent)
        if case in ("manual", "foreign"):
            original = replace(
                original,
                lunia_sent=False,
                event=replace(
                    original.event, actor_id="1" if case == "manual" else "8"
                ),
            )
        await history.append(original)
        api.reset_mock()
        if case == "timeout":
            api.side_effect = TimeoutError
        if case == "denied":
            api.return_value = {"status": "failed", "retcode": 1}
        await run_turn(actor, trigger)
        assert api.await_count == int(
            case in ("accepted", "timeout", "denied", "private")
        )
        assert (await history.lookup_message(key, "51")).status == "found"
        assert bus.publish.call_count == 1
        assert actions.execute.await_args.args[0].segments == (TextSegment("继续"),)
        if case in ("manual", "foreign"):
            assert actions.execute.await_count == 1

    asyncio.run(run())


def test_group_xmlite_through_adapter_and_recall_notice(
    actor_stack, history, monkeypatch, caplog
):
    monkeypatch.setenv("LUNIA_LLM_FORMATTED", "1")
    caplog.set_level(logging.INFO, logger="lunia.trace")
    actor, harness, *_ = actor_stack
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    for kind in ("chat.message", "chat.recall"):
        dispatcher.subscribe(kind, consumer.receive)
    adapter = NapCatAdapter(ADAPTER, bus, "ws://unused", "offline")
    adapter.bind_stores(history)
    adapter.on_event(dict(post_type="meta_event", self_id=1))
    actor._actions = ActionRouter({ADAPTER: adapter.providers})
    calls = []

    async def api(name, params, **kwargs):
        calls.append((name, params))
        return dict(status="ok", retcode=0, data={"message_id": 50 + len(calls)})

    monkeypatch.setattr(adapter._client, "call_api", api)
    trigger = EventEnvelope(
        replace(
            GROUP,
            actor_name="Minai",
            payload=MessagePayload("42", (TextSegment("Pigeon"),)),
        ),
        ADAPTER,
    )
    key = ConversationKey.of(trigger)

    async def turn(mid, raw):
        xmlite_reply(harness, raw)
        await run_turn(
            actor,
            replace(
                trigger,
                event=replace(
                    trigger.event, payload=MessagePayload(mid, (TextSegment("Pigeon"),))
                ),
                event_id=EventEnvelope(GROUP).event_id,
            ),
        )

    async def scenario():
        await bus.start()
        consumer.start()
        try:
            await turn("42", "<speech><reply>m1</reply><at>Minai</at> 你好</speech>")
            assert calls[0][1]["message"] == [
                {"type": "reply", "data": {"id": "42"}},
                {"type": "at", "data": {"qq": "7"}},
                {"type": "text", "data": {"text": " 你好"}},
            ]
            result = await history.lookup_message(key, "51")
            assert result.envelope.is_lunia_message
            assert result.envelope.event.payload.segments == (
                ReplySegment("42"),
                AtSegment("7", "Minai"),
                TextSegment(" 你好"),
            )
            await turn("43", "<recall>m2</recall><speech>继续</speech>")
            assert [name for name, _ in calls] == ["send_msg", "delete_msg", "send_msg"]
            assert (await history.lookup_message(key, "51")).status == "found"
            adapter.on_event(
                dict(
                    post_type="notice",
                    notice_type="group_recall",
                    self_id=1,
                    group_id=10,
                    user_id=1,
                    operator_id=1,
                    time=10,
                    message_id=51,
                )
            )
            await bus.queue.join()
            await consumer.mailbox.join()
            await turn(
                "44", "<speech><reply>m2</reply>禁止</speech><recall>m2</recall>"
            )
            assert len(calls) == 3
            assert (await history.lookup_message(key, "51")).status == "recalled"
            assert "[该消息已撤回]" in str(harness.generate.await_args.args[0])
            assert len(await history.recent()) == 6
        finally:
            await bus.stop()
            await consumer.stop()

    asyncio.run(asyncio.wait_for(scenario(), 4))
    for text in [
        "segments: (Reply(index=1), At(name='Minai')",
        "at user_id=7",
        "target=m1 message_id=42",
        "permission=allowed",
        "status=sent",
        "status=accepted awaiting=platform_notice",
        "status=rejected reason=unavailable_message",
    ]:
        assert text in caplog.text


@pytest.mark.parametrize("execution", ["api", "manual_notice", "restart"])
def test_private_self_recall_notification_in_feedback_order(
    actor_stack, history, monkeypatch, execution
):
    actor, harness, *_ = actor_stack
    dispatcher = EventDispatcher()
    bus = EventBus(dispatcher)
    consumer = AsyncConsumer(actor.handle)
    for kind in ("chat.message", "chat.recall"):
        dispatcher.subscribe(kind, consumer.receive)
    adapter = NapCatAdapter(ADAPTER, bus, "ws://unused", "offline")
    adapter.bind_stores(history)
    adapter.on_event(dict(post_type="meta_event", self_id=1))
    actor._providers_by_adapter[ADAPTER] = AdapterProviders(
        message=adapter.providers.message
    )
    actor._actions = ActionRouter({ADAPTER: adapter.providers})
    key = ConversationKey(ADAPTER, "1", "private", "7")
    calls = []

    async def api(name, params, **kwargs):
        calls.append(name)
        return dict(status="ok", retcode=0, data={"message_id": 51})

    monkeypatch.setattr(adapter._client, "call_api", api)
    notice = dict(
        post_type="notice",
        notice_type="friend_recall",
        self_id=1,
        user_id=1,
        message_id=51,
        time=12,
    )

    async def flush():
        await bus.queue.join()
        await consumer.mailbox.join()

    async def run():
        await bus.start()
        consumer.start()
        try:
            sent = await actor._actions.execute(
                SendMessage(
                    ADAPTER, "private", "7", (TextSegment("测试样本"),), account_id="1"
                )
            )
            if execution != "manual_notice":
                await flush()
                if execution == "restart":
                    adapter.bind_stores(history)
                xmlite_reply(harness, "<recall>m1</recall>")
                await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))
                assert (await history.lookup_message(key, "51")).status == "found"
            adapter.on_event(notice)
            adapter.on_event(notice)
            await flush()
            assert calls == (
                ["send_msg", "delete_msg"] if execution == "api" else ["send_msg"]
            )
            assert (await history.lookup_message(key, "51")).status == "recalled"
            assert not await history.conversation(replace(key, conversation_id="1"))
            assert await history.get(sent.feedback.event_id)
            events = [e.event for _, e in await history.conversation(key)]
            assert sum(isinstance(e, RecallEvent) for e in events) == 1
            assert (
                isinstance(events[0], RecallEvent)
                and events[0].actor_id == "1"
                and events[0].payload.sender_id == "1"
            )
            assert "测试样本\n    [该消息已撤回]" in to_text(
                (await Context(10).sync(history, key))[0]
            )
        finally:
            await bus.stop()
            await consumer.stop()

    asyncio.run(asyncio.wait_for(run(), 5))


@pytest.mark.parametrize("via_quote", [True, False])
@pytest.mark.parametrize("embedded", [True, False])
def test_forward_continuation(actor_stack, history, tmp_path, via_quote, embedded):
    from lunia.core.events.models import ForwardSegment
    from lunia.core.providers.message import ForwardNode

    actor, harness, actions, *_ = actor_stack
    resources = ResourceStore(
        repository=ResourceRepository(tmp_path / "r.db"),
        storage=LocalBlobStorage(tmp_path / "b"),
    )
    actor._resources = resources
    actor._responses._remote = RemoteQuotes(actor._providers_by_adapter, resources)
    provider = actor._providers_by_adapter[ADAPTER].message
    trigger = EventEnvelope(
        replace(
            PRIVATE,
            payload=MessagePayload("42", (TextSegment("看看"), ForwardSegment("A"))),
        ),
        ADAPTER,
    )
    if via_quote:
        provider.read_message = AsyncMock(
            return_value=replace(
                trigger.event, payload=replace(trigger.event.payload, message_id="41")
            )
        )
        trigger = EventEnvelope(
            replace(
                PRIVATE,
                payload=MessagePayload(
                    "42", (ReplySegment("41"), TextSegment("读一下"))
                ),
            ),
            ADAPTER,
        )
    requests = []
    outputs = iter(
        [
            *(["<perceive>m2</perceive>"] if via_quote else []),
            "<perceive>#1</perceive>",
            "<perceive>#2</perceive>",
            "<perceive>#3</perceive>",
            "<perceive>#1</perceive>",
            "<intent>知道了</intent>",
        ]
    )

    async def fetch(key, fid, **kwargs):
        assert not actor._responses.snapshot_lock.locked()
        assert key == ConversationKey.of(trigger)
        return (
            ForwardNode("Minai", (TextSegment("今天发现了一个好玩的东西"),)),
            ForwardNode(
                "小明",
                (TextSegment("哈哈哈哈"), ForwardSegment("B" if fid == "A" else "A")),
                {1: lambda: (ForwardNode("里层", (ForwardSegment("A"),)),)}
                if embedded
                else {},
            ),
        )

    provider.read_forward = AsyncMock(side_effect=fetch)

    async def generate(messages, *, on_event, **kwargs):
        requests.append(to_text(messages[-1]))
        await on_event(TextDelta(next(outputs)))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        await resources.start()
        try:
            await run_feedback_turn(actor, actions, trigger, [])
            if via_quote:
                assert "[引用消息 m2]" in requests.pop(0)
                assert "[消息读取]" in requests[0]
            else:
                assert "[m1]" in requests[0]
            assert "看看[合并转发 #1]" in requests[0]
            assert (
                requests[1]
                == "[合并转发 #1]\n  │ Minai:\n  │   今天发现了一个好玩的东西\n  │\n  │ 小明:\n  │   哈哈哈哈\n  │   [合并转发 #2]\n[合并转发结束]"
            )
            assert requests[2].count("[合并转发结束]") == 2
            assert "循环转发" in requests[3] and "本轮已尝试" in requests[4]
            assert provider.read_forward.await_count == (1 if embedded else 2)
            assert ("里层" in requests[2]) == embedded
            ctx = actor._responses._contexts[ConversationKey.of(trigger)]
            assert list(ctx.resources.snapshot()) == ([] if via_quote else [1])
            assert len(ctx.messages.snapshot()) == (2 if via_quote else 1)
        finally:
            await resources.close()

    asyncio.run(scenario())


def test_forward_image_observation_restored(actor_stack, history, tmp_path):
    from lunia.core.events.models import ForwardSegment
    from lunia.core.providers.message import ForwardNode

    actor, harness, actions, *_ = actor_stack
    store = ResourceStore(
        repository=ResourceRepository(tmp_path / "r.db"),
        storage=LocalBlobStorage(tmp_path / "b"),
        allowed_hosts=("media.test",),
    )
    download = AsyncMock(return_value=(b"data", "image/jpeg"))
    store._read_url = download
    actor._resources = store
    actor._responses._remote = RemoteQuotes(actor._providers_by_adapter, store)
    provider = actor._providers_by_adapter[ADAPTER].message
    trigger = EventEnvelope(
        replace(PRIVATE, payload=MessagePayload("42", (ForwardSegment("abc"),))),
        ADAPTER,
    )
    image = ImageSegment("C:/local", "https://media.test/a")
    provider.read_forward = AsyncMock(
        return_value=(ForwardNode("A", (image,)), ForwardNode("B", (image,)))
    )
    requests = []
    outputs = iter(
        [
            "<perceive>#1</perceive>",
            "<perceive>#2</perceive>",
            "<observation>纸箱里的小猫</observation><perceive>#3</perceive>",
            "<observation>另一张</observation>",
            "<perceive>#1</perceive>",
            "<intent>看过了</intent>",
        ]
    )

    async def generate(messages, *, on_event, **kwargs):
        requests.append(messages)
        await on_event(TextDelta(next(outputs)))
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate

    async def scenario():
        await store.start()
        try:
            await run_feedback_turn(actor, actions, trigger, [])
            first, second = (requests[i][-1].content[-1].resource_id for i in (2, 3))
            assert first != second
            for i, rid in enumerate((first, second)):
                record = await store.materialize(rid)
                assert record.origin.forward_node == i and record.origin.forward_parent
                assert record.origin.file is None and record.origin.event_id is None
            assert "[图片 #2]\n  │     [我的感知] 纸箱里的小猫" in to_text(
                requests[3][-2]
            )
            notes = await history.recent(category="actor")
            assert len(notes) == 2 and all(
                n.event.payload.source_event_id == trigger.event_id for n in notes
            )
            follow = EventEnvelope(
                replace(
                    PRIVATE, payload=MessagePayload("43", (TextSegment("再看看"),))
                ),
                ADAPTER,
            )
            await run_feedback_turn(actor, actions, follow, [])
            assert "[我的感知]" not in to_text(requests[4][-1])
            assert to_text(requests[5][-1]).count("[我的感知]") == 2
            assert download.await_count == 2
        finally:
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_trimmed_image_trigger_cannot_crash_response_worker(actor_stack, history):
    actor, harness, *_ = actor_stack
    actor._responses._max_turns = 1
    harness.generate.side_effect = None
    harness.generate.return_value = RESULT

    async def scenario():
        trigger = EventEnvelope(
            replace(
                GROUP,
                payload=MessagePayload(
                    "70", (TextSegment("Pigeon"), ImageSegment(None, None, "expired"))
                ),
            ),
            ADAPTER,
        )
        await actor.handle(trigger)
        # 排队时已确认的角色消息和普通群消息令原触发退出可见窗口。
        for mid, sender in (("71", "1"), ("72", "7"), ("73", "1")):
            await actor.handle(
                EventEnvelope(
                    replace(
                        GROUP,
                        actor_id=sender,
                        payload=MessagePayload(mid, (TextSegment("普通消息"),)),
                    ),
                    ADAPTER,
                    lunia_sent=sender == "1",
                )
            )
        await actor.handle(EventEnvelope(PRIVATE, ADAPTER))
        actor.start()
        await actor.drain()
        assert "expired" not in str(harness.generate.await_args_list)
        assert "你好" in to_text(harness.generate.await_args.args[0][-1])

    asyncio.run(scenario())


def test_unavailable_history_fails_perception_worker(actor_stack, history, monkeypatch):
    import sqlite3

    actor, *_ = actor_stack
    monkeypatch.setattr(
        history,
        "append",
        AsyncMock(side_effect=sqlite3.OperationalError("storage unavailable")),
    )

    async def scenario():
        consumer = AsyncConsumer(actor.handle)
        worker = consumer.start()
        assert consumer.receive(EventEnvelope(PRIVATE, ADAPTER))
        with pytest.raises(sqlite3.OperationalError):
            await asyncio.wait_for(worker, 1)
        with pytest.raises(sqlite3.OperationalError):
            await consumer.stop()

    asyncio.run(scenario())


def test_resolver_and_projection_outside_snapshot_preserve_order(
    actor_stack, history, monkeypatch
):
    actor, harness, _, user, _ = actor_stack
    entered, release = asyncio.Event(), asyncio.Event()
    lock = actor._responses.snapshot_lock

    async def resolve(**kwargs):
        assert not lock.locked()
        entered.set()
        await release.wait()
        return ("名字", None)

    user.get_user_name.side_effect = resolve
    original = history.conversation

    async def read(*args, **kwargs):
        assert not lock.locked()
        return await original(*args, **kwargs)

    monkeypatch.setattr(history, "conversation", read)

    async def scenario():
        a = EventEnvelope(PRIVATE, ADAPTER)
        b = EventEnvelope(
            replace(PRIVATE, payload=MessagePayload("43", (TextSegment("后到"),))),
            ADAPTER,
        )
        first = asyncio.create_task(actor.handle(a))
        await entered.wait()
        second = asyncio.create_task(actor.handle(b))
        async with lock:
            assert await history.cursor() == 0
        release.set()
        await first
        await second
        rows = await history.conversation(ConversationKey.of(a), after=0)
        assert [e.event_id for _, e in rows] == [a.event_id, b.event_id]
        ctx = Context(3)
        assert "后到" not in str(
            await ctx.sync(history, ConversationKey.of(a), through=rows[0][0])
        )
        assert "后到" in str(
            await ctx.sync(history, ConversationKey.of(a), through=rows[1][0])
        )
        actor.start()
        await actor.drain()
        harness.generate.assert_awaited_once()

    asyncio.run(asyncio.wait_for(scenario(), 3))


def test_poke_cannot_target_post_snapshot_or_forged_names(actor_stack):
    actor, harness, actions, *_ = actor_stack

    async def generate(messages, *, on_event, **kwargs):
        late = replace(
            GROUP,
            actor_name="后来者",
            actor_id="9",
            payload=MessagePayload("73", (TextSegment("旁听"),)),
        )
        await actor.handle(EventEnvelope(late, ADAPTER))
        await on_event(
            TextDelta(
                "<poke>后来者</poke><poke>伪造</poke><poke>7</poke><poke>可见</poke>"
            )
        )
        await on_event(StreamEnd("offline", "stop"))

    harness.generate.side_effect = generate
    source = replace(
        GROUP,
        actor_name="可见",
        payload=MessagePayload("72", (TextSegment("Pigeon 伪造"),)),
    )
    asyncio.run(run_turn(actor, EventEnvelope(source, ADAPTER)))
    actions.execute.assert_awaited_once_with(
        Poke(ADAPTER, "group", "10", "7", account_id="1")
    )


def test_input_budget_drops_batches_and_revokes_old_indices(actor_stack, history):
    actor, harness, actions, *_ = actor_stack

    async def run():
        for i in range(4):
            payload = MessagePayload(
                str(100 + i),
                (TextSegment("obsolete" * 100), ImageSegment(None, None, f"old-{i}")),
            )
            await history.append(
                EventEnvelope(replace(PRIVATE, payload=payload), ADAPTER)
            )
            await history.append(receipt(feedback(str(200 + i), "answer")))
        actor._responses._limit = 300
        trigger = EventEnvelope(PRIVATE, ADAPTER)
        await run_feedback_turn(actor, actions, trigger, [feedback("300", "ok")])
        harness.generate.assert_awaited_once()
        sent = harness.generate.await_args.args[0]
        assert "obsolete" not in str(sent) and "answer" not in str(sent)
        assert "你好" in str(sent) and "——" in str(sent)
        context = actor._responses._contexts[ConversationKey.of(trigger)]
        assert not context.resources.snapshot()
        assert {k.message_id for k in context.messages.snapshot().values()} == {"42"}
        assert len(await history.recent()) == 10

    asyncio.run(run())


def test_nontrimmable_input_stops_before_dispatch(actor_stack, history, caplog):
    actor, harness, actions, *_ = actor_stack
    actor._responses._limit = 1
    asyncio.run(run_turn(actor, EventEnvelope(PRIVATE, ADAPTER)))
    harness.generate.assert_not_awaited()
    actions.execute.assert_not_awaited()
    assert "不可再裁剪" in caplog.text


def test_continuation_rechecks_budget(actor_stack, history, caplog):
    actor, harness, actions, *_ = actor_stack

    async def generate(messages, *, on_event, **kwargs):
        actor._responses._limit = 1
        await on_event(TextDelta("<perceive>#1</perceive>"))
        return RESULT

    harness.generate.side_effect = generate
    payload = MessagePayload(
        "41", (TextSegment("你好"), ImageSegment(None, None, "photo"))
    )

    async def run():
        await history.append(EventEnvelope(replace(PRIVATE, payload=payload), ADAPTER))
        await run_turn(actor, EventEnvelope(PRIVATE, ADAPTER))

    asyncio.run(run())
    harness.generate.assert_awaited_once()
    assert "不可再裁剪" in caplog.text
