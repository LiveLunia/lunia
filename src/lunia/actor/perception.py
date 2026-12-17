from collections.abc import Mapping

from lunia.core.events.models import EventEnvelope, MessageEvent, PokeEvent
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.formatters.actor import format_actor_event
from lunia.logging import PERCEPTION_LOGGER_NAME, get_logger
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.event import resolve_event
from lunia.resolvers.username import UserNameResolver

perception_logger = get_logger(PERCEPTION_LOGGER_NAME)


async def perceive(
    envelope: EventEnvelope,
    *,
    history: HistoryStore,
    providers_by_adapter: Mapping[str, AdapterProviders],
    user_resolver: UserNameResolver,
    conversation_resolver: ConversationResolver,
) -> EventEnvelope | None:
    """去重、补全并记录一次角色感知。由 Actor 串行调用。"""
    event = envelope.event
    if isinstance(event, PokeEvent) and event.actor_id == event.account_id:
        if await history.get(envelope.event_id) is not None:
            return None
    if isinstance(event, MessageEvent) and event.actor_id == event.account_id:
        if await history.has_self_message(
            ConversationKey.of(envelope), event.payload.message_id
        ):
            return None

    resolved = await resolve_event(
        envelope,
        providers_by_adapter=providers_by_adapter,
        user_resolver=user_resolver,
        conversation_resolver=conversation_resolver,
    )

    await history.append(resolved)

    perception_logger.info("%s", format_actor_event(resolved.event))

    return resolved
