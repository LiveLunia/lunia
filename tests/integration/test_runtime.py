import asyncio
import json
import logging
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import aiosqlite
import httpx2
import pytest
from openai import AsyncOpenAI

from lunia.actor.context import Context
from lunia.actor.pacing import PacingConfig
from lunia.actor.state import ActorIdentity, ActorState, Focus
from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.client import NapCatClient
from lunia.config import ActorConfig, ConfigError, NapCatConfig, RuntimeConfig
from lunia.core.events.models import (
    ConversationType,
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    MessagePayload,
    ObservationEvent,
    RecordSegment,
    TextSegment,
    VideoSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.runtime import Runtime
from lunia.harness import SessionKey
from lunia.harness.models import PromptInjection
from lunia.llm import LLMRequest, Message, ModelConfig, ProviderConfig
from lunia.llm.models import StreamEnd, TextDelta, TextPart, to_text
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.logging import PERCEPTION_LOGGER_NAME
from lunia.resources.models import BytesSource


def sent_text(params: dict[str, object]) -> str:
    segments = params["message"]
    assert isinstance(segments, list)
    text = segments[0]["data"]["text"]
    assert isinstance(text, str)
    return text


def media_ids(event: MessageEvent) -> list[str]:
    ids: list[str] = []
    for segment in event.payload.segments[1:]:
        assert isinstance(segment, (ImageSegment, VideoSegment, RecordSegment))
        assert segment.resource_id is not None
        ids.append(segment.resource_id)
    return ids


@pytest.fixture
def runtime_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RuntimeConfig:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNIA_HOME", str(tmp_path))
    return RuntimeConfig(
        napcat=NapCatConfig("offline-napcat", "ws://primary.invalid", "test-token"),
        providers={
            "offline": ProviderConfig("https://offline.invalid", "test-key"),
        },
        models={"configured-chat": ModelConfig("offline", "offline-model")},
        max_turns=1,
        actor=ActorConfig(
            id="offline-actor",
            name="小鸽子",
            system_prompt="离线系统提示词",
            perception_prompt="感知格式",
            xmlite_prompt="离线行为协议",
            chat_model="configured-chat",
            private_allowlist=("2", "7"),
            group_trigger="Pigeon",
        ),
    )


@pytest.mark.parametrize(
    "actor_id",
    [
        "",
        " ",
        ".",
        "..",
        "../escape",
        r"..\escape",
        "a/b",
        r"a\b",
        "/absolute",
        r"C:\absolute",
        "C:relative",
        r"\\server\share",
        "NUL.txt",
        "cOm1",
        "bad:",
        "bad?",
        "bad\x00name",
        "trailing.",
        "trailing ",
        pytest.param("a" * 256, id="too-long"),
    ],
)
def test_runtime_rejects_unsafe_actor_directory(
    runtime_config: RuntimeConfig, actor_id: str
) -> None:
    actor = replace(runtime_config.actor, id=actor_id)
    with pytest.raises(ConfigError, match=r"actor\.id"):
        Runtime(replace(runtime_config, actor=actor))
    assert not Path("data").exists()


@pytest.mark.parametrize(
    ("conversation_type", "empty_first_reply"),
    [("group", False), ("private", False), ("private", True)],
    ids=["group", "private", "empty-filtered-reply"],
)
def test_napcat_events_reach_runtime_consumers(
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    conversation_type: ConversationType,
    empty_first_reply: bool,
) -> None:
    caplog.set_level(logging.INFO, logger="lunia")
    is_group = conversation_type == "group"
    text = "Hello Pigeon" if is_group else "Hello from private chat"
    follow_up = "Pigeon, remember me?"
    first_reply = "离线模型回复"
    second_reply = "离线模型再次回复"
    source_url = "ws://secondary.invalid"
    reply_ids: dict[str, str | int] = {first_reply: 51, second_reply: "52"}
    replies = [second_reply] if empty_first_reply else [first_reply, second_reply]

    async def scenario() -> None:
        sent_before_end = []
        first_done = asyncio.Event()
        poke_done = asyncio.Event()

        async def response(text: str):
            if text == second_reply:
                yield TextDelta("<poke>离线昵称</poke>")
            if text:
                yield TextDelta("<intent>回答</intent><spe")
                yield TextDelta(f"ech>{text}</speech>")
                sent_before_end.extend(
                    sent_text(params)
                    for _, action, params, _ in api_calls
                    if action == "send_msg" and sent_text(params) == text
                )
            yield StreamEnd("offline-model", "stop" if text else "content_filter")

            if text != second_reply:
                first_done.set()

        async def poke_response():
            yield TextDelta(
                "<poke>离线昵称</poke>" if is_group else "<intent>保持安静</intent>"
            )
            yield StreamEnd("offline-model", "stop")

            poke_done.set()

        stream = Mock(
            side_effect=[
                response("" if empty_first_reply else first_reply),
                poke_response(),
                response(second_reply),
            ]
        )
        monkeypatch.setattr(OpenAICompatibleClient, "stream", stream)
        runtime = Runtime(runtime_config)
        assert runtime.adapter.adapter_id == "offline-napcat"
        assert runtime.actor.identity == ActorIdentity("offline-actor", "小鸽子")
        assert runtime.tool_registry.definitions() == ()
        source = NapCatAdapter("secondary", runtime.bus, source_url, "test-token")
        runtime.register_adapter(source)
        poke_source = runtime.adapter if is_group else source
        api_calls: list[tuple[str, str, dict[str, object], float | None]] = []
        main_clients: list[NapCatClient] = []
        own_messages: list[EventEnvelope] = []
        received: list[EventEnvelope] = []
        runtime.dispatcher.subscribe("chat.message", received.append)
        runtime.dispatcher.subscribe("chat.poke", received.append)
        runtime.dispatcher.subscribe("chat.recall", received.append)
        messages_observed = asyncio.Event()

        def observe_message(envelope: EventEnvelope) -> None:
            event = envelope.event
            if isinstance(event, MessageEvent) and event.payload.message_id in (
                "51",
                "52",
            ):
                own_messages.append(envelope)
                if len(own_messages) == len(replies):
                    messages_observed.set()

        runtime.dispatcher.subscribe("chat.message", observe_message)

        async def call_api(
            client: NapCatClient,
            action: str,
            params: dict[str, object],
            timeout: float | None = 10.0,
        ) -> dict[str, object]:
            api_calls.append((client.url, action, params, timeout))
            data: dict[str, object] | None = None
            if action == "send_msg":
                reply = sent_text(params)
                assert isinstance(reply, str)
                data = {"message_id": reply_ids[reply]}
            elif action == "get_group_info":
                data = {"group_name": "离线群"}
            elif action in ("get_group_member_info", "get_stranger_info"):
                data = {"nickname": "离线昵称"}
            return {"status": "ok", "retcode": 0, "data": data}

        async def receive_events(client: NapCatClient) -> None:
            main_clients.append(client)
            common = {"self_id": 1, "user_id": 2, "time": 123}
            if is_group:
                common["group_id"] = 10
            source.on_event(
                {
                    **common,
                    "post_type": "message",
                    "message_id": 42,
                    "message": [{"type": "text", "data": {"text": text}}],
                }
            )
            await first_done.wait()
            poke_source.on_event(
                {
                    **common,
                    "post_type": "notice",
                    "notice_type": "notify",
                    "sub_type": "poke",
                    "target_id": 1,
                    "sender_id": 2,
                }
            )
            await poke_done.wait()
            runtime.adapter.on_event(
                {
                    **common,
                    "post_type": "notice",
                    "notice_type": "group_recall" if is_group else "friend_recall",
                    "message_id": 42,
                    "operator_id": 2,
                }
            )
            source.on_event(
                {
                    **common,
                    "post_type": "message",
                    "message_id": 43,
                    "message": [{"type": "text", "data": {"text": follow_up}}],
                }
            )

            await messages_observed.wait()
            source.on_event(
                {
                    **common,
                    "post_type": "message_sent",
                    "user_id": 1,
                    "target_id": 2,
                    "message_id": 44,
                    "message": [{"type": "text", "data": {"text": "Lunia 已发送"}}],
                }
            )

        monkeypatch.setattr(NapCatClient, "run", receive_events)
        monkeypatch.setattr(NapCatClient, "call_api", call_api)
        await asyncio.wait_for(runtime.run(), timeout=5)
        assert sent_before_end == replies
        assert [item.event.kind for item in received] == [
            "chat.message",
            *([] if empty_first_reply else ["chat.message"]),
            "chat.poke",
            "chat.recall",
            "chat.message",
            "chat.message",
            "chat.message",
        ]
        history = HistoryStore(Path("data/actors/offline-actor/history.db"))
        await history.start()
        try:
            assert len(await history.recent()) == len(received)
            for original in received:
                saved = await history.get(original.event_id)
                assert saved is not None
                assert saved.created_at == original.created_at
                assert saved.adapter_id == original.adapter_id
                assert saved.event.kind == original.event.kind
                assert saved.event.actor_name == "离线昵称"
                assert saved.event.conversation_name == ("离线群" if is_group else None)
        finally:
            await history.close()
        with pytest.raises(RuntimeError, match="LLMManager 已关闭"):
            await runtime.llm.complete(LLMRequest(model="chat", messages=[]))

        system = Message(
            role="system",
            content=(TextPart("离线系统提示词\n\n感知格式\n\n离线行为协议"),),
        )
        first_request, poke_request, second_request = [
            call.kwargs["messages"] for call in stream.call_args_list
        ]
        assert second_request[: len(first_request)] == first_request
        assert second_request[1] is first_request[1]
        first_user = first_request[1]
        assert first_user.role == "user"
        assert first_user.content[0].text.endswith(
            f"{prefix}\n\n离线昵称:\n  [m1] {text}"
        )
        first_turn = [first_user]
        if not empty_first_reply:
            first_turn.append(
                Message("assistant", (TextPart(f"你:\n  [m2] {first_reply}"),))
            )
        poke_user = poke_request[-1]
        assert poke_user.role == "user"
        if is_group:
            # 群戳来自另一个 Adapter，不能带入 secondary 的消息。
            assert poke_user.content[0].text.endswith(f"{prefix}\n\n离线昵称戳了戳你")
            poke_context = [poke_user]
        else:
            assert poke_user.content[0].text == "离线昵称戳了戳你"
            first_turn.append(poke_user)
            poke_context = first_turn
        second_user = Message(
            "user",
            (TextPart(f"离线昵称:\n  [m{2 if empty_first_reply else 3}] {follow_up}"),),
        )
        assert [call.kwargs for call in stream.call_args_list] == [
            {
                "model": "offline-model",
                "max_tokens": None,
                "tools": (),
                "temperature": None,
                "reasoning_effort": None,
                "messages": [system, *context],
            }
            for context in ([first_user], poke_context, [*first_turn, second_user])
        ]
        conversation_id = "10" if is_group else "2"
        key = SessionKey("secondary", conversation_type, conversation_id)
        assert runtime.session_store.get_or_create(key).turns == []
        assert len(own_messages) == len(replies)
        for reply, envelope in zip(replies, own_messages, strict=True):
            assert envelope.adapter_id == "secondary"
            assert envelope.event == MessageEvent(
                platform="qq",
                account_id="1",
                conversation_type=conversation_type,
                conversation_id=conversation_id,
                conversation_name=None,
                actor_id="1",
                actor_name=None,
                actor_alias=None,
                timestamp=envelope.event.timestamp,
                payload=MessagePayload(str(reply_ids[reply]), (TextSegment(reply),)),
            )
        send_target = {"group_id": "10"} if is_group else {"user_id": "2"}
        assert [call for call in api_calls if call[1] == "send_msg"] == [
            (
                source_url,
                "send_msg",
                {
                    "message_type": conversation_type,
                    "message": [{"type": "text", "data": {"text": reply}}],
                    **send_target,
                },
                10.0,
            )
            for reply in replies
        ]
        poke_params = (
            {"group_id": "10", "user_id": "2"} if is_group else {"user_id": "2"}
        )
        (main_client,) = main_clients
        assert main_client.url == "ws://primary.invalid"
        assert [call for call in api_calls if call[1] == "send_poke"] == [
            *([(main_client.url, "send_poke", poke_params, 10.0)] if is_group else []),
            (source_url, "send_poke", poke_params, 10.0),
        ]
        lookup = "get_group_member_info" if is_group else "get_stranger_info"
        lookup_scope = {"group_id": "10"} if is_group else {"no_cache": False}
        assert [call for call in api_calls if call[1] == lookup] == [
            (source_url, lookup, {"user_id": user_id, **lookup_scope}, 10.0)
            for user_id in ("2", "1")
        ]
        group_lookups = [call for call in api_calls if call[1] == "get_group_info"]
        assert group_lookups == (
            [(source_url, "get_group_info", {"group_id": "10"}, 10.0)]
            if is_group
            else []
        )

    prefix = "[QQ][群聊 | 离线群]" if is_group else "[QQ][私聊]"
    asyncio.run(scenario())

    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == PERCEPTION_LOGGER_NAME
        and not getattr(record, "projection", False)
    ]
    projections = [
        r.getMessage() for r in caplog.records if getattr(r, "projection", False)
    ]
    assert f"{prefix} 离线昵称:\n  [m1] {text}" in projections
    assert all(
        "离线系统提示词" not in s and "离线行为协议" not in s for s in projections
    )
    assert [
        record.getMessage()
        for record in caplog.records
        if record.name != PERCEPTION_LOGGER_NAME and (prefix in record.getMessage())
    ] == []
    assert messages == [
        f"{prefix} 离线昵称: {text}",
        *([] if empty_first_reply else [f"{prefix} 你: {first_reply}"]),
        f"{prefix} 离线昵称戳了戳你",
        f"{prefix} 离线昵称撤回了一条消息",
        f"{prefix} 离线昵称: {follow_up}",
        *(f"{prefix} 你: {reply}" for reply in (second_reply, "Lunia 已发送")),
    ]


