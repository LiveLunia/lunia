from collections.abc import Mapping
from dataclasses import replace

from lunia.core.events.models import EventEnvelope
from lunia.core.providers import AdapterProviders

from .conversation import ConversationResolver
from .username import UserNameResolver


async def resolve_event(
    envelope: EventEnvelope,
    *,
    providers_by_adapter: Mapping[str, AdapterProviders],
    user_resolver: UserNameResolver,
    conversation_resolver: ConversationResolver,
) -> EventEnvelope:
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

    return replace(envelope, event=resolved)
