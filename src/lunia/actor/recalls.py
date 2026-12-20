"""撤回可见性仅影响投影。平台操作始终使用 History 的最新状态。"""

from dataclasses import replace

from lunia.core.events.models import (
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    TextSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore


class RecallPolicy:
    """每个同步游标重新判定，避免依赖 Context 的裁剪或进程状态。"""

    def __init__(
        self, history: HistoryStore, key: ConversationKey, through: int
    ) -> None:
        self.history = history
        self.key = key
        self.through = through
        self.hidden: set[str] = set()
        self.retained: dict[str, int] = {}

    async def check(self, ids: set[str]) -> None:
        pending = ids - self.hidden - self.retained.keys()
        positions = await self.history.recall_positions(
            self.key, pending, through=self.through
        )
        for mid, cutoff in positions.items():
            original, last = await self.history.message_positions(
                self.key, mid, through=self.through, before=cutoff
            )
            # 相等表示角色本人发出；严格晚于原消息表示已参与对话。
            if original is not None and last is not None and original <= last < cutoff:
                self.retained[mid] = cutoff
            else:
                self.hidden.add(mid)

    def project(self, envelope: EventEnvelope) -> EventEnvelope:
        event = envelope.event
        if (
            not isinstance(event, MessageEvent)
            or event.payload.message_id not in self.hidden
        ):
            return envelope
        payload = replace(event.payload, segments=(TextSegment("[原消息已撤回]"),))
        return replace(envelope, event=replace(event, payload=payload))

    async def allows_anchor(self, event_id: str, *, image: str | None = None) -> bool:
        source = await self.history.get(event_id, through=self.through)
        if (
            not source
            or not isinstance(source.event, MessageEvent)
            or ConversationKey.of(source) != self.key
        ):
            return False
        if image is not None and not any(
            isinstance(s, ImageSegment) and s.resource_id == image
            for s in source.event.payload.segments
        ):
            return False
        mid = source.event.payload.message_id
        await self.check({mid})
        return mid not in self.hidden
