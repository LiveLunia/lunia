import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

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
from lunia.core.providers import AdapterProviders, ConversationProvider, UserProvider
from lunia.formatters.ui import format_chat_event
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.event import resolve_event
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


def test_resolve_event_routes_lookups_and_preserves_original_envelope() -> None:
    event = _group_message()
    envelope = EventEnvelope(event, "napcat-main")
    user = AsyncMock(spec=UserProvider)
    user.get_user_name.return_value = ("远程昵称", "远程群名片")
    conversation = AsyncMock(spec=ConversationProvider)
    conversation.get_conversation_name.return_value = "远程群名"
    unused = AsyncMock(spec=UserProvider)

    resolved = asyncio.run(
        resolve_event(
            envelope,
            providers_by_adapter={
                "napcat-other": AdapterProviders(user=unused),
                "napcat-main": AdapterProviders(user=user, conversation=conversation),
            },
            user_resolver=UserNameResolver(UserNameCache()),
            conversation_resolver=ConversationResolver(ConversationCache()),
        )
    )

    assert resolved.event_id == envelope.event_id
    assert resolved.created_at == envelope.created_at
    assert resolved.adapter_id == "napcat-main"
    assert resolved.event == replace(
        event,
        actor_name="远程昵称",
        actor_alias="远程群名片",
        conversation_name="远程群名",
    )
    assert resolved is not envelope and resolved.event is not event
    assert isinstance(resolved.event, MessageEvent)
    assert resolved.event.payload is event.payload
    assert envelope.event is event and event == _group_message()
    user.get_user_name.assert_awaited_once_with(
        conversation_type="group", conversation_id="10", user_id="2"
    )
    conversation.get_conversation_name.assert_awaited_once_with(
        conversation_type="group", conversation_id="10"
    )
    unused.get_user_name.assert_not_awaited()


@pytest.mark.parametrize("adapter_id", [None, "unregistered", "without-providers"])
def test_resolve_event_uses_cache_when_remote_lookup_is_unavailable(
    adapter_id: str | None,
) -> None:
    event = _group_message()
    envelope = EventEnvelope(event, adapter_id)
    user_resolver = UserNameResolver(UserNameCache())
    conversation_resolver = ConversationResolver(ConversationCache())
    learned = replace(
        event,
        actor_name="缓存昵称",
        actor_alias="缓存名片",
        conversation_name="缓存群名",
    )
    user_resolver.resolve(learned)
    conversation_resolver.resolve(learned)
    unused = AsyncMock(spec=UserProvider)

    resolved = asyncio.run(
        resolve_event(
            envelope,
            providers_by_adapter={
                "napcat-main": AdapterProviders(user=unused),
                "without-providers": AdapterProviders(),
            },
            user_resolver=user_resolver,
            conversation_resolver=conversation_resolver,
        )
    )

    assert resolved == replace(envelope, event=learned)
    assert resolved is not envelope
    assert envelope.event is event and event == _group_message()
    unused.get_user_name.assert_not_awaited()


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
    assert resolver.resolve(event) is event
    named = replace(event, conversation_name="已知群名")
    assert resolver.resolve(named) is named

    resolved = resolver.resolve(event)
    assert resolved == replace(event, conversation_name="已知群名")
    assert isinstance(resolved, MessageEvent)
    assert resolved.payload is event.payload
    assert event.conversation_name is None
    for other in (
        replace(event, conversation_id="11"),
        replace(event, account_id="3"),
        replace(event, platform="telegram"),
        replace(event, conversation_type="private"),
    ):
        assert resolver.resolve(other) is other


