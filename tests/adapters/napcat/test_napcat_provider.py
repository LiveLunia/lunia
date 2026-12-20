import asyncio
from dataclasses import dataclass
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.adapters.napcat.api import NapCatAPI
from lunia.adapters.napcat.client import NapCatClient
from lunia.adapters.napcat.providers import (
    NapCatConversationProvider,
    NapCatGroupProvider,
    NapCatMessageProvider,
    NapCatUserProvider,
)
from lunia.core.actions.errors import ActionRejectedError, CapabilityError
from lunia.core.actions.executor import ActionExecutor
from lunia.core.actions.models import Action, Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import ConversationType, ReplySegment, TextSegment
from lunia.core.history.store import ConversationKey
from lunia.core.providers import AdapterProviders, GroupMember, GroupMemberList


def lookup_data(kind):
    data = {
        "self_id": 1,
        "message_id": 42,
        "message_type": kind,
        "sender": {"user_id": 2, "nickname": "Minai"},
        "time": 123,
        "user_id": 2,
        "message": [
            {"type": "reply", "data": {"id": "40"}},
            {"type": "text", "data": {"text": "原消息"}},
        ],
    }
    if kind == "group":
        data["group_id"] = 10
    else:
        data.update(sub_type="friend", target_id=2)
    return data


@pytest.mark.parametrize("kind", ["group", "private"])
def test_get_msg_checks_scope_and_parses_segments(napcat_api, kind):
    api, call = napcat_api
    provider = NapCatMessageProvider(api, adapter_id="main")
    key = ConversationKey("main", "1", kind, "10" if kind == "group" else "2")
    call.return_value = {"status": "ok", "retcode": 0, "data": lookup_data(kind)}
    result = asyncio.run(provider.read_message(key, "42"))
    call.assert_awaited_once_with("get_msg", {"message_id": "42"}, timeout=3.0)
    assert result is not None
    assert result.payload.segments == (ReplySegment("40"), TextSegment("原消息"))
    assert result.conversation_id == key.conversation_id


@pytest.mark.parametrize(
    ("kind", "override"),
    [
        (
            "private",
            {"user_id": 1, "sender": {"user_id": 1}, "post_type": "message_sent"},
        ),
        ("private", {"user_id": 3, "sender": {"user_id": 3}}),
        ("private", {"target_id": 3}),
        ("private", {"post_type": "message", "target_id": None}),
        ("private", {"group_id": 10}),
        ("private", {"sub_type": "group"}),
        ("group", {"message_id": 43}),
        ("group", {"self_id": None}),
        ("group", {"self_id": 3}),
        ("group", {"group_id": None}),
        ("group", {"group_id": 11}),
        ("group", {"message_type": "private"}),
        ("group", {"sender": {"user_id": 3}}),
        ("group", {"message": "CQ"}),
        ("group", {"message": [{"type": "text", "data": None}]}),
    ],
)
def test_get_msg_rejects_ambiguous_or_foreign_data(napcat_api, kind, override):
    api, call = napcat_api
    provider = NapCatMessageProvider(api, adapter_id="main")
    key = ConversationKey("main", "1", kind, "10" if kind == "group" else "2")
    call.return_value = {
        "status": "ok",
        "retcode": 0,
        "data": lookup_data(kind) | override,
    }
    assert asyncio.run(provider.read_message(key, "42")) is None


@pytest.mark.parametrize("outgoing", [False, True])
def test_private_get_msg_without_target_requires_proven_peer(napcat_api, outgoing):
    api, call = napcat_api
    provider = NapCatMessageProvider(api, adapter_id="main")
    key = ConversationKey("main", "1", "private", "2")
    data = lookup_data("private")
    del data["target_id"]
    data["post_type"] = "message"
    if outgoing:
        data.update(post_type="message_sent", user_id=1, sender={"user_id": 1})
    call.return_value = {"status": "ok", "retcode": 0, "data": data}
    event = asyncio.run(provider.read_message(key, "42"))
    if outgoing:
        assert event is None
    else:
        assert event is not None
        assert event.actor_id == event.conversation_id == "2"
        assert event.payload.segments[-1] == TextSegment("原消息")


