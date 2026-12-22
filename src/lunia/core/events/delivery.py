"""按信封 ID 关联总线投递和关键消费者结果，不保留聊天正文。"""

from collections import Counter, OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from .models import EventEnvelope, ObservationEvent, RecallEvent

type Dispatch = Literal["queued", "rejected", "dispatched", "partial", "cancelled"]
type Consumption = Literal[
    "accepted",
    "rejected",
    "processing",
    "handled",
    "persisted",
    "skipped",
    "failed",
    "cancelled",
]


def reserved(envelope: EventEnvelope, size: int, capacity: int) -> bool:
    # FIFO 顺序不变。大队列最多保留 16 个位置，小于 16 时保持原容量。
    return (
        size >= capacity - min(16, capacity // 16)
        and capacity >= 16
        and not (
            envelope.is_lunia_message
            or isinstance(envelope.event, (ObservationEvent, RecallEvent))
        )
    )


@dataclass(frozen=True, slots=True)
class Delivery:
    dispatch: Dispatch | None = None
    consumption: Consumption | None = None


class DeliveryLog:
    def __init__(self, limit: int = 4096):
        self._limit = limit
        self.on_gap: Callable[[EventEnvelope, str], None] | None = None
        self._recent: OrderedDict[str, Delivery] = OrderedDict()
        self.counts: Counter[str] = Counter()

    def reject(self, envelope: EventEnvelope, *, consumer: bool = False):
        if consumer:
            self.record(envelope.event_id, consumption="rejected")
        else:
            self.record(envelope.event_id, dispatch="rejected")
        if self.on_gap and (
            envelope.is_lunia_message
            or isinstance(envelope.event, (RecallEvent, ObservationEvent))
        ):
            self.on_gap(envelope, "consumer" if consumer else "bus")

    def get(self, event_id: str) -> Delivery:
        return self._recent.get(event_id, Delivery())

    def record(
        self,
        event_id: str,
        *,
        dispatch: Dispatch | None = None,
        consumption: Consumption | None = None,
    ) -> None:
        entry = Delivery() if dispatch in ("queued", "rejected") else self.get(event_id)
        if dispatch:
            self.counts["dispatch." + dispatch] += 1
            entry = replace(entry, dispatch=dispatch)
        if consumption:
            self.counts["consumption." + consumption] += 1
            entry = replace(entry, consumption=consumption)
        self._recent[event_id] = entry
        self._recent.move_to_end(event_id)
        if len(self._recent) > self._limit:
            self._recent.popitem(last=False)
