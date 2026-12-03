import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.client import NapCatClient
from lunia.core.events.models import ConversationType
from lunia.core.runtime import Runtime
from lunia.harness import SessionKey, Turn
from lunia.llm import LLMRequest, LLMResponse, Message
from lunia.llm.models import TextPart
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.resources.models import BytesSource


@pytest.mark.parametrize(
    ("conversation_type", "empty_first_reply"),
    [("group", False), ("private", False), ("private", True)],
    ids=["group", "private", "empty-filtered-reply"],
)
def test_napcat_events_reach_runtime_consumers(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    conversation_type: ConversationType,
    empty_first_reply: bool,
) -> None:
    logger_name = "lunia.demo.chat_events"
    caplog.set_level(logging.INFO, logger=logger_name)
    is_group = conversation_type == "group"
    text = "Hello Lunia" if is_group else "Hello from private chat"
    follow_up = "Lunia, remember me?"
    first_reply_parts = (
        () if empty_first_reply else (TextPart("离线模型"), TextPart("回复"))
    )
    first_reply = "离线模型回复"
    second_reply = "离线模型再次回复"
    first_assistant = Message(role="assistant", content=first_reply_parts)
    second_assistant = Message(role="assistant", content=(TextPart(second_reply),))
    main_url = "ws://127.0.0.1:3799"
    source_url = "ws://secondary.invalid"

    async def scenario() -> None:
        complete = AsyncMock(
            side_effect=[
                LLMResponse(
                    message=first_assistant,
                    model="deepseek-flash",
                    finish_reason="content_filter" if empty_first_reply else "stop",
                ),
                LLMResponse(
                    message=second_assistant,
                    model="deepseek-flash",
                    finish_reason="stop",
                ),
            ]
        )
        monkeypatch.setattr(OpenAICompatibleClient, "complete", complete)
        runtime = Runtime(
            napcat_token="test-token", deepseek_api_key="test-key", test_qq="2"
        )
        assert runtime.tool_registry.definitions() == ()
        source = NapCatAdapter("secondary", runtime.bus, source_url, "test-token")
        runtime.register_adapter(source)
        poke_source = runtime.adapter if is_group else source
        api_calls: list[tuple[str, str, dict[str, object], float | None]] = []

        async def call_api(
            client: NapCatClient,
            action: str,
            params: dict[str, object],
            timeout: float | None = 10.0,
        ) -> dict[str, object]:
            api_calls.append((client.url, action, params, timeout))
            return {"status": "ok", "retcode": 0, "data": None}

        async def receive_events(client: NapCatClient) -> None:
            assert client.url == main_url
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
            poke_source.on_event(
                {
                    **common,
                    "post_type": "notice",
                    "notice_type": "notify",
                    "sub_type": "poke",
                    "target_id": 1,
                }
            )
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
        with pytest.raises(RuntimeError, match="LLMManager 已关闭"):
            await runtime.llm.complete(LLMRequest(model="chat", messages=[]))

        system = Message(
            role="system", content=(TextPart("你是小鸽子，一个自然可爱的虚拟角色。"),)
        )
        first_user = Message(role="user", content=(TextPart(text),))
        first_turn = [] if empty_first_reply else [first_user, first_assistant]
        second_user = Message(role="user", content=(TextPart(follow_up),))
        assert [call.kwargs for call in complete.await_args_list] == [
            {
                "model": "deepseek-flash",
                "max_tokens": None,
                "tools": (),
                "messages": [system, first_user],
            },
            {
                "model": "deepseek-flash",
                "max_tokens": None,
                "tools": (),
                "messages": [system, *first_turn, second_user],
            },
        ]
        conversation_id = "10" if is_group else "2"
        key = SessionKey("secondary", conversation_type, conversation_id)
        expected_turns = [Turn(tuple(first_turn))] if first_turn else []
        assert runtime.session_store.get_or_create(key).turns == [
            *expected_turns,
            Turn((second_user, second_assistant)),
        ]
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
            for reply in (
                [second_reply] if empty_first_reply else [first_reply, second_reply]
            )
        ]
        poke_params = (
            {"group_id": "10", "user_id": "2"} if is_group else {"user_id": "2"}
        )
        poke_url = main_url if is_group else source_url
        assert [call for call in api_calls if call[1] == "send_poke"] == [
            (poke_url, "send_poke", poke_params, 10.0)
        ]
        lookup = "get_group_member_info" if is_group else "get_stranger_info"
        expected_lookup_sources = [
            source_url,
            poke_url,
            main_url,
            source_url,
            source_url,
        ]
        assert [
            call[0] for call in api_calls if call[1] == lookup
        ] == expected_lookup_sources

    asyncio.run(scenario())

    messages = [
        record.getMessage() for record in caplog.records if record.name == logger_name
    ]
    assert len(messages) == 5
    assert messages[0].endswith(f": {text}")
    assert messages[1].endswith("戳了戳你")
    assert messages[2].endswith("撤回了一条消息")
    assert messages[3].endswith(f": {follow_up}")
    assert messages[4].endswith("<- 你: Lunia 已发送")
    assert messages[4].startswith("[群聊 | (10)" if is_group else "[私聊] <- ")


