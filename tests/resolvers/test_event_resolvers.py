import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from lunia.adapters.napcat.parser import parse_chat
from lunia.core.cache import ConversationCache, UserNameCache
from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    MessagePayload,
    PokeEvent,
    RecallEvent,
    TextSegment,
)
from lunia.core.providers import UserProvider
from lunia.formatters.ui import format_chat_event
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver


def _group_message() -> MessageEvent:
    return MessageEvent(
        platform="qq",
        account_id="1",
        conversation_type="group",
        conversation_id="10",
        conversation_name=None,
        actor_id="2",
        actor_name=None,
        actor_alias=None,
        timestamp=123,
        payload=MessagePayload("42", (TextSegment("hello"),)),
    )


def test_user_resolver_enriches_a_copy_using_provider_and_cache() -> None:
    resolver = UserNameResolver(UserNameCache())
    event = _group_message()
    envelope = EventEnvelope(event, adapter_id="napcat-main")
    resolver.resolve(replace(event, actor_alias="缓存群名片"))
    provider = AsyncMock(spec=UserProvider)
    provider.get_user_name.return_value = ("远程昵称", "远程群名片")

    asyncio.run(resolver.fetch_missing(event, provider))
    resolved = resolver.resolve(event)

    provider.get_user_name.assert_awaited_once_with(
        conversation_type="group", conversation_id="10", user_id="2"
    )
    assert resolved == replace(event, actor_name="远程昵称", actor_alias="缓存群名片")
    assert resolved is not event
    assert isinstance(resolved, MessageEvent)
    assert resolved.payload is event.payload
    assert envelope.event is event
    assert event.actor_name is None and event.actor_alias is None


def test_user_resolver_replaces_only_enriched_poke_and_recall_payloads() -> None:
    resolver = UserNameResolver(UserNameCache())
    message = _group_message()
    resolver.resolve(replace(message, actor_name="操作者"))
    resolver.resolve(
        replace(message, actor_id="3", actor_name="对方", actor_alias="名片")
    )
    notice = {"post_type": "notice", "self_id": 1, "group_id": 10, "time": 124}
    poke = parse_chat(
        {
            **notice,
            "notice_type": "notify",
            "sub_type": "poke",
            "user_id": 2,
            "target_id": 3,
        }
    )
    recall = parse_chat(
        {
            **notice,
            "notice_type": "group_recall",
            "operator_id": 2,
            "user_id": 3,
            "message_id": 42,
        }
    )
    assert isinstance(poke, PokeEvent)
    assert isinstance(recall, RecallEvent)

    resolved_poke = resolver.resolve(poke)
    resolved_recall = resolver.resolve(recall)

    assert resolved_poke == replace(
        poke,
        actor_name="操作者",
        payload=replace(poke.payload, target_name="对方", target_alias="名片"),
    )
    assert resolved_recall == replace(
        recall,
        actor_name="操作者",
        payload=replace(recall.payload, sender_name="对方", sender_alias="名片"),
    )
    assert poke.actor_name is None and recall.actor_name is None
    assert poke.payload.target_name is None and poke.payload.target_alias is None
    assert recall.payload.sender_name is None and recall.payload.sender_alias is None

    named_poke = replace(
        poke, payload=replace(poke.payload, target_name="事件目标", target_alias="")
    )
    named_recall = replace(
        recall,
        payload=replace(
            recall.payload, sender_name="事件发送者", sender_alias="事件名片"
        ),
    )
    assert resolver.resolve(named_poke) == replace(
        named_poke,
        actor_name="操作者",
        payload=replace(named_poke.payload, target_alias=None),
    )
    assert resolver.resolve(named_recall) == replace(named_recall, actor_name="操作者")


def test_event_names_take_priority_and_empty_card_uses_nickname() -> None:
    resolver = UserNameResolver(UserNameCache())
    event = replace(_group_message(), actor_name="事件昵称", actor_alias="")
    provider = AsyncMock(spec=UserProvider)

    asyncio.run(resolver.fetch_missing(event, provider))
    resolved = resolver.resolve(event)

    provider.get_user_name.assert_not_awaited()
    assert resolved.actor_name == "事件昵称"
    assert resolved.actor_alias is None
    assert format_chat_event(resolved).endswith(" <- 事件昵称: hello")
    assert event.actor_alias == ""


@pytest.mark.parametrize("remote_alias", ["", None])
def test_successful_lookup_without_alias_is_cached(remote_alias: str | None) -> None:
    resolver = UserNameResolver(UserNameCache())
    event = _group_message()
    provider = AsyncMock(spec=UserProvider)
    provider.get_user_name.return_value = ("远程昵称", remote_alias)

    async def scenario() -> None:
        await resolver.fetch_missing(event, provider)
        await resolver.fetch_missing(event, provider)

    asyncio.run(scenario())

    provider.get_user_name.assert_awaited_once()
    assert resolver.resolve(event) == replace(event, actor_name="远程昵称")


@pytest.mark.parametrize("failure", [None, ConnectionError("查询断开")])
def test_lookup_failure_keeps_available_names(failure: Exception | None) -> None:
    resolver = UserNameResolver(UserNameCache())
    event = replace(_group_message(), actor_name="事件昵称")
    provider = AsyncMock(spec=UserProvider)
    provider.get_user_name.return_value = None
    provider.get_user_name.side_effect = failure
    resolver.resolve(replace(event, actor_name="旧昵称"))

    asyncio.run(resolver.fetch_missing(event, provider))

    provider.get_user_name.assert_awaited_once()
    assert resolver.resolve(event) == event
    assert resolver.resolve(_group_message()).actor_name == "事件昵称"


def test_conversation_resolver_preserves_event_and_shared_payload() -> None:
    resolver = ConversationResolver(ConversationCache())
    event = _group_message()
    resolver.resolve(replace(event, conversation_name="已知群名"))

    resolved = resolver.resolve(event)
    different_group = replace(event, conversation_id="11")

    assert resolved == replace(event, conversation_name="已知群名")
    assert isinstance(resolved, MessageEvent)
    assert resolved.payload is event.payload
    assert event.conversation_name is None
    assert resolver.resolve(different_group) is different_group
