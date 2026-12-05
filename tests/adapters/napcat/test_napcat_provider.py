import asyncio
from dataclasses import dataclass
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.adapters.napcat.api import NapCatAPI
from lunia.adapters.napcat.client import NapCatClient
from lunia.adapters.napcat.provider import (
    NapCatConversationProvider,
    NapCatMessageProvider,
    NapCatUserProvider,
)
from lunia.core.actions.errors import ActionRejectedError, CapabilityError
from lunia.core.actions.executor import ActionExecutor
from lunia.core.actions.models import Action, Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import ConversationType
from lunia.core.providers import AdapterProviders


@pytest.fixture
def napcat_api(monkeypatch: pytest.MonkeyPatch) -> tuple[NapCatAPI, AsyncMock]:
    client = NapCatClient("ws://unused", "test-token")
    call_api = AsyncMock(spec=client.call_api)
    monkeypatch.setattr(client, "call_api", call_api)
    return NapCatAPI(client), call_api


@pytest.mark.parametrize(
    ("conversation_type", "target", "response_data", "message_id"),
    [
        ("group", {"group_id": "10"}, {"message_id": 42}, "42"),
        ("private", {"user_id": "10"}, {"message_id": "42"}, "42"),
    ],
)
def test_send_message_maps_request_and_receipt(
    napcat_api: tuple[NapCatAPI, AsyncMock],
    conversation_type: ConversationType,
    target: dict[str, str],
    response_data: dict[str, object],
    message_id: str,
) -> None:
    api, call_api = napcat_api
    callback = Mock()

    async def respond(*_args: object, **_kwargs: object) -> dict[str, object]:
        callback.assert_not_called()
        return {"status": "ok", "retcode": 0, "data": response_data}

    call_api.side_effect = respond
    provider = NapCatMessageProvider(api, on_message_sent=callback)

    result = asyncio.run(provider.send_message(conversation_type, "10", "你好"))

    assert result == SendMessageResult(message_id)
    callback.assert_called_once_with(conversation_type, "10", "你好", message_id)
    call_api.assert_awaited_once_with(
        "send_msg",
        {"message_type": conversation_type, "message": "你好", **target},
        timeout=10.0,
    )


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(None, id="no-data"),
        pytest.param({}, id="missing-id"),
        pytest.param({"message_id": ""}, id="empty-id"),
        pytest.param({"message_id": True}, id="boolean-id"),
        pytest.param({"message_id": 42.5}, id="float-id"),
        pytest.param({"message_id": " \t"}, id="whitespace-id"),
    ],
)
def test_send_without_valid_message_id_skips_callback(
    napcat_api: tuple[NapCatAPI, AsyncMock], data: object
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": data}
    callback = Mock()
    provider = NapCatMessageProvider(api, on_message_sent=callback)

    result = asyncio.run(provider.send_message("private", "10", "你好"))

    callback.assert_not_called()
    assert result == SendMessageResult()


def test_send_returns_message_id_without_callback(
    napcat_api: tuple[NapCatAPI, AsyncMock],
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": {"message_id": 42}}

    result = asyncio.run(
        NapCatMessageProvider(api).send_message("private", "10", "你好")
    )

    assert result == SendMessageResult("42")


def test_callback_failure_preserves_successful_send(
    napcat_api: tuple[NapCatAPI, AsyncMock], caplog: pytest.LogCaptureFixture
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": {"message_id": 42}}
    callback = Mock(side_effect=RuntimeError("callback failed"))
    provider = NapCatMessageProvider(api, on_message_sent=callback)

    result = asyncio.run(provider.send_message("private", "10", "你好"))

    assert result == SendMessageResult("42")
    callback.assert_called_once_with("private", "10", "你好", "42")
    assert "自身消息事件回流失败" in caplog.messages


@pytest.mark.parametrize(
    ("conversation_type", "params"),
    [
        ("group", {"group_id": "10", "user_id": "2"}),
        ("private", {"user_id": "2"}),
    ],
)
def test_poke_maps_request(
    napcat_api: tuple[NapCatAPI, AsyncMock],
    conversation_type: ConversationType,
    params: dict[str, str],
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0}
    provider = NapCatMessageProvider(api)

    assert asyncio.run(provider.send_poke(conversation_type, "10", "2")) is None
    call_api.assert_awaited_once_with("send_poke", params, timeout=10.0)


@pytest.mark.parametrize(
    ("conversation_type", "api_method", "api_params", "platform_names"),
    [
        (
            "group",
            "get_group_member_info",
            {"group_id": "10", "user_id": "2"},
            {"nickname": "昵称", "card": "群名片", "remark": "备注"},
        ),
        (
            "private",
            "get_stranger_info",
            {"user_id": "2", "no_cache": False},
            {"nickname": "昵称", "card": "群名片", "remark": "备注"},
        ),
    ],
)
def test_user_provider_reads_conversation_name(
    napcat_api: tuple[NapCatAPI, AsyncMock],
    conversation_type: ConversationType,
    api_method: str,
    api_params: dict[str, object],
    platform_names: dict[str, str],
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": platform_names}
    provider = NapCatUserProvider(api)

    result = asyncio.run(provider.get_user_name(conversation_type, "10", "2"))

    assert result == ("昵称", "群名片" if conversation_type == "group" else "备注")
    call_api.assert_awaited_once_with(api_method, api_params, timeout=10.0)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"status": "ok", "retcode": 0, "data": {"group_name": "离线群"}}, "离线群"),
        ({"status": "failed", "retcode": 0, "data": {"group_name": "不可用"}}, None),
        ({"status": "ok", "retcode": 100, "data": {"group_name": "不可用"}}, None),
        ({"status": "ok", "retcode": 0, "data": None}, None),
        ({"status": "ok", "retcode": 0, "data": {"group_name": 10}}, None),
    ],
    ids=[
        "success",
        "status-failure",
        "retcode-failure",
        "missing-data",
        "invalid-name",
    ],
)
def test_conversation_provider_reads_group_name(
    napcat_api: tuple[NapCatAPI, AsyncMock],
    response: dict[str, object],
    expected: str | None,
) -> None:
    api, call_api = napcat_api
    call_api.return_value = response

    result = asyncio.run(
        NapCatConversationProvider(api).get_conversation_name("group", "10")
    )

    assert result == expected
    call_api.assert_awaited_once_with(
        "get_group_info", {"group_id": "10"}, timeout=10.0
    )


