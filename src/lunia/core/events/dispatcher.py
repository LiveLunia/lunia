import asyncio
from collections.abc import Callable

from lunia.logging import get_logger

from .models import EventEnvelope, EventKind

logger = get_logger(__name__)

type EventReceiver = Callable[[EventEnvelope], None]


class EventDispatcher:
    """Lunia 内部事件分发器."""

    def __init__(self) -> None:
        self._receivers: dict[EventKind, list[EventReceiver]] = {}

    def subscribe(self, event_type: EventKind, receiver: EventReceiver) -> None:
        """订阅指定事件."""
        receivers = self._receivers.setdefault(event_type, [])

        if receiver not in receivers:
            receivers.append(receiver)

    def unsubscribe(self, event_type: EventKind, receiver: EventReceiver) -> None:
        """取消订阅指定事件."""
        receivers = self._receivers.get(event_type)

        if receivers is None:
            return

        if receiver in receivers:
            receivers.remove(receiver)

        if not receivers:
            del self._receivers[event_type]

    def dispatch(self, envelope: EventEnvelope) -> None:
        """向匹配的订阅者投递同一个信封。"""

        event_type = envelope.event.kind
        receivers = tuple(self._receivers.get(event_type, []))

        for receiver in receivers:
            try:
                receiver(envelope)
            except asyncio.QueueFull:
                logger.error(
                    "消费者邮箱已满，投递失败 event_type=%s event_id=%s",
                    event_type,
                    envelope.event_id,
                )
            except Exception:
                logger.exception(
                    "事件投递失败: event_type=%s",
                    event_type,
                )