@pytest.mark.parametrize("start_fails", [False, True])
def test_runtime_releases_owned_resources(
    monkeypatch: pytest.MonkeyPatch,
    start_fails: bool,
) -> None:
    async def scenario() -> None:
        runtime = Runtime(
            napcat_token="test-token", deepseek_api_key="test-key", test_qq="2"
        )
        resource = runtime.resources.register(BytesSource(b"offline"))
        monkeypatch.setattr(NapCatClient, "run", AsyncMock())
        try:
            if start_fails:
                monkeypatch.setattr(
                    runtime.adapter,
                    "start",
                    AsyncMock(side_effect=RuntimeError("连接任务启动失败")),
                )
                with pytest.raises(RuntimeError, match="连接任务启动失败"):
                    await asyncio.wait_for(runtime.run(), timeout=1)
            else:
                await asyncio.wait_for(runtime.run(), timeout=1)

            with pytest.raises(RuntimeError, match="LLMManager 已关闭"):
                await runtime.llm.complete(LLMRequest(model="chat", messages=[]))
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
) -> None:
    async def scenario() -> None:
        runtime = Runtime(
            napcat_token="test-token", deepseek_api_key="test-key", test_qq="2"
        )
        connected = asyncio.Event()
        generating = asyncio.Event()
        bus_stopped = asyncio.Event()
        release_reply = asyncio.Event()
        steps: list[str] = []
        stop_bus = runtime.bus.stop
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

        async def complete(**_kwargs: object) -> LLMResponse:
            generating.set()
            await release_reply.wait()
            assert await runtime.resources.read(resource.id) == image_data
            return LLMResponse(
                message=Message(role="assistant", content=(TextPart("排空期间回复"),)),
                model="deepseek-flash",
                finish_reason="stop",
            )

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
            return {"status": "ok", "retcode": 0, "data": None}

        async def finish_bus() -> None:
            await stop_bus()
            bus_stopped.set()
            if bus_close_fails:
                raise RuntimeError("总线关闭失败")

        async def finish_llm() -> None:
            await close_llm()
            steps.append("LLM closed")

        async def finish_resources() -> None:
            await close_resources()
            steps.append("resources closed")

        monkeypatch.setattr(NapCatClient, "run", keep_connection)
        monkeypatch.setattr(NapCatClient, "call_api", call_api)
        model = AsyncMock(side_effect=complete)
        monkeypatch.setattr(OpenAICompatibleClient, "complete", model)
        monkeypatch.setattr(runtime.bus, "stop", finish_bus)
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
                task.cancel()
                await bus_stopped.wait()
                assert steps == []
                # 模拟关闭输入后、连接仍开着时到达的新上报。
                runtime.adapter.on_event({**event, "message_id": 43})
                release_reply.set()
                with pytest.raises(asyncio.CancelledError):
                    await task

            assert steps == [
                "reply sent",
                "NapCat closed",
                "LLM closed",
                "resources closed",
            ]
            model.assert_awaited_once()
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
