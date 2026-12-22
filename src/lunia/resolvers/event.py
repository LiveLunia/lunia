import asyncio
from collections.abc import Mapping
from dataclasses import replace

from lunia.core.events.models import EventEnvelope, ObservationEvent
from lunia.core.providers import AdapterProviders

from .conversation import ConversationResolver
from .username import UserNameResolver

LOOKUP_SECONDS = 0.75


async def resolve_event(
    envelope: EventEnvelope,
    *,
    providers_by_adapter: Mapping[str, AdapterProviders],
    user_resolver: UserNameResolver,
    conversation_resolver: ConversationResolver,
) -> EventEnvelope:
    """按来源 Adapter 补全事件中的用户与会话名称，返回新的 EventEnvelope 副本。

    缺少 adapter_id 或对应 Provider 时仅做缓存补全；不原地修改原始事件。
    """
    event = envelope.event
    if isinstance(event, ObservationEvent):
        return envelope

    if envelope.adapter_id is not None:
        providers = providers_by_adapter.get(envelope.adapter_id)

        if providers is not None:
            try:
                async with asyncio.timeout(LOOKUP_SECONDS):
                    if providers.user is not None:
                        await user_resolver.fetch_missing(event, providers.user)
                    if providers.conversation is not None:
                        await conversation_resolver.fetch_missing(
                            event, providers.conversation
                        )
            except TimeoutError:
                # 已写入的缓存仍可用于本次事件。身份字段从不由名称推断。
                pass

    resolved = user_resolver.resolve(event)
    resolved = conversation_resolver.resolve(resolved)

    return replace(envelope, event=resolved)