def test_injections_only_affect_requests(
    runtime_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    actor = replace(
        runtime_config.actor,
        injections=(
            PromptInjection("附加说明"),
            PromptInjection("末尾提醒", position=0),
        ),
    )

    async def stream(**kwargs):
        yield TextDelta("<intent>保持安静</intent>")
        yield StreamEnd("offline-model", "stop")

    requests = Mock(side_effect=stream)
    monkeypatch.setattr(OpenAICompatibleClient, "stream", requests)

    async def scenario() -> None:
        runtime = Runtime(replace(runtime_config, actor=actor))
        await runtime.history.start()
        try:
            ids = []
            for index, text in enumerate(("你好", "再见"), 1):
                event = MessageEvent(
                    platform="qq",
                    account_id="1",
                    conversation_type="private",
                    conversation_id="2",
                    conversation_name=None,
                    actor_id="2",
                    actor_name="小明",
                    actor_alias=None,
                    timestamp=123,
                    payload=MessagePayload(str(index), (TextSegment(text),)),
                )
                envelope = EventEnvelope(event, "offline-source")
                ids.append(envelope.event_id)
                runtime.actor.start()
                await runtime.actor.handle(envelope)
                await runtime.actor.drain()

                key = ConversationKey.of(envelope)
                rows = await runtime.history.conversation(key, after=0)
                assert [item.event_id for _, item in rows] == ids
                assert len(await runtime.history.recent()) == index
                context = runtime.actor._responses._contexts[key]
                assert context._cursor == rows[-1][0]
                history = await context.sync(runtime.history, key)
                assert [m.role for m in history] == ["user"] * index
                assert to_text(history[-1]).endswith(f"小明:\n  [m{index}] {text}")
                assert requests.call_count == index
                assert requests.call_args.kwargs["messages"] == [
                    Message(
                        "system",
                        (
                            TextPart(
                                "离线系统提示词\n\n感知格式\n\n离线行为协议\n\n附加说明"
                            ),
                        ),
                    ),
                    *history,
                    Message("system", (TextPart("末尾提醒"),)),
                ]
        finally:
            await runtime.actor.cancel_responses()
            runtime.actor.stop()
            await runtime.history.close()
            await runtime.llm.close()
            await runtime.resources.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("start_fails", [False, True])
def test_runtime_releases_owned_resources(
    monkeypatch: pytest.MonkeyPatch,
    start_fails: bool,
    runtime_config: RuntimeConfig,
) -> None:
    async def scenario() -> None:
        runtime = Runtime(runtime_config)
        assert runtime.actor._state == ActorState()
        assert runtime.actor._history is runtime.history
        path = Path("data/actors/offline-actor/history.db")
        assert not path.exists()
        connections: list[aiosqlite.Connection] = []
        resource = runtime.resources.register(BytesSource(b"offline"))
        consumer = runtime.actor_consumer
        workers: list[asyncio.Task[None]] = []

        async def inspect_startup() -> None:
            assert path.is_file()
            assert await runtime.history.recent() == []
            assert runtime.history._db is not None
            connections.append(runtime.history._db)
            assert runtime.actor._state == ActorState(presence="online")
            assert consumer._task is not None and not consumer._task.done()
            workers.append(consumer._task)

        async def run_client(_client: NapCatClient) -> None:
            await inspect_startup()

        async def fail_start() -> None:
            await inspect_startup()
            raise RuntimeError("连接任务启动失败")

        monkeypatch.setattr(NapCatClient, "run", run_client)
        try:
            if start_fails:
                monkeypatch.setattr(runtime.adapter, "start", fail_start)
                with pytest.raises(RuntimeError, match="连接任务启动失败"):
                    await asyncio.wait_for(runtime.run(), timeout=1)
            else:
                await asyncio.wait_for(runtime.run(), timeout=1)

            with pytest.raises(RuntimeError, match="LLMManager 已关闭"):
                await runtime.llm.complete(LLMRequest(model="chat", messages=[]))
            assert runtime.actor._state == ActorState()
            with pytest.raises(RuntimeError, match="not started"):
                await runtime.history.recent()
            (connection,) = connections
            with pytest.raises(ValueError):
                await connection.execute("SELECT 1")
            (worker,) = workers
            assert worker.done()
            assert consumer._task is None
            assert asyncio.all_tasks() == {asyncio.current_task()}
            with pytest.raises(RuntimeError, match="ResourceStore is closed"):
                await runtime.resources.read(resource.id)
            with pytest.raises(KeyError):
                runtime.resources.get(resource.id)
        finally:
            await runtime.resources.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("bus_close_fails", [False, True])
def test_runtime_drains_replies_before_closing_connection(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    bus_close_fails: bool,
    runtime_config: RuntimeConfig,
) -> None:
    async def scenario() -> None:
        runtime = Runtime(runtime_config)
        connected = asyncio.Event()
        generating = asyncio.Event()
        input_stopped = asyncio.Event()
        stop_input = runtime.adapter.stop_accepting_events
        release_reply = asyncio.Event()
        steps: list[str] = []
        stop_bus = runtime.bus.stop
        close_history = runtime.history.close
        close_llm = runtime.llm.close
        close_resources = runtime.resources.close
        image_data = b"pending image"
        resource = runtime.resources.register(BytesSource(image_data))

        async def keep_connection(_client: NapCatClient) -> None:
            connected.set()
            try:
                await asyncio.Future()
            finally:
                steps.append("NapCat closed")

        async def stream(**_kwargs: object):
            generating.set()
            await release_reply.wait()
            assert runtime.actor._state == ActorState(
                "online", "chatting", Focus("offline-napcat", "private", "2")
            )
            assert await runtime.resources.read(resource.id) == image_data
            if model.call_count == 2:
                yield TextDelta("<intent>已收到补充</intent>")
                yield StreamEnd("offline-model", "stop")
                return
            yield TextDelta("<speech>排空期间回复</speech>")
            yield StreamEnd("offline-model", "stop")

        async def call_api(
            _client: NapCatClient,
            action: str,
            params: dict[str, object],
            timeout: float | None = 10.0,
        ) -> dict[str, object]:
            assert "NapCat closed" not in steps
            if action == "send_msg":
                assert sent_text(params) == "排空期间回复"
                steps.append("reply sent")
                return {"status": "ok", "retcode": 0, "data": {"message_id": 55}}
            return {"status": "ok", "retcode": 0, "data": None}

        def finish_input():
            stop_input()
            input_stopped.set()

        async def finish_bus() -> None:
            await stop_bus()
            steps.append("bus stopped")
            if bus_close_fails:
                raise RuntimeError("总线关闭失败")

        async def finish_history() -> None:
            assert runtime.actor_consumer._task is None
            ids = []
            for row in await runtime.history.recent():
                assert isinstance(row.event, MessageEvent)
                ids.append(row.event.payload.message_id)
            assert ids == ["42", "43", "44", "55"]
            await close_history()
            steps.append("History closed")

        async def finish_llm() -> None:
            await close_llm()
            steps.append("LLM closed")

        async def finish_resources() -> None:
            await close_resources()
            steps.append("resources closed")

        monkeypatch.setattr(NapCatClient, "run", keep_connection)
        monkeypatch.setattr(NapCatClient, "call_api", call_api)
        model = Mock(side_effect=stream)
        monkeypatch.setattr(OpenAICompatibleClient, "stream", model)
        monkeypatch.setattr(runtime.bus, "stop", finish_bus)
        monkeypatch.setattr(runtime.adapter, "stop_accepting_events", finish_input)
        monkeypatch.setattr(runtime.history, "close", finish_history)
        monkeypatch.setattr(runtime.llm, "close", finish_llm)
        monkeypatch.setattr(runtime.resources, "close", finish_resources)
        event = {
            "post_type": "message",
            "self_id": 1,
            "user_id": 2,
            "time": 123,
            "message_id": 42,
            "message": [{"type": "text", "data": {"text": "hello"}}],
        }
        task = asyncio.create_task(runtime.run())
        try:
            async with asyncio.timeout(2):
                await connected.wait()
                runtime.adapter.on_event(event)
                await generating.wait()
                runtime.adapter.on_event({**event, "message_id": 43})
                runtime.adapter.on_event({**event, "message_id": 44})
                task.cancel()
                await input_stopped.wait()
                assert steps == []
                # 模拟关闭输入后、连接仍开着时到达的新上报。
                runtime.adapter.on_event({**event, "message_id": 45})
                release_reply.set()
                with pytest.raises(asyncio.CancelledError):
                    await task

            assert steps == [
                "reply sent",
                "bus stopped",
                "History closed",
                "NapCat closed",
                "LLM closed",
                "resources closed",
            ]
            assert model.call_count == 2
            snapshot = model.call_args_list[1].kwargs["messages"]
            assert snapshot[-1].role == "assistant"
            assert "排空期间回复" in snapshot[-1].content[0].text
            assert runtime.actor._state == ActorState()
            assert asyncio.all_tasks() == {asyncio.current_task()}
        finally:
            release_reply.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if "LLM closed" not in steps:
                await close_llm()
            await close_resources()

    asyncio.run(scenario())

    if bus_close_fails:
        assert "Runtime 退出清理失败" in caplog.messages


@pytest.mark.parametrize("failure", ["feedback", "drain", "pacing", "interrupt"])
def test_runtime_observes_worker_and_drain_timeouts(
    runtime_config, monkeypatch, caplog, failure
):
    if failure == "pacing":
        pacing = PacingConfig(enabled=True, first_delay=120)
        runtime_config = replace(
            runtime_config, actor=replace(runtime_config.actor, pacing=pacing)
        )

    async def scenario():
        runtime = Runtime(runtime_config)
        streaming = asyncio.Event()
        closed = asyncio.Event()
        publish = runtime.bus.publish
        sent = []

        async def connection(client):
            runtime.adapter.on_event(
                {
                    "post_type": "message",
                    "self_id": 1,
                    "user_id": 2,
                    "time": 123,
                    "message_id": 42,
                    "message": [{"type": "text", "data": {"text": "hello"}}],
                }
            )
            await streaming.wait()

        async def stream(**kwargs):
            streaming.set()
            try:
                if failure == "drain":
                    await asyncio.Future()
                yield TextDelta("<speech>仅发一次</speech>")
                yield StreamEnd("offline-model", "stop")
            finally:
                closed.set()

        def reject_feedback(envelope):
            if envelope.event.actor_id == envelope.event.account_id:
                return False
            return publish(envelope)

        async def call_api(client, action, params, **kwargs):
            if action == "send_msg":
                sent.append(sent_text(params))
            return {"status": "ok", "retcode": 0, "data": {"message_id": 51}}

        monkeypatch.setattr(NapCatClient, "run", connection)
        monkeypatch.setattr(NapCatClient, "call_api", call_api)
        monkeypatch.setattr(OpenAICompatibleClient, "stream", Mock(side_effect=stream))
        monkeypatch.setattr(runtime.bus, "publish", reject_feedback)
        if failure != "interrupt":
            monkeypatch.setattr("lunia.actor.response.FEEDBACK_TIMEOUT", 0.05)
            monkeypatch.setattr("lunia.core.runtime.DRAIN_TIMEOUT", 0.5)
        async with asyncio.timeout(3):
            if failure == "interrupt":
                task = asyncio.create_task(runtime.run())
                while (
                    not runtime.actor._responses._confirming
                    or runtime._draining is None
                ):
                    await asyncio.sleep(0)
                runtime.interrupt_drain()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert not runtime.actor._responses._confirming
            elif failure == "feedback":
                await runtime.run()
            else:
                with pytest.raises(TimeoutError):
                    await runtime.run()
        assert closed.is_set()
        assert runtime.actor._responses._worker is None
        assert runtime.actor_consumer._task is None
        assert asyncio.all_tasks() == {asyncio.current_task()}
        if failure in ("feedback", "interrupt"):
            assert sent == ["仅发一次"]
            assert "未进入 EventBus" in caplog.text
            assert ("入库确认超时" in caplog.text) == (failure == "feedback")
        else:
            assert not sent

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["bus", "consumer", "during_drain"])
def test_dead_consumer_with_backlog_does_not_block_shutdown(
    runtime_config, monkeypatch, failure
):
    async def scenario():
        runtime = Runtime(runtime_config)
        entered = asyncio.Event()

        def fail_dispatch(envelope):
            entered.set()
            raise RuntimeError("dispatch failed")

        async def fail(envelope):
            entered.set()
            if failure == "during_drain":
                while runtime._draining is None:
                    await asyncio.sleep(0)
            raise aiosqlite.OperationalError("history unavailable")

        async def connection(client):
            for mid in (41, 42):
                runtime.adapter.on_event(
                    {
                        "post_type": "message",
                        "self_id": 1,
                        "user_id": 2,
                        "time": 123,
                        "message_id": mid,
                        "message": [{"type": "text", "data": {"text": "hello"}}],
                    }
                )
            await entered.wait()
            if failure != "during_drain":
                await asyncio.Event().wait()

        if failure == "bus":
            monkeypatch.setattr(runtime.dispatcher, "dispatch", fail_dispatch)
        else:
            monkeypatch.setattr(runtime.actor_consumer, "handler", fail)
        monkeypatch.setattr(NapCatClient, "run", connection)
        task = asyncio.create_task(runtime.run())
        try:
            await entered.wait()
            done, _ = await asyncio.wait({task}, timeout=1)
            assert task in done
            if failure == "bus":
                with pytest.raises(RuntimeError, match="dispatch failed"):
                    await task
            else:
                with pytest.raises(
                    aiosqlite.OperationalError, match="history unavailable"
                ):
                    await task
        finally:
            if not task.done():
                runtime.interrupt_drain()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await runtime.bus.queue.join()
        await runtime.actor_consumer.mailbox.join()
        counts = runtime.bus.delivery.counts
        if failure == "bus":
            assert counts["dispatch.partial"] == counts["dispatch.cancelled"] == 1
        else:
            assert counts["consumption.failed"] == counts["consumption.cancelled"] == 1
        assert runtime.actor_consumer._task is None
        assert runtime.actor._responses._worker is None
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_media_history_precedes_download_and_survives_restart(
    runtime_config, monkeypatch
):
    async def scenario():
        runtime = Runtime(runtime_config)
        entered, release = asyncio.Event(), asyncio.Event()
        url = "https://multimedia.nt.qq.com.cn/offline"

        async def download(source):
            assert source == url
            entered.set()
            await release.wait()
            return b"image", "image/png"

        fetch = AsyncMock(side_effect=download)
        runtime.resources._read_url = fetch
        message = {
            "post_type": "message",
            "self_id": 1,
            "user_id": 99,
            "time": 123,
            "sender": {"nickname": "tester", "remark": "alias"},
            "message_id": 42,
            "message": [
                {"type": "text", "data": {"text": "a"}},
                {
                    "type": "image",
                    "data": {
                        "file": "a.png",
                        "file_id": "platform-id",
                        "url": url,
                        "resource_id": "fake",
                    },
                },
                {"type": "record", "data": {"file": "voice", "path": "C:/private"}},
                {"type": "video", "data": {"url": "https://untrusted.invalid/movie"}},
            ],
        }
        originals = []
        runtime.dispatcher.subscribe("chat.message", originals.append)

        async def receive(client):
            for raw in (
                message,
                message,
                {
                    **message,
                    "message_id": 43,
                    "message": [{"type": "text", "data": {"text": "b"}}],
                },
            ):
                assert runtime.adapter.on_event(raw)
            await entered.wait()
            await runtime.bus.queue.join()
            await runtime.actor_consumer.mailbox.join()
            key = ConversationKey.of(originals[0])
            rows = await runtime.history.conversation(key, after=0)
            assert len(rows) == 3
            assert originals[0].event.payload.segments[1].resource_id is None
            first, second = [row[1].event for row in rows[:2]]
            assert isinstance(first, MessageEvent) and isinstance(second, MessageEvent)
            assert first.payload.segments[1:] == second.payload.segments[1:]
            ids = media_ids(first)
            assert len(set(ids)) == 3
            assert all(rid.startswith("res_") for rid in ids)
            image = await runtime.resources.metadata(ids[0])
            assert image.status == "pending" and image.origin.segment_index == 1
            assert (
                image.origin.message_id == "42"
                and image.origin.event_id == originals[0].event_id
            )
            assert image.origin.file_id == "platform-id" and image.origin.url == url
            for rid in ids[1:]:
                with pytest.raises(OSError):
                    await runtime.resources.read(rid)
            release.set()
            assert await runtime.resources.read(image.id) == b"image"
            fetch.assert_awaited_once()

        monkeypatch.setattr(NapCatClient, "run", receive)
        await runtime.run()
        other = Runtime(runtime_config)
        download_again = AsyncMock(side_effect=AssertionError)
        other.resources._read_url = download_again

        async def recover(client):
            key = ConversationKey.of(originals[0])
            context = Context(1)
            snapshot = await context.sync(other.history, key)
            event = context.entries[0].events[0].event
            assert isinstance(event, MessageEvent)
            restored = event.payload.segments[1]
            assert isinstance(restored, ImageSegment) and restored.resource_id
            assert context.resources is not None and isinstance(
                snapshot[0].content[0], TextPart
            )
            assert "[图片 #1][语音 #2][视频 #3]" in snapshot[0].content[0].text
            assert context.resources.resolve(1) == restored.resource_id
            record = await other.resources.metadata(restored.resource_id)
            assert record.origin.event_id == originals[0].event_id
            assert await other.resources.read(restored.resource_id) == b"image"
            context.close()
            download_again.assert_not_called()

        monkeypatch.setattr(NapCatClient, "run", recover)
        await other.run()

    asyncio.run(asyncio.wait_for(scenario(), 8))