def test_get_msg_rejects_wrong_adapter_before_query(napcat_api):
    api, call = napcat_api
    provider = NapCatMessageProvider(api, adapter_id="main")
    assert (
        asyncio.run(
            provider.read_message(ConversationKey("other", "1", "group", "10"), "42")
        )
        is None
    )
    call.assert_not_called()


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
    provider = NapCatMessageProvider(api, on_message_sent=callback, account=lambda: "1")

    result = asyncio.run(
        provider.send_message(
            conversation_type, "10", (TextSegment("你好"),), account_id="1"
        )
    )

    assert result == SendMessageResult(message_id)
    callback.assert_called_once_with(
        conversation_type, "10", (TextSegment("你好"),), message_id
    )
    call_api.assert_awaited_once_with(
        "send_msg",
        {
            "message_type": conversation_type,
            "message": [{"type": "text", "data": {"text": "你好"}}],
            **target,
        },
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
    provider = NapCatMessageProvider(api, on_message_sent=callback, account=lambda: "1")

    result = asyncio.run(
        provider.send_message("private", "10", (TextSegment("你好"),), account_id="1")
    )

    callback.assert_not_called()
    assert result == SendMessageResult()


def test_send_returns_message_id_without_callback(
    napcat_api: tuple[NapCatAPI, AsyncMock],
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": {"message_id": 42}}

    result = asyncio.run(
        NapCatMessageProvider(api, account=lambda: "1").send_message(
            "private", "10", (TextSegment("你好"),), account_id="1"
        )
    )

    assert result == SendMessageResult("42")


def test_callback_failure_preserves_successful_send(
    napcat_api: tuple[NapCatAPI, AsyncMock], caplog: pytest.LogCaptureFixture
) -> None:
    api, call_api = napcat_api
    call_api.return_value = {"status": "ok", "retcode": 0, "data": {"message_id": 42}}
    callback = Mock(side_effect=RuntimeError("callback failed"))
    provider = NapCatMessageProvider(api, on_message_sent=callback, account=lambda: "1")

    result = asyncio.run(
        provider.send_message("private", "10", (TextSegment("你好"),), account_id="1")
    )

    assert result == SendMessageResult("42")
    callback.assert_called_once_with("private", "10", (TextSegment("你好"),), "42")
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
    provider = NapCatMessageProvider(api, account=lambda: "1")

    assert (
        asyncio.run(provider.send_poke(conversation_type, "10", "2", account_id="1"))
        is None
    )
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
    provider = NapCatUserProvider(api, NapCatGroupProvider(api))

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
        (
            SendMessage("qq", "group", "10", (TextSegment("你好"),), account_id="1"),
            "failed",
            0,
            "wording",
        ),
        (Poke("qq", "group", "10", "2", account_id="1"), "ok", 1400, "message"),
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
        "qq",
        AdapterProviders(
            message=NapCatMessageProvider(api, callback, account=lambda: "1")
        ),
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
    providers = AdapterProviders(
        message=NapCatMessageProvider(api, account=lambda: "1")
    )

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
        "qq",
        AdapterProviders(
            message=NapCatMessageProvider(api, callback, account=lambda: "1")
        ),
    )

    with pytest.raises(TimeoutError, match="NapCat 请求超时"):
        asyncio.run(
            router.execute(
                SendMessage(
                    "qq", "private", "2", (TextSegment("你好"),), account_id="1"
                )
            )
        )
    callback.assert_not_called()


def test_group_members_share_normalization(napcat_api):
    api, call = napcat_api
    group = NapCatGroupProvider(api)
    row = {
        "group_id": 10,
        "user_id": 2,
        "nickname": "昵称",
        "card": "群名片",
        "raw": "忽略",
    }
    expected = GroupMember("10", "2", "昵称", "群名片")
    call.return_value = dict(status="ok", retcode=0, data=row)
    assert asyncio.run(group.get_member("10", "2")) == expected
    call.return_value = dict(
        status="ok", retcode=0, data=[row, dict(user_id="3", nickname=False)]
    )
    assert asyncio.run(group.list_members("10")) == GroupMemberList(
        (expected, GroupMember("10", "3", None, None)), False
    )
    call.assert_awaited_with("get_group_member_list", {"group_id": "10"}, timeout=10.0)
    assert asyncio.run(group.list_members("10", limit=1)) == GroupMemberList(
        (expected,), True
    )
    call.return_value = dict(
        status="ok", retcode=0, data=[dict(user_id=i) for i in range(1, 102)]
    )
    result = asyncio.run(group.list_members("10"))
    assert result is not None
    assert result.truncated and len(result.members) == 100
    call.return_value = dict(status="ok", retcode=0, data=[])
    assert asyncio.run(group.list_members("10")) == GroupMemberList((), False)


@pytest.mark.parametrize("limit", [0, -1, 101, True, 1.5])
def test_member_limit_before_io(napcat_api, limit):
    api, call = napcat_api
    with pytest.raises(ValueError):
        asyncio.run(NapCatGroupProvider(api).list_members("10", limit=limit))
    call.assert_not_awaited()


@pytest.mark.parametrize(
    "row",
    [None, {"group_id": 11, "user_id": 2}, {"user_id": False}, {"user_id": "all"}],
)
def test_member_invalid_identity(napcat_api, row):
    api, call = napcat_api
    group = NapCatGroupProvider(api)
    call.return_value = dict(status="ok", retcode=0, data=row)
    assert asyncio.run(group.get_member("10", "2")) is None
    call.return_value = dict(status="ok", retcode=0, data=[row])
    assert asyncio.run(group.list_members("10")) is None


def test_member_mismatch_and_failures(napcat_api):
    api, call = napcat_api
    group = NapCatGroupProvider(api)
    call.return_value = dict(status="ok", retcode=0, data={"user_id": 3})
    assert asyncio.run(group.get_member("10", "2")) is None
    call.return_value = dict(status="failed", retcode=1, data=[])
    assert asyncio.run(group.list_members("10")) is None
    call.side_effect = TimeoutError
    assert asyncio.run(group.get_member("10", "2")) is None
    assert asyncio.run(group.list_members("10")) is None
    call.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(group.list_members("10"))


def test_forward_nodes_are_scoped_and_bounded(napcat_api):
    from lunia.core.providers.message import ForwardNode

    api, call = napcat_api
    provider = NapCatMessageProvider(api, adapter_id="main", account=lambda: "1")
    key = ConversationKey("main", "1", "group", "10")
    call.return_value = {
        "status": "ok",
        "retcode": 0,
        "data": {
            "messages": [
                lookup_data("group"),
                {
                    "type": "node",
                    "data": {
                        "name": "A",
                        "content": [{"type": "text", "data": {"text": "hi"}}],
                    },
                },
            ]
        },
    }

    def read(k, n=2, c=100):
        return asyncio.run(provider.read_forward(k, "abc", max_nodes=n, max_chars=c))

    assert read(ConversationKey("main", "2", "group", "10")) is None
    assert read(ConversationKey("alt", "1", "group", "10")) is None
    call.assert_not_awaited()
    assert read(key) == (
        ForwardNode("Minai", (ReplySegment("40"), TextSegment("原消息"))),
        ForwardNode("A", (TextSegment("hi"),)),
    )
    call.assert_awaited_once_with("get_forward_msg", {"id": "abc"}, timeout=3.0)
    assert read(key, 1) is None and read(key, c=3) is None


def test_nested_forward_uses_inline_nodes_only_on_read(napcat_api):
    from lunia.core.events.models import ForwardSegment

    api, call = napcat_api
    account = "1"
    provider = NapCatMessageProvider(api, adapter_id="main", account=lambda: account)
    key = ConversationKey("main", "1", "group", "10")
    outer = lookup_data("group")
    outer["message"] = [
        {"type": "text", "data": {"text": "外层"}},
        {
            "type": "forward",
            "data": {"id": "nested", "content": [lookup_data("group")]},
        },
        {
            "type": "forward",
            "data": {"id": "too-big", "content": [lookup_data("group")] * 3},
        },
    ]
    call.return_value = {"status": "ok", "retcode": 0, "data": {"messages": [outer]}}
    nodes = asyncio.run(provider.read_forward(key, "abc", max_nodes=2, max_chars=12))
    assert nodes is not None
    (node,) = nodes
    assert node.segments[1] == ForwardSegment("nested")
    assert "原消息" not in repr(node)
    nested = node.embedded[1]()
    assert nested is not None and nested[0].segments[-1] == TextSegment("原消息")
    assert node.embedded[2]() is None
    account = "2"
    assert node.embedded[1]() is None
    call.assert_awaited_once()