def test_conversation_resolver_fetches_once_and_prefers_event_name() -> None:
    resolver = ConversationResolver(ConversationCache())
    event = _group_message()
    provider = AsyncMock(spec=ConversationProvider)
    provider.get_conversation_name.return_value = "远程群名"
    named = replace(event, conversation_name="上报群名")
    other_group = replace(named, conversation_id="11")

    async def scenario() -> None:
        await resolver.fetch_missing(other_group, provider)
        provider.get_conversation_name.assert_not_awaited()
        assert (
            resolver.resolve(replace(other_group, conversation_name=None))
            == other_group
        )
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event).conversation_name == "远程群名"
        await resolver.fetch_missing(event, provider)
        await resolver.fetch_missing(named, provider)
        assert resolver.resolve(event).conversation_name == "上报群名"
        assert resolver.resolve(named) is named

    asyncio.run(scenario())

    provider.get_conversation_name.assert_awaited_once_with(
        conversation_type="group", conversation_id="10"
    )


def test_conversation_resolver_does_not_look_up_or_cache_private_names() -> None:
    resolver = ConversationResolver(ConversationCache())
    event = replace(_group_message(), conversation_type="private")
    named = replace(event, conversation_name="私聊备注")
    provider = AsyncMock(spec=ConversationProvider)

    asyncio.run(resolver.fetch_missing(event, provider))

    provider.get_conversation_name.assert_not_awaited()
    assert resolver.resolve(named) is named
    assert resolver.resolve(event) is event


@pytest.mark.parametrize(
    "first_result",
    [
        pytest.param(None, id="missing-name"),
        pytest.param(ConnectionError("offline name lookup failed"), id="exception"),
        pytest.param("", id="empty-name"),
        pytest.param(" \t\n", id="whitespace-name"),
    ],
)
def test_failed_conversation_lookup_can_be_retried(
    first_result: str | Exception | None,
) -> None:
    resolver = ConversationResolver(ConversationCache())
    event = _group_message()
    provider = AsyncMock(spec=ConversationProvider)
    provider.get_conversation_name.side_effect = [first_result, "重试群名"]

    async def scenario() -> None:
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event) is event
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event).conversation_name == "重试群名"

    asyncio.run(scenario())

    assert provider.get_conversation_name.await_count == 2


def test_conversation_lookup_does_not_overwrite_name_learned_while_waiting() -> None:
    resolver = ConversationResolver(ConversationCache())
    event = _group_message()
    provider = AsyncMock(spec=ConversationProvider)

    async def scenario() -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def lookup(**_kwargs: object) -> str:
            started.set()
            await release.wait()
            return "旧群名"

        provider.get_conversation_name.side_effect = lookup
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            fetch = tasks.create_task(resolver.fetch_missing(event, provider))
            await started.wait()
            assert not fetch.done()
            named = replace(event, conversation_name="新群名")
            assert resolver.resolve(named) is named
            release.set()

    asyncio.run(scenario())

    provider.get_conversation_name.assert_awaited_once()
    assert resolver.resolve(event).conversation_name == "新群名"


@pytest.mark.parametrize("name", ["", " \t\n"], ids=["empty", "whitespace"])
def test_conversation_resolver_uses_fetched_name_for_blank_event_name(
    name: str,
) -> None:
    resolver = ConversationResolver(ConversationCache())
    event = replace(_group_message(), conversation_name=name)
    provider = AsyncMock(spec=ConversationProvider)
    provider.get_conversation_name.return_value = "远程群名"

    async def scenario() -> None:
        assert resolver.resolve(event).conversation_name is None
        await resolver.fetch_missing(event, provider)
        await resolver.fetch_missing(event, provider)

    asyncio.run(scenario())

    provider.get_conversation_name.assert_awaited_once()
    assert resolver.resolve(event).conversation_name == "远程群名"
    assert resolver.resolve(_group_message()).conversation_name == "远程群名"


@pytest.fixture
def cache_clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    clock = Mock(return_value=0.0)
    monkeypatch.setattr("lunia.core.cache.time", SimpleNamespace(monotonic=clock))
    return clock


