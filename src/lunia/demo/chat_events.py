from collections.abc import Mapping

from lunia.core.actions.models import Poke
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import EventEnvelope, PokeEvent
from lunia.core.logging import get_logger
from lunia.core.providers import AdapterProviders
from lunia.formatters.ui import format_chat_event
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver

logger = get_logger(__name__)


async def log_chat_event(
    envelope: EventEnvelope,
    *,
    providers_by_adapter: Mapping[str, AdapterProviders],
    user_resolver: UserNameResolver,
    conversation_resolver: ConversationResolver,
) -> None:
    event = envelope.event
    if envelope.adapter_id is not None:
        providers = providers_by_adapter.get(envelope.adapter_id)

        if providers is not None:
            if providers.user is not None:
                await user_resolver.fetch_missing(event, providers.user)

            if providers.conversation is not None:
                await conversation_resolver.fetch_missing(event, providers.conversation)

    resolved = user_resolver.resolve(event)
    resolved = conversation_resolver.resolve(resolved)
    logger.info("%s", format_chat_event(resolved))


async def reply_to_poke(envelope: EventEnvelope, *, actions: ActionRouter) -> None:
    event = envelope.event
    if not isinstance(event, PokeEvent) or envelope.adapter_id is None:
        return

    if event.payload.target_id != event.account_id:
        return

    user_id = event.actor_id
    if user_id is None or user_id == event.account_id:
        return

    if event.conversation_type in ("group", "private"):
        await actions.execute(
            Poke(
                adapter_id=envelope.adapter_id,
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                user_id=user_id,
            )
        )
