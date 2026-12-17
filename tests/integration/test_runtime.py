import asyncio
import logging
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import aiosqlite
import pytest

from lunia.actor.state import ActorIdentity, ActorState, Focus
from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.client import NapCatClient
from lunia.config import ActorConfig, ConfigError, NapCatConfig, RuntimeConfig
from lunia.core.events.models import (
    ConversationType,
    EventEnvelope,
    MessageEvent,
    MessagePayload,
    TextSegment,
)
from lunia.core.history.store import HistoryStore
from lunia.core.runtime import Runtime
from lunia.harness import SessionKey
from lunia.llm import LLMRequest, Message, ModelConfig, ProviderConfig
from lunia.llm.models import StreamEnd, TextDelta, TextPart
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.logging import PERCEPTION_LOGGER_NAME
from lunia.resources.models import BytesSource


@pytest.fixture
def runtime_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RuntimeConfig:
    monkeypatch.chdir(tmp_path)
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
                    params["message"]
                    for _, action, params, _ in api_calls
                    if action == "send_msg" and params["message"] == text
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
                reply = params["message"]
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
        assert first_user.content[0].text.endswith(f"{prefix}\n\n离线昵称:\n  · {text}")
        first_turn = [first_user]
        if not empty_first_reply:
            first_turn.append(
                Message("assistant", (TextPart(f"你:\n  · {first_reply}"),))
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
        second_user = Message("user", (TextPart(f"离线昵称:\n  · {follow_up}"),))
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
                    "message": reply,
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
    ]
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
                assert params["message"] == "排空期间回复"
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
            assert [
                row.event.payload.message_id for row in await runtime.history.recent()
            ] == ["42", "43", "44", "55"]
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


@pytest.mark.parametrize("failure", ["feedback", "drain"])
def test_runtime_observes_worker_and_drain_timeouts(
    runtime_config, monkeypatch, caplog, failure
):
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
            if failure == "feedback":
                await asyncio.Future()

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
                sent.append(params["message"])
            return {"status": "ok", "retcode": 0, "data": {"message_id": 51}}

        monkeypatch.setattr(NapCatClient, "run", connection)
        monkeypatch.setattr(NapCatClient, "call_api", call_api)
        monkeypatch.setattr(OpenAICompatibleClient, "stream", Mock(side_effect=stream))
        monkeypatch.setattr(runtime.bus, "publish", reject_feedback)
        monkeypatch.setattr("lunia.actor.actor.FEEDBACK_TIMEOUT", 0.05)
        monkeypatch.setattr("lunia.core.runtime.DRAIN_TIMEOUT", 0.5)
        async with asyncio.timeout(3):
            with pytest.raises(TimeoutError):
                await runtime.run()
        assert closed.is_set()
        assert runtime.actor._worker is None
        assert runtime.actor_consumer._task is None
        assert asyncio.all_tasks() == {asyncio.current_task()}
        if failure == "feedback":
            assert sent == ["仅发一次"]
            assert "未进入 EventBus" in caplog.text and "入库确认超时" in caplog.text
        else:
            assert not sent

    asyncio.run(scenario())