def test_user_resolver_queries_provider_again_after_expiry(cache_clock: Mock) -> None:
    resolver = UserNameResolver(UserNameCache(ttl=10.0))
    event = _group_message()
    provider = AsyncMock(spec=UserProvider)
    provider.get_user_name.side_effect = [("旧昵称", None), ("新昵称", "新名片")]

    async def scenario() -> None:
        await resolver.fetch_missing(event, provider)
        cache_clock.return_value = 9.0
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event) == replace(event, actor_name="旧昵称")
        provider.get_user_name.assert_awaited_once()

        cache_clock.return_value = 10.0
        assert resolver.resolve(event) is event
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event) == replace(
            event, actor_name="新昵称", actor_alias="新名片"
        )

    asyncio.run(scenario())

    assert (
        provider.get_user_name.await_args_list
        == [call(conversation_type="group", conversation_id="10", user_id="2")] * 2
    )


def test_conversation_resolver_queries_provider_again_after_expiry(
    cache_clock: Mock,
) -> None:
    resolver = ConversationResolver(ConversationCache(ttl=10.0))
    event = _group_message()
    provider = AsyncMock(spec=ConversationProvider)
    provider.get_conversation_name.side_effect = ["旧群名", "新群名"]

    async def scenario() -> None:
        await resolver.fetch_missing(event, provider)
        cache_clock.return_value = 9.0
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event).conversation_name == "旧群名"
        provider.get_conversation_name.assert_awaited_once()

        cache_clock.return_value = 10.0
        assert resolver.resolve(event) is event
        await resolver.fetch_missing(event, provider)
        assert resolver.resolve(event).conversation_name == "新群名"

    asyncio.run(scenario())

    assert (
        provider.get_conversation_name.await_args_list
        == [call(conversation_type="group", conversation_id="10")] * 2
    )


@pytest.mark.parametrize("card,name", [("名片", "名片"), (None, "昵称")])
def test_group_mentions_use_scoped_names(card, name):
    from lunia.core.events.models import AtSegment
    from lunia.formatters.ui import format_segments

    resolver = UserNameResolver(UserNameCache())
    event = replace(
        _group_message(),
        actor_name="发送者",
        actor_alias="发送者",
        payload=MessagePayload(
            "42", (AtSegment("7"), AtSegment("7"), AtSegment("all"))
        ),
    )
    provider = AsyncMock(spec=UserProvider)
    provider.get_user_name.return_value = ("昵称", card)
    asyncio.run(resolver.fetch_missing(event, provider))
    asyncio.run(resolver.fetch_missing(event, provider))
    provider.get_user_name.assert_awaited_once_with(
        conversation_type="group", conversation_id="10", user_id="7"
    )
    result = resolver.resolve(event)
    assert isinstance(result, MessageEvent)
    assert result.payload.segments[0] == AtSegment("7", name)
    assert (
        format_segments(result.payload.segments).strip() == f"@{name} @{name} @全体成员"
    )
    assert "@7 " in format_segments(event.payload.segments)


def test_targets_share_timeout_and_keep_partial_cache(monkeypatch):
    from lunia.core.events.models import AtSegment

    monkeypatch.setattr("lunia.resolvers.event.LOOKUP_SECONDS", 0.04)

    async def run():
        user = AsyncMock(spec=UserProvider)

        async def lookup(**kwargs):
            if user.get_user_name.await_count == 1:
                return ("cached", "alias")
            await asyncio.Future()

        user.get_user_name.side_effect = lookup
        event = replace(
            _group_message(),
            payload=MessagePayload("1", tuple(AtSegment(str(i)) for i in range(3, 10))),
        )
        async with asyncio.timeout(1):
            result = await resolve_event(
                EventEnvelope(event, "main"),
                providers_by_adapter={"main": AdapterProviders(user=user)},
                user_resolver=UserNameResolver(UserNameCache()),
                conversation_resolver=ConversationResolver(ConversationCache()),
            )
        assert result.event.actor_name == "cached"
        assert result.event.actor_id == event.actor_id
        assert user.get_user_name.await_count == 2

    asyncio.run(run())
