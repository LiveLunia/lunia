from dataclasses import dataclass
from itertools import groupby

from lunia.core.events.models import EventEnvelope
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.formatters.actor import format_actor_events
from lunia.formatters.models import PerceptionBlock
from lunia.llm.models import Message, TextPart


@dataclass(frozen=True, slots=True)
class ContextEntry:
    message: Message
    blocks: tuple[PerceptionBlock, ...]
    events: list[EventEnvelope]


def _format(
    events: list[EventEnvelope], previous: EventEnvelope | None
) -> list[ContextEntry]:
    blocks = format_actor_events(events, previous=previous)
    entries = []
    offset = 0
    for is_self, group in groupby(blocks, key=lambda block: block.is_self):
        parts = tuple(group)
        content = "\n\n".join(block.content for block in parts)
        message = Message("assistant" if is_self else "user", (TextPart(content),))
        end = offset + sum(len(block.event_ids) for block in parts)
        entries.append(ContextEntry(message, parts, events[offset:end]))
        offset = end
    return entries


class Context:
    """每段连续自身行为结束一轮；未获回应的外部经历保留在开放轮次。"""

    def __init__(self, max_turns: int) -> None:
        self._max_turns = max_turns
        self._cursor: int | None = None
        self.entries: list[ContextEntry] = []

    async def _restore(
        self, history: HistoryStore, key: ConversationKey
    ) -> list[tuple[int, EventEnvelope]]:
        rows = []
        before = None
        turns = 0
        was_self = False
        while page := await history.conversation(key, before=before):
            for seq, envelope in page:
                event = envelope.event
                is_self = event.actor_id == event.account_id
                if is_self and not was_self:
                    turns += 1
                    if turns > self._max_turns:
                        return rows[::-1]
                was_self = is_self
                rows.append((seq, envelope))
            before = page[-1][0]
        return rows[::-1]

    async def sync(self, history: HistoryStore, key: ConversationKey) -> list[Message]:
        if self._cursor is None:
            rows = await self._restore(history, key)
        else:
            rows = await history.conversation(key, after=self._cursor)
        if rows:
            previous = self.entries[-1].events[-1] if self.entries else None
            entries = self.entries + _format([event for _, event in rows], previous)
            # TODO: 改用 Token 预算，仍按完整轮次裁剪。
            ends = [
                i
                for i, entry in enumerate(entries, 1)
                if entry.message.role == "assistant"
                and (i == len(entries) or entries[i].message.role == "user")
            ]
            if len(ends) > self._max_turns:
                entries = entries[ends[-self._max_turns - 1] :]
                # 新窗口首条需要重新带上日期与环境。
                (entries[0],) = _format(entries[0].events, None)
            self.entries = entries
            self._cursor = rows[-1][0]
        return [entry.message for entry in self.entries]