def test_conversation_provider_ignores_private_chat(
    napcat_api: tuple[NapCatAPI, AsyncMock],
) -> None:
    api, call_api = napcat_api

    result = asyncio.run(
        NapCatConversationProvider(api).get_conversation_name("private", "10")
    )

    assert result is None
    call_api.assert_not_awaited()


def test_conversation_provider_handles_lookup_exception(
    napcat_api: tuple[NapCatAPI, AsyncMock], caplog: pytest.LogCaptureFixture
) -> None:
    api, call_api = napcat_api
    call_api.side_effect = ConnectionError("offline lookup failed")

    result = asyncio.run(
        NapCatConversationProvider(api).get_conversation_name("group", "10")
    )

    assert result is None
    call_api.assert_awaited_once()
    assert "NapCat 群聊资料查询失败" in caplog.messages


@pytest.mark.parametrize(
    ("action", "status", "retcode", "reason_field"),
    [
        (SendMessage("qq", "group", "10", "你好"), "failed", 0, "wording"),
        (Poke("qq", "group", "10", "2"), "ok", 1400, "message"),
    ],
)
def test_action_router_preserves_platform_rejection(
    napcat_api: tuple[NapCatAPI, AsyncMock],
    action: Action,
    status: str,
    retcode: int,
    reason_field: str,
) -> None:
    api, call_api = napcat_api
    router = ActionRouter()
    callback = Mock()
    router.register(
        "qq", AdapterProviders(message=NapCatMessageProvider(api, callback))
    )
    call_api.return_value = {
        "status": status,
        "retcode": retcode,
        reason_field: "平台策略拒绝",
        "data": {"message_id": 42},
    }

    with pytest.raises(
        ActionRejectedError,
        match=f"status='{status}', retcode={retcode}, reason='平台策略拒绝'",
    ):
        asyncio.run(router.execute(action))
    callback.assert_not_called()


def test_action_executor_rejects_unknown_action(
    napcat_api: tuple[NapCatAPI, AsyncMock],
) -> None:
    @dataclass(frozen=True, slots=True)
    class UnsupportedAction:
        adapter_id: str

    api, call_api = napcat_api
    providers = AdapterProviders(message=NapCatMessageProvider(api))

    with pytest.raises(
        CapabilityError, match="Adapter qq 不支持行动: UnsupportedAction"
    ):
        asyncio.run(ActionExecutor.execute(UnsupportedAction("qq"), providers))

    call_api.assert_not_awaited()


def test_transport_failure_reaches_the_action_caller(
    napcat_api: tuple[NapCatAPI, AsyncMock],
) -> None:
    api, call_api = napcat_api
    call_api.side_effect = TimeoutError("NapCat 请求超时")
    router = ActionRouter()
    callback = Mock()
    router.register(
        "qq", AdapterProviders(message=NapCatMessageProvider(api, callback))
    )

    with pytest.raises(TimeoutError, match="NapCat 请求超时"):
        asyncio.run(router.execute(SendMessage("qq", "private", "2", "你好")))
    callback.assert_not_called()