def test_inline_media_is_stored_outside_history(runtime_config, monkeypatch, caplog):
    async def scenario():
        runtime = Runtime(runtime_config)
        original = []
        runtime.dispatcher.subscribe("chat.message", original.append)

        async def receive(client):
            assert runtime.adapter.on_event(
                {
                    "post_type": "message",
                    "self_id": 1,
                    "user_id": 99,
                    "time": 123,
                    "sender": {"nickname": "tester", "remark": "alias"},
                    "message_id": 45,
                    "message": [
                        {"type": "image", "data": {"file": "base64://c2VjcmV0"}},
                        {
                            "type": "image",
                            "data": {"url": "data:image/png;base64,cG5n"},
                        },
                        {"type": "image", "data": {"file": "base64://!!!"}},
                        {"type": "text", "data": {"text": "still recorded"}},
                    ],
                }
            )
            await runtime.bus.queue.join()
            await runtime.actor_consumer.mailbox.join()
            saved = await runtime.history.get(original[0].event_id)
            assert saved is not None and isinstance(saved.event, MessageEvent)
            first, second, invalid, text = saved.event.payload.segments
            assert isinstance(first, ImageSegment) and first.resource_id
            assert isinstance(second, ImageSegment) and second.resource_id
            assert isinstance(invalid, ImageSegment) and isinstance(text, TextSegment)
            assert text.text == "still recorded"
            assert first.file is second.url is invalid.file is None
            assert invalid.resource_id is None
            assert await runtime.resources.read(first.resource_id) == b"secret"
            assert await runtime.resources.read_with_mime(second.resource_id) == (
                b"png",
                "image/png",
            )
            assert (
                await runtime.resources.metadata(first.resource_id)
            ).origin.file is None
            assert "c2VjcmV0" not in caplog.text
            assert "媒体登记失败" in caplog.text

        monkeypatch.setattr(NapCatClient, "run", receive)
        await runtime.run()

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_perception_session_eviction_and_recovery(runtime_config, monkeypatch):
    monkeypatch.setattr("lunia.actor.response.MAX_CONTEXTS", 1)

    async def scenario():
        runtime = Runtime(runtime_config)
        actor = runtime.actor
        resources = runtime.resources
        contexts = actor._responses._contexts
        runtime.harness.generate = AsyncMock()
        await resources.start()
        await runtime.history.start()
        try:
            record = await resources.register_persistent(
                BytesSource(b"image"), media_type="image"
            )
            await resources.materialize(record.id)
            assert resources._storage is not None
            read = AsyncMock(wraps=resources._storage.read)
            monkeypatch.setattr(resources._storage, "read", read)

            async def turn(user, segment):
                event = MessageEvent(
                    platform="qq",
                    account_id="1",
                    conversation_type="private",
                    conversation_id=user,
                    conversation_name=None,
                    actor_id=user,
                    actor_name="tester",
                    actor_alias="alias",
                    timestamp=123,
                    payload=MessagePayload("42", (segment,)),
                )
                envelope = EventEnvelope(event, runtime.adapter.adapter_id)
                actor.start()
                await actor.handle(envelope)
                await actor.drain()
                session = contexts[ConversationKey.of(envelope)].resources
                assert session is not None
                return session

            old = await turn("2", ImageSegment(None, None, record.id))
            assert old.resolve(1) == record.id
            read.assert_not_awaited()
            assert resources._memory_used == 0
            await turn("7", TextSegment("other"))
            with pytest.raises(KeyError):
                old.resolve(1)
            assert resources._memory_used == 0
            assert (await resources.metadata(record.id)).status == "ready"
            restored = await turn("2", TextSegment("again"))
            assert restored is not old and restored.resolve(1) == record.id
            read.assert_not_awaited()
            actor.stop()
            assert not contexts and resources._memory_used == 0
            assert await resources.read(record.id) == b"image"
        finally:
            await actor.cancel_responses()
            actor.stop()
            await runtime.history.close()
            await runtime.llm.close()
            await resources.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


