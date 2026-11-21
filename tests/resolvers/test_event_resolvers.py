import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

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
