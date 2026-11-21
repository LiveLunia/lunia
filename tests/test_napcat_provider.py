import asyncio
from dataclasses import dataclass
from unittest.mock import AsyncMock

import pytest

from lunia.adapters.napcat.api import NapCatAPI
from lunia.adapters.napcat.client import NapCatClient
from lunia.adapters.napcat.provider import NapCatMessageProvider, NapCatUserProvider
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
        ("private", {"user_id": "10"}, None, None),
    ],
)
def test_send_message_maps_request_and_receipt(
    napcat_api: tuple[NapCatAPI, AsyncMock],
    conversation_type: ConversationType,
    target: dict[str, str],
    response_data: dict[str, object] | None,
    message_id: str | None,
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": response_data}
    provider = NapCatMessageProvider(api)

    result = asyncio.run(provider.send_message(conversation_type, "10", "你好"))

    assert result == SendMessageResult(message_id)
    call_api.assert_awaited_once_with(
        "send_msg",
        {"message_type": conversation_type, "message": "你好", **target},
        timeout=10.0,
    )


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
    router.register("qq", AdapterProviders(message=NapCatMessageProvider(api)))
    call_api.return_value = {
        "status": status,
        "retcode": retcode,
        reason_field: "平台策略拒绝",
    }

    with pytest.raises(
        ActionRejectedError,
        match=f"status='{status}', retcode={retcode}, reason='平台策略拒绝'",
    ):
        asyncio.run(router.execute(action))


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
    router.register("qq", AdapterProviders(message=NapCatMessageProvider(api)))

    with pytest.raises(TimeoutError, match="NapCat 请求超时"):
        asyncio.run(router.execute(SendMessage("qq", "private", "2", "你好")))
