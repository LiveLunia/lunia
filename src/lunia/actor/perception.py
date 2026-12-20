from collections.abc import Mapping
from dataclasses import replace

from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    ObservationEvent,
    PokeEvent,
    RecallEvent,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.formatters.actor import format_actor_event
from lunia.formatters.ui import format_location
from lunia.logging import PERCEPTION_LOGGER_NAME, get_logger, trace
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.event import resolve_event
from lunia.resolvers.username import UserNameResolver
from lunia.resources.store import ResourceStore

from .media import register_media

perception_logger = get_logger(PERCEPTION_LOGGER_NAME)
logger = get_logger(__name__)


def display_projection(
    envelope: EventEnvelope, updates: list[str], reading: str
) -> None:
    """快照锁外补充模型实际使用的消息块和本轮临时读取结果。"""
    for body in (*updates, reading):
        if body:
            perception_logger.info(
                "%s %s",
                format_location(envelope.event),
                body,
                extra={"projection": True},
            )


async def prepare_event(
    envelope: EventEnvelope,
    *,
    history: HistoryStore,
    resources: ResourceStore | None = None,
    providers_by_adapter: Mapping[str, AdapterProviders],
    user_resolver: UserNameResolver,
    conversation_resolver: ConversationResolver,
) -> EventEnvelope | None:
    """串行准备事件；网络和媒体登记不占用快照锁。"""
    event = envelope.event
    if (
        isinstance(event, RecallEvent)
        and event.conversation_type == "private"
        and event.actor_id == event.account_id
    ):
        # 感知邮箱按序消费，此时排在通知之前的发送回执已经完成入库。
        adapter_id = envelope.adapter_id
        providers = providers_by_adapter.get(adapter_id) if adapter_id else None
        if not adapter_id or not providers or not providers.message:
            return None
        key = await providers.message.resolve_private_recall(adapter_id, event)
        if (
            not key
            or key.adapter_id != adapter_id
            or key.account_id != event.account_id
            or key.conversation_type != "private"
            or not key.conversation_id
            or key.conversation_id == event.account_id
        ):
            logger.warning("自身私聊撤回缺少唯一可信的原消息，已忽略")
            return None
        envelope = replace(
            envelope, event=replace(event, conversation_id=key.conversation_id)
        )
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

    if resources is not None and isinstance(resolved.event, MessageEvent):
        event = await register_media(
            resolved.event, resources, resolved.adapter_id, resolved.event_id
        )
        resolved = replace(resolved, event=event)
    return resolved


def display_event(resolved: EventEnvelope) -> None:
    trace(
        "HISTORY appended kind=%s event_id=%s", resolved.event.kind, resolved.event_id
    )

    if isinstance(resolved.event, ObservationEvent):
        # 最后一张图片可能没有后续模型请求，先展示已经入库的描述。
        perception_logger.info(
            "%s [我的感知] %s",
            format_location(resolved.event),
            resolved.event.payload.description,
        )
    else:
        perception_logger.info("%s", format_actor_event(resolved.event))
