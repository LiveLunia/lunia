from dataclasses import dataclass
from itertools import chain, groupby
from zoneinfo import ZoneInfo

from lunia.actor.policy import DEFAULT_POLICY, ActorPolicy
from lunia.actor.settings import ContextSettings
from lunia.core.events.models import (
    EventEnvelope,
    ForwardSegment,
    ImageSegment,
    MessageEvent,
    ObservationEvent,
    RecallEvent,
    RecordSegment,
    TextSegment,
    VideoSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.identity import MessageKey
from lunia.formatters.actor import format_actor_events, format_quote
from lunia.formatters.models import PerceptionBlock
from lunia.llm.models import Message, TextPart

from .quotes import DEFAULT_QUOTES, QuoteConfig, QuoteReader, Replies, walk_quotes
from .recalls import RecallPolicy
from .references import ShortIndex


@dataclass(frozen=True, slots=True)
class ContextEntry:
    message: Message
    blocks: tuple[PerceptionBlock, ...]
    events: list[EventEnvelope]


def _is_self(envelope: EventEnvelope) -> bool:
    return envelope.is_lunia_message


def _format(
    events: list[EventEnvelope],
    previous: EventEnvelope | None,
    indices: dict[str, int],
    messages: dict[str, int],
    notes: dict[str, dict[int, str]],
    quotes: dict[str, dict[int, str]],
    retained: set[str],
    settings: ContextSettings,
) -> ContextEntry:
    blocks = tuple(
        format_actor_events(
            events,
            message_indices=messages,
            previous=previous,
            resource_indices=indices,
            notes=notes,
            quotes=quotes,
            retained=retained,
            timezone=ZoneInfo(settings.timezone),
            time_gap_minutes=settings.time_gap_minutes,
        )
    )
    content = "\n\n".join(block.content for block in blocks)
    message = Message(
        "assistant" if blocks[0].is_self else "user", (TextPart(content),)
    )
    return ContextEntry(message, blocks, events)


class Context:
    """每段连续自身行为结束一轮；未获回应的外部经历保留在开放轮次。"""

    def __init__(
        self,
        max_turns: int | None,
        quotes: QuoteConfig = DEFAULT_QUOTES,
        policy: ActorPolicy = DEFAULT_POLICY,
        settings: ContextSettings | None = None,
    ) -> None:
        self.settings = settings or ContextSettings()
        self.config = quotes
        self.policy = policy
        self.replies: Replies = {}
        self.recalls: RecallPolicy | None = None
        self.key: ConversationKey | None = None
        self.resources = ShortIndex[str]()
        self.messages = ShortIndex[MessageKey]()
        self._max_turns = max_turns
        self._cursor: int | None = None
        self.entries: list[ContextEntry] = []
        self.updates: list[str] = []
        self._descriptions: dict[str, str] = {}
        self._notes: dict[str, dict[int, str]] = {}

    def close(self) -> None:
        self.replies.clear()
        self.recalls = None
        self.resources.clear()
        self.messages.clear()
        self.entries.clear()
        self.updates.clear()
        self._descriptions.clear()
        self._notes.clear()

    def quote_reader(self, history: HistoryStore) -> QuoteReader:
        assert (
            self.key is not None
            and self._cursor is not None
            and self.recalls is not None
        )
        return QuoteReader(
            history,
            self.key,
            self._cursor,
            chain.from_iterable(entry.events for entry in self.entries),
            self.config,
            self.recalls,
            self.policy,
        )

    async def detached_description(self, history: HistoryStore, rid: str) -> str | None:
        """续接时图片已被裁出窗口，仍按同步游标取回刚确认的感知。"""
        assert self.key is not None and self._cursor is not None
        notes = await history.latest_observations(self.key, {rid}, through=self._cursor)
        return notes.get(rid)

    def unseen_images(self, envelope: EventEnvelope) -> dict[str, str]:
        if not isinstance(envelope.event, MessageEvent):
            return {}
        if self.recalls and envelope.event.payload.message_id in self.recalls.hidden:
            return {}
        # 排队期间触发消息可能已被裁剪，不能从原始信封重新引入图片。
        if not any(
            item.event_id == envelope.event_id
            for entry in reversed(self.entries)
            for item in reversed(entry.events)
        ):
            return {}
        return {
            segment.resource_id: envelope.event_id
            for segment in envelope.event.payload.segments
            if isinstance(segment, ImageSegment)
            and segment.resource_id
            and segment.resource_id not in self._descriptions
        }

    def media_sources(
        self, kind: type[ImageSegment] | type[ForwardSegment]
    ) -> dict[str, str]:
        quoted = {
            seg.resource_id: quote.anchor
            for quote in walk_quotes(self.replies)
            for seg in quote.media()
            if isinstance(seg, kind) and seg.resource_id
        }
        return quoted | {
            segment.resource_id: envelope.event_id
            for entry in self.entries
            for envelope in entry.events
            if isinstance(envelope.event, MessageEvent)
            for segment in envelope.event.payload.segments
            if isinstance(segment, kind) and segment.resource_id
        }

    def image_sources(self) -> dict[str, str]:
        return self.media_sources(ImageSegment)

    async def _restore(
        self, history: HistoryStore, key: ConversationKey, before: int | None
    ) -> list[tuple[int, EventEnvelope]]:
        rows = []
        turns = 0
        was_self = False
        # 已保留文本本身超过预算时，继续向前读也不能保留更早的整轮。
        # 4 bytes/token 比最低校准系数下的 3/0.8 更保守。跳过撤回及屏蔽的文本。
        text_bytes = 0
        recalled: set[str] = set()
        while page := await history.conversation(key, before=before):
            for seq, envelope in page:
                if isinstance(envelope.event, ObservationEvent):
                    rows.append((seq, envelope))
                    continue
                if not self.policy.accepts(envelope):
                    continue
                event = envelope.event
                if isinstance(event, RecallEvent):
                    recalled.add(event.payload.message_id)
                is_self = _is_self(envelope)
                if is_self and not was_self:
                    turns += 1
                    if (self._max_turns is not None and turns > self._max_turns) or (
                        self._max_turns is None
                        and text_bytes > 4 * self.settings.token_budget
                    ):
                        return rows[::-1]
                if (
                    isinstance(event, MessageEvent)
                    and event.payload.message_id not in recalled
                ):
                    text_bytes += sum(
                        len(s.text.encode())
                        for s in event.payload.segments
                        if isinstance(s, TextSegment)
                    )
                was_self = is_self
                rows.append((seq, envelope))
            before = page[-1][0]
        return rows[::-1]

    async def trim(self, history: HistoryStore, trigger: str) -> list[Message] | None:
        """只移除当前触发之前、以角色反馈结尾的完整旧轮。"""
        assert self.key is not None
        start = count = 0
        for i, entry in enumerate(self.entries[:-1], 1):
            if any(e.event_id == trigger for e in entry.events):
                break
            if _is_self(entry.events[-1]) and not _is_self(self.entries[i].events[0]):
                start = i
                count += 1
                if count >= self.settings.trim_turns:
                    break
        if not start:
            return None
        return await self.sync(history, self.key, drop=start)

    async def sync(
        self,
        history: HistoryStore,
        key: ConversationKey,
        *,
        trigger: str | None = None,
        through: int | None = None,
        drop: int = 0,
    ) -> list[Message]:
        self.updates.clear()
        if self.key is None:
            self.key = key
        elif self.key != key:
            raise ValueError("Context belongs to a different conversation")
        before = through + 1 if through is not None else None
        if drop:
            rows = []
        elif self._cursor is None:
            rows = await self._restore(history, key, before)
        else:
            rows = await history.conversation(key, after=self._cursor, before=before)
        if rows or drop:
            cursor = rows[-1][0] if rows else self._cursor
            assert cursor is not None
            groups = [entry.events for entry in self.entries]
            chat = (
                e
                for _, e in rows
                if not isinstance(e.event, ObservationEvent) and self.policy.accepts(e)
            )
            groups.extend(list(group) for _, group in groupby(chat, _is_self))
            # 显式轮数仅供独立调用方使用。Runtime 使用请求预算。
            ends = [
                i
                for i, group in enumerate(groups, 1)
                if _is_self(group[0])
                and (i == len(groups) or not _is_self(groups[i][0]))
            ]
            start = drop or (
                ends[-self._max_turns - 1]
                if self._max_turns is not None and len(ends) > self._max_turns
                else 0
            )
            groups = groups[start:]
            keys = {
                e.event_id: MessageKey.of(e)
                for e in chain.from_iterable(groups)
                if isinstance(e.event, MessageEvent)
            }
            recalls = RecallPolicy(history, key, cursor)
            await recalls.check({k.message_id for k in keys.values() if k.message_id})
            groups = [[recalls.project(e) for e in group] for group in groups]
            retained = {
                eid for eid, k in keys.items() if k.message_id in recalls.retained
            }
            resources = [
                segment.resource_id
                for envelope in chain.from_iterable(groups)
                if isinstance(envelope.event, MessageEvent)
                for segment in envelope.event.payload.segments
                if isinstance(
                    segment, (ImageSegment, RecordSegment, VideoSegment, ForwardSegment)
                )
                and segment.resource_id
            ]
            reader = QuoteReader(
                history,
                key,
                cursor,
                chain.from_iterable(groups),
                self.config,
                recalls,
                self.policy,
            )
            replies = await reader.expand(self.replies, (e for _, e in rows))
            identities = list(keys.values())
            for quote in walk_quotes(replies):
                if quote.key:
                    identities.append(quote.key)
                resources.extend(
                    seg.resource_id for seg in quote.media() if seg.resource_id
                )
            stable_resources = set(resources)
            added = stable_resources.difference(self.resources.stable)
            descriptions = self._descriptions.copy()
            if added:
                descriptions.update(
                    await history.latest_observations(key, added, through=cursor)
                )
            indices = self.resources.sync(resources)
            numbers = self.messages.sync(identities)
            messages = {eid: numbers[k] for eid, k in keys.items()}
            for _, envelope in rows:
                if isinstance(envelope.event, ObservationEvent):
                    payload = envelope.event.payload
                    descriptions[payload.resource_id] = payload.description
            self._descriptions = {
                rid: text
                for rid, text in descriptions.items()
                if rid in stable_resources
            }
            # 同一资源只挂载一次，优先选择这次观察的来源或最新出现的位置。
            notes = self._project_notes(groups, rows)
            changed_ids = {
                eid
                for eid in self._notes.keys() | notes.keys()
                if self._notes.get(eid) != notes.get(eid)
            }
            changed_ids.update(
                eid
                for eid in replies.keys() | self.replies.keys()
                if replies.get(eid) != self.replies.get(eid)
            )
            if self.recalls:
                old = self.recalls
                changed_ids.update(
                    eid
                    for eid, k in keys.items()
                    if (k.message_id in recalls.hidden) != (k.message_id in old.hidden)
                    or (k.message_id in recalls.retained)
                    != (k.message_id in old.retained)
                )
            # 首次恢复仅展示触发消息，后续只展示新增或投影发生变化的消息块。
            visible = (
                {trigger}
                if self._cursor is None
                else changed_ids | {e.event_id for _, e in rows}
            )
            entries = self.entries[start:]
            for i, group in enumerate(groups):
                if (
                    i < len(entries)
                    and not (start and i == 0)
                    and not any(e.event_id in changed_ids for e in group)
                ):
                    continue
                previous = entries[i - 1].events[-1] if i else None
                rendered = {
                    e.event_id: {
                        j: format_quote(q, numbers, indices)
                        for j, q in replies[e.event_id].items()
                    }
                    for e in group
                    if e.event_id in replies
                }
                entry = _format(
                    group,
                    previous,
                    indices,
                    messages,
                    notes,
                    rendered,
                    retained,
                    self.settings,
                )
                self.updates.extend(
                    block.message_body
                    for block in entry.blocks
                    if block.message_body and not visible.isdisjoint(block.event_ids)
                )
                if i < len(entries):
                    entries[i] = entry
                else:
                    entries.append(entry)
            self.recalls = recalls
            self.replies = replies
            self._notes = notes
            self.entries = entries
            self._cursor = cursor
        return [entry.message for entry in self.entries]

    def _project_notes(
        self, groups: list[list[EventEnvelope]], rows: list[tuple[int, EventEnvelope]]
    ) -> dict[str, dict[int, str]]:
        if not self._descriptions:
            return {}
        positions: dict[tuple[str, str], int] = {}
        latest: dict[str, str] = {}
        targets: dict[str, str] = {}
        for envelope in chain.from_iterable(groups):
            if not isinstance(envelope.event, MessageEvent):
                continue
            for i, segment in enumerate(envelope.event.payload.segments):
                if (
                    isinstance(segment, ImageSegment)
                    and (rid := segment.resource_id)
                    and rid in self._descriptions
                ):
                    positions[rid, envelope.event_id] = i
                    latest[rid] = envelope.event_id
                    if i in self._notes.get(envelope.event_id, {}):
                        targets[rid] = envelope.event_id
        for _, envelope in rows:
            if isinstance(envelope.event, ObservationEvent):
                payload = envelope.event.payload
                if (payload.resource_id, payload.source_event_id) in positions:
                    targets[payload.resource_id] = payload.source_event_id
                else:
                    targets.pop(payload.resource_id, None)
            elif isinstance(envelope.event, MessageEvent):
                for segment in envelope.event.payload.segments:
                    if (
                        isinstance(segment, ImageSegment)
                        and (rid := segment.resource_id)
                        and (rid, envelope.event_id) in positions
                    ):
                        targets[rid] = envelope.event_id
        notes: dict[str, dict[int, str]] = {}
        # 旧挂载点被撤回或裁剪后，和冷恢复一样使用最新可见位置。
        for rid, eid in (latest | targets).items():
            notes.setdefault(eid, {})[positions[rid, eid]] = self._descriptions[rid]
        return notes