@pytest.mark.parametrize("outcome", ["ok", "unsupported", "unavailable", "timeout"])
def test_perceive_runtime_handoff(runtime_config, monkeypatch, outcome, caplog):
    monkeypatch.setenv("LUNIA_LLM_RAW", "1")
    monkeypatch.setenv("LUNIA_LLM_FORMATTED", "1")
    monkeypatch.setenv("LUNIA_DEBUG", "1")
    caplog.set_level(logging.DEBUG, logger="lunia")
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
    url = "data:image/png;base64," + png
    requests: list[httpx2.Request] = []
    sent: list[str] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if len(requests) == 1:
            output = "<observation>我觉得有点眼熟。</observation><speech>让我看看～</speech><perceive>#1</perceive><speech>丢弃</speech><poke/>"
        elif len(requests) == 2 and outcome == "unsupported":
            return httpx2.Response(
                400, json={"error": {"message": "image input not supported"}}
            )
        else:
            output = "<observation>再看一眼，我想起了昨天。</observation><speech>继续</speech>"
        data = {
            "id": "test",
            "model": "offline-model",
            "object": "chat.completion.chunk",
            "created": 1,
            "choices": [
                {"index": 0, "delta": {"content": output}, "finish_reason": "stop"}
            ],
        }
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n",
        )

    async def scenario():
        sdk = AsyncOpenAI(
            base_url="https://offline.invalid",
            api_key="test-key",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )
        monkeypatch.setattr(
            "lunia.llm.protocols.openai.AsyncOpenAI", Mock(return_value=sdk)
        )
        runtime = Runtime(runtime_config)
        received: list[EventEnvelope] = []
        runtime.dispatcher.subscribe("chat.message", received.append)
        waiting = asyncio.Event()
        release = asyncio.Event()
        done = asyncio.Event()
        original = runtime.resources.read_with_mime
        reads = []

        async def read(resource_id: str) -> tuple[bytes, str | None]:
            reads.append(resource_id)
            if not waiting.is_set():
                waiting.set()
                await release.wait()
            elif requests:
                assert await runtime.history.has_self_message(
                    ConversationKey.of(received[0]), "51"
                )
                if outcome == "timeout":
                    await asyncio.Future()
                if outcome == "unavailable":
                    raise OSError("private details")
            return await original(resource_id)

        monkeypatch.setattr(runtime.resources, "read_with_mime", read)

        async def api(client, action, params, timeout=10.0):
            if action == "send_msg":
                sent.append(sent_text(params))
                if len(sent) == 2:
                    done.set()
                return {
                    "status": "ok",
                    "retcode": 0,
                    "data": {"message_id": 50 + len(sent)},
                }
            assert action == "get_stranger_info"
            return {"status": "ok", "retcode": 0, "data": {"nickname": "tester"}}

        async def receive(client):
            common = {
                "self_id": 1,
                "user_id": 2,
                "time": 123,
                "post_type": "message",
                "sender": {"nickname": "tester", "remark": "alias"},
            }
            image = {"type": "image", "data": {"file": url}}
            assert runtime.adapter.on_event(
                {**common, "message_id": 42, "message": [image]}
            )
            await waiting.wait()
            assert runtime.adapter.on_event(
                {
                    **common,
                    "message_id": 43,
                    "message": [{"type": "text", "data": {"text": "补充消息"}}],
                }
            )
            await runtime.bus.queue.join()
            await runtime.actor_consumer.mailbox.join()
            assert len(await runtime.history.recent()) == 2
            if outcome == "timeout":
                monkeypatch.setattr("lunia.resources.store.IMAGE_READ_TIMEOUT", 0.1)
            release.set()
            await done.wait()

        monkeypatch.setattr(NapCatClient, "run", receive)
        monkeypatch.setattr(NapCatClient, "call_api", api)
        await runtime.run()
        history = HistoryStore(Path("data/actors/offline-actor/history.db"))
        await history.start()
        try:
            rows = await history.conversation(ConversationKey.of(received[0]), after=0)
            assert [
                item.event.payload.message_id
                for _, item in rows
                if isinstance(item.event, MessageEvent)
            ] == ["42", "43", "51", "52"]
            assert png not in str(rows) and "感知失败" not in str(rows)
            notes = [
                e.event.payload
                for _, e in rows
                if isinstance(e.event, ObservationEvent)
            ]
            assert reads == [notes[0].resource_id] * 2
            if outcome == "ok":
                assert [n.description for n in notes] == [
                    "我觉得有点眼熟。",
                    "再看一眼，我想起了昨天。",
                ]
                assert [e.event.kind for _, e in rows] == [
                    "chat.message",
                    "chat.message",
                    "actor.observation",
                    "chat.message",
                    "actor.observation",
                    "chat.message",
                ]
                first = rows[0][1]
                assert isinstance(first.event, MessageEvent)
                image = first.event.payload.segments[0]
                assert isinstance(image, ImageSegment) and image.resource_id
                assert all(
                    n.resource_id == image.resource_id
                    and n.source_event_id == first.event_id
                    for n in notes
                )
                restored = await Context(2).sync(history, ConversationKey.of(first))
                assert "[我的感知] 再看一眼，我想起了昨天。" in str(restored[0])
                assert "有点眼熟" not in str(restored) and png not in str(restored)
            else:
                assert [n.description for n in notes] == ["我觉得有点眼熟。"]
        finally:
            await history.close()

    asyncio.run(asyncio.wait_for(scenario(), 6))
    assert sent == ["让我看看～", "继续"]
    assert png not in caplog.text
    assert "status=interrupted" in caplog.text
    raw = [m for m in caplog.messages if m.startswith("LLM RAW REQUEST")]
    responses = [m for m in caplog.messages if m.startswith("LLM RAW RESPONSE")]
    parsed = [m for m in caplog.messages if m.startswith("LLM FORMATTED")]
    assert len(raw) == len(responses) == len(requests)
    ids = [m.split()[3] for m in raw]
    assert len(set(ids)) == len(raw)
    assert len({m.split()[4] for m in raw}) == 1
    assert ids == [m.split()[3] for m in responses]
    assert ids == [m.split()[2] for m in parsed]
    assert "<speech>丢弃</speech><poke/>" in responses[0]
    assert "丢弃" not in parsed[0] and "Poke:" not in parsed[0]
    assert "permission=allowed" in parsed[0] and "status=published" in parsed[0]
    if outcome != "ok":
        assert "permission=denied status=ignored reason=unauthorized" in parsed[-1]
    assert "status=sent" in parsed[0] and "Perceive: parsed" in parsed[0]
    if outcome == "ok":
        assert "permission=allowed" in parsed[1] and "status=published" in parsed[1]
    assert caplog.text.index("HISTORY confirmed") < caplog.text.rindex("status=loading")
    assert "step=0 continuation=False" in caplog.text
    assert "step=1 continuation=True" in caplog.text
    if outcome == "ok":
        assert "index=#1 stable_resource_id=" in caplog.text
        assert "mime=image/png bytes=" in caplog.text
        assert "HISTORY appended kind=actor.observation" in caplog.text
    assert len(requests) == (3 if outcome == "unsupported" else 2)
    assert "<observation>" not in str(json.loads(requests[0].content))
    if outcome == "ok":
        last_messages = json.loads(requests[-1].content)["messages"]
        assert "[本次可用：observation]" in last_messages[0]["content"]
        assert "<observation>" not in last_messages[0]["content"]
        assert "不要重复" not in str(last_messages[-1])
        assert "[我的感知] 我觉得有点眼熟。" in last_messages[1]["content"]
    else:
        assert "[本次可用：observation]" not in str(json.loads(requests[-1].content))
    first, second, *_ = [json.loads(req.content) for req in requests]
    assert "[图片 #1]" in first["messages"][-2]["content"]
    assert first["messages"][-1]["content"][1] == {
        "type": "image_url",
        "image_url": {"url": url},
    }
    assert "[我的感知] 我觉得有点眼熟。" in second["messages"][1]["content"]
    assert "离线行为协议" in first["messages"][0]["content"]
    assert "[本次可用：perceive]" in first["messages"][0]["content"]
    assert "[本次可用：observation]" in first["messages"][0]["content"]
    assert "<perceive>" not in first["messages"][0]["content"]
    assert first["model"] == second["model"] == "offline-model"
    assert "离线系统提示词" in second["messages"][0]["content"]
    assert "让我看看～" in second["messages"][-2]["content"]
    assert "补充消息" in second["messages"][-3]["content"]
    if outcome in ("ok", "unsupported"):
        assert second["messages"][-1]["content"][1] == {
            "type": "image_url",
            "image_url": {"url": url},
        }
    if outcome != "ok":
        last = json.loads(requests[-1].content)["messages"][-1]["content"]
        assert "感知失败" in last and "private details" not in last
        assert "未提供图片" in last and "请勿猜测" not in last
        assert {"timeout": "超时", "unsupported": "拒绝", "unavailable": "加载失败"}[
            outcome
        ] in last


