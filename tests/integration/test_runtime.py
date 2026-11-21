import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.client import NapCatClient
from lunia.core.events.models import ConversationType
from lunia.core.runtime import Runtime
from lunia.llm import LLMResponse, Message
from lunia.llm.protocols.openai import OpenAICompatibleClient


@pytest.mark.parametrize("conversation_type", ["group", "private"])
def test_napcat_events_reach_runtime_consumers(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    conversation_type: ConversationType,
) -> None:
    logger_name = "lunia.demo.chat_events"
    caplog.set_level(logging.INFO, logger=logger_name)
    is_group = conversation_type == "group"
    text = "Hello Lunia" if is_group else "Hello from private chat"
    main_url = "ws://127.0.0.1:3799"
    source_url = "ws://secondary.invalid"

    async def scenario() -> None:
        complete = AsyncMock(
            return_value=LLMResponse(content="离线模型回复", model="deepseek-flash")
        )
        monkeypatch.setattr(OpenAICompatibleClient, "complete", complete)
        runtime = Runtime(
            napcat_token="test-token", deepseek_api_key="test-key", test_qq="2"
        )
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

        monkeypatch.setattr(NapCatClient, "run", receive_events)
        monkeypatch.setattr(NapCatClient, "call_api", call_api)
        try:
            await asyncio.wait_for(runtime.run(), timeout=5)
        finally:
            await runtime.llm.close()

        complete.assert_awaited_once()
        assert complete.await_args.kwargs["model"] == "deepseek-flash"
        assert complete.await_args.kwargs["messages"][-1] == Message(
            role="user", content=text
        )
        send_target = {"group_id": "10"} if is_group else {"user_id": "2"}
        assert [call for call in api_calls if call[1] == "send_msg"] == [
            (
                source_url,
                "send_msg",
                {
                    "message_type": conversation_type,
                    "message": "离线模型回复",
                    **send_target,
                },
                10.0,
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
        expected_lookup_sources = [source_url, poke_url, main_url]
        assert [
            call[0] for call in api_calls if call[1] == lookup
        ] == expected_lookup_sources

    asyncio.run(scenario())

    messages = [
        record.getMessage() for record in caplog.records if record.name == logger_name
    ]
    assert len(messages) == 3
    assert messages[0].endswith(f": {text}")
    assert messages[1].endswith("戳了戳你")
    assert messages[2].endswith("撤回了一条消息")