def test_interrupt_during_cleanup_does_not_cancel_close(runtime_config, monkeypatch):
    async def scenario():
        runtime = Runtime(runtime_config)
        closing, release = asyncio.Event(), asyncio.Event()
        close = runtime.resources.close

        async def slow_close():
            closing.set()
            await release.wait()
            await close()

        monkeypatch.setattr(NapCatClient, "run", AsyncMock())
        monkeypatch.setattr(runtime.resources, "close", slow_close)
        task = asyncio.create_task(runtime.run())
        await closing.wait()
        runtime.interrupt_drain()
        release.set()
        await task
        assert runtime.resources._http.is_closed
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_adapter_and_actor_policy(runtime_config, monkeypatch):
    from lunia.actor.policy import ActorPolicy
    from lunia.adapters.napcat.filter import EventFilter

    actor = replace(
        runtime_config.actor,
        policy=ActorPolicy(
            groups={"10": "listen", "11": "blocked"},
            ignore_prefixes=["/"],
            ignore_patterns=["^!"],
        ),
    )
    napcat = replace(
        runtime_config.napcat,
        account_id="1",
        event_filter=EventFilter(groups=["10", "11"], private=[]),
    )

    async def scenario():
        rt = Runtime(replace(runtime_config, actor=actor, napcat=napcat))
        seen = []
        rt.dispatcher.subscribe("chat.message", lambda e: seen.append(e))

        async def receive(client):
            assert (
                rt.adapter.on_event(
                    dict(
                        self_id=1,
                        time=123,
                        post_type="notice",
                        notice_type="group_recall",
                        operator_id=2,
                        user_id=2,
                        group_id=12,
                        message_id=42,
                    )
                )
                is None
            )
            for i, (gid, text) in enumerate(
                [
                    (12, "outside"),
                    (11, "blocked"),
                    (10, "/bot"),
                    (10, "!cmd"),
                    (10, "Pigeon"),
                ]
            ):
                rt.adapter.on_event(
                    dict(
                        self_id=1,
                        user_id=2,
                        time=123,
                        post_type="message",
                        group_id=gid,
                        message_id=42 + i,
                        message=[{"type": "text", "data": {"text": text}}]
                        + (
                            [{"type": "image", "data": {"file": "a.jpg"}}]
                            if i < 4
                            else []
                        ),
                    )
                )
            rt.adapter.on_event(
                dict(
                    self_id=1,
                    user_id=2,
                    time=123,
                    group_id=10,
                    post_type="notice",
                    notice_type="notify",
                    sub_type="poke",
                    target_id=1,
                    sender_id=2,
                )
            )
            assert (
                rt.adapter.on_event(
                    dict(
                        self_id=9,
                        user_id=2,
                        time=123,
                        group_id=10,
                        post_type="message",
                        message_id=90,
                        message=[],
                    )
                )
                is None
            )

        monkeypatch.setattr(NapCatClient, "run", receive)
        await asyncio.wait_for(rt.run(), 5)
        assert len(seen) == 4
        await rt.history.start()
        try:
            rows = await rt.history.recent()
            assert sorted(r.event.kind for r in rows) == ["chat.message", "chat.poke"]
            assert not any(rt.actor._should_respond(r) for r in rows)
        finally:
            await rt.history.close()
        async with aiosqlite.connect(
            "data/actors/offline-actor/resources/resources.db"
        ) as db:
            assert await db.execute_fetchall("SELECT count(*) FROM resources") == [(0,)]

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["cancel", "error", "return"])
def test_runtime_supervises_resource_workers(runtime_config, monkeypatch, failure):
    async def run():
        rt = Runtime(runtime_config)

        async def connection(client):
            await asyncio.Future()

        async def worker():
            await rt.started.wait()
            if failure == "cancel":
                raise asyncio.CancelledError
            if failure == "error":
                raise RuntimeError("repository unavailable")

        monkeypatch.setattr(NapCatClient, "run", connection)
        monkeypatch.setattr(rt.resources, "_persist_pending", worker)
        with pytest.raises(RuntimeError, match="resource-write|repository unavailable"):
            await asyncio.wait_for(rt.run(), 3)
        assert all(t.done() for t in rt.resources.workers)
        assert rt.adapter._task is None

    asyncio.run(run())
