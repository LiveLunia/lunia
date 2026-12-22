import asyncio
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Literal

from lunia.actor.policy import DEFAULT_POLICY, ActorPolicy
from lunia.core.events.models import (
    AtSegment,
    EventEnvelope,
    FaceSegment,
    ForwardSegment,
    ImageSegment,
    MessageEvent,
    MessageSegment,
    ObservationEvent,
    RecallEvent,
    RecordSegment,
    ReplySegment,
    TextSegment,
    UnknownSegment,
    VideoSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore, MessageLookup
from lunia.core.identity import MessageKey
from lunia.core.providers import AdapterProviders
from lunia.formatters.actor import format_quote
from lunia.logging import get_logger
from lunia.resolvers.username import UserNameResolver
from lunia.resources.store import ResourceStore

from .media import register_media
from .recalls import RecallPolicy
from .references import ShortIndex

logger = get_logger(__name__)
MAX_READ_CHARS = 4096
MAX_SEGMENTS = 256


@dataclass(frozen=True, slots=True)
class QuoteConfig:
    max_depth: int = 3
    max_chars_per_level: int = 200
    max_total_chars: int = 600
    max_dereferences: int = 3


DEFAULT_QUOTES = QuoteConfig()


@dataclass(slots=True)
class Quote:
    key: MessageKey | None
    anchor: str
    status: Literal["available", "recalled", "unavailable", "cycle"] = "available"
    event: MessageEvent | None = None
    segments: list[MessageSegment] = field(default_factory=list)
    notes: dict[int, str] = field(default_factory=dict)
    replies: dict[int, Quote] = field(default_factory=dict)
    truncated: bool = False
    retained: bool = False
    lunia_sent: bool = False

    def walk(self) -> Iterator[Quote]:
        yield self
        for child in self.replies.values():
            yield from child.walk()

    def media(
        self,
    ) -> Iterator[ImageSegment | RecordSegment | VideoSegment | ForwardSegment]:
        for segment in self.segments:
            if isinstance(
                segment, ImageSegment | RecordSegment | VideoSegment | ForwardSegment
            ):
                yield segment


type Replies = dict[str, dict[int, Quote]]


def walk_quotes(replies: Replies) -> Iterator[Quote]:
    for group in replies.values():
        for quote in group.values():
            yield from quote.walk()


@dataclass(slots=True)
class _Budget:
    remaining: int


class QuoteReader:
    """在固定的 History 游标内解析结构化引用，同一快照共享查询结果。"""

    def __init__(
        self,
        history: HistoryStore,
        key: ConversationKey,
        through: int,
        visible: Iterable[EventEnvelope],
        config: QuoteConfig,
        recalls: RecallPolicy,
        policy: ActorPolicy = DEFAULT_POLICY,
    ) -> None:
        self.history = history
        self.policy = policy
        self.key = key
        self.through = through
        self.config = config
        self.recalls = recalls
        self.events = [e for e in visible if isinstance(e.event, MessageEvent)]
        self.visible = {MessageKey.of(e): e for e in self.events}
        self._cache: dict[tuple[str, bool], MessageLookup] = {}
        self._notes: dict[str, str | None] = {}

    async def lookup(self, key: MessageKey, *, body: bool) -> MessageLookup:
        if key.conversation != self.key:
            raise ValueError("跨会话消息引用")
        visible = self.visible.get(key)
        if key.message_id is None:
            if visible is None and key.event_id:
                record = await self.history.get(key.event_id, through=self.through)
                if (
                    record
                    and isinstance(record.event, MessageEvent)
                    and MessageKey.of(record) == key
                ):
                    visible = record
            return (
                MessageLookup("found", visible) if visible else MessageLookup("missing")
            )
        # 可见消息也须核对撤回状态，但无需重复读取正文。
        fetch = body and visible is None
        slot = (key.message_id, fetch)
        if slot not in self._cache:
            self._cache[slot] = await self.history.lookup_message(
                self.key, key.message_id, through=self.through, body=fetch
            )
        result = self._cache[slot]
        if result.status == "recalled":
            await self.recalls.check({key.message_id})
            cutoff = self.recalls.retained.get(key.message_id)
            if cutoff is not None:
                result = await self.history.lookup_message(
                    self.key, key.message_id, through=cutoff - 1, body=fetch
                )
                self._cache[slot] = result
        if result.envelope and not self.policy.accepts(result.envelope):
            return MessageLookup("missing")
        if visible and result.status == "found" and body:
            return MessageLookup("found", visible)
        return result

    async def expand(
        self, previous: Replies, changes: Iterable[EventEnvelope]
    ) -> Replies:
        roots: Replies = {}
        changed_messages: set[str] = set()
        changed_resources: set[str] = set()
        for item in changes:
            event = item.event
            if isinstance(event, MessageEvent | RecallEvent):
                changed_messages.add(event.payload.message_id)
            elif isinstance(event, ObservationEvent):
                changed_resources.add(event.payload.resource_id)
        for envelope in self.events:
            key = MessageKey.of(envelope)
            event = envelope.event
            assert isinstance(event, MessageEvent)
            if key.message_id in self.recalls.hidden:
                continue
            cached = previous.get(envelope.event_id)
            if cached and not any(
                (node.key and node.key.message_id in changed_messages)
                or any(seg.resource_id in changed_resources for seg in node.media())
                for root in cached.values()
                for node in root.walk()
            ):
                roots[envelope.event_id] = cached
                continue
            budget = _Budget(self.config.max_total_chars)
            for i, segment in enumerate(event.payload.segments):
                if isinstance(segment, ReplySegment):
                    roots.setdefault(envelope.event_id, {})[i] = await self._reply(
                        segment, envelope.event_id, {key}, budget, 1
                    )
        return roots

    async def _reply(
        self,
        reply: ReplySegment,
        anchor: str,
        path: set[MessageKey],
        budget: _Budget,
        depth: int,
    ) -> Quote:
        if not reply.message_id.strip():
            return Quote(None, anchor, "unavailable")
        key = MessageKey(self.key, reply.message_id)
        if key in path:
            return Quote(None, anchor, "cycle")
        expand = depth <= self.config.max_depth and budget.remaining > 0
        result = await self.lookup(key, body=expand)
        if result.status == "recalled":
            return Quote(None, anchor, "recalled")
        if result.status == "ambiguous":
            return Quote(None, anchor, "unavailable")
        if result.envelope is None:
            return Quote(key, anchor)
        envelope = result.envelope
        assert isinstance(envelope.event, MessageEvent)
        quote = Quote(
            key,
            envelope.event_id,
            event=envelope.event,
            lunia_sent=envelope.is_lunia_message,
            retained=key.message_id in self.recalls.retained,
        )
        await self._body(quote, budget, self.config.max_chars_per_level)
        for i, segment in enumerate(quote.segments):
            if isinstance(segment, ReplySegment):
                quote.replies[i] = await self._reply(
                    segment, envelope.event_id, path | {key}, budget, depth + 1
                )
        return quote

    async def read_message(
        self,
        key: MessageKey,
        event: MessageEvent,
        anchor: str,
        *,
        lunia_sent: bool = False,
    ) -> Quote:
        quote = Quote(
            key,
            anchor,
            event=event,
            lunia_sent=lunia_sent,
            retained=key.message_id in self.recalls.retained,
        )
        await self._body(quote, _Budget(MAX_READ_CHARS), MAX_READ_CHARS)
        for i, segment in enumerate(quote.segments):
            if isinstance(segment, ReplySegment):
                quote.replies[i] = await self._reply(
                    segment, anchor, {key}, _Budget(0), 1
                )
        return quote

    async def _body(self, quote: Quote, budget: _Budget, limit: int) -> None:
        assert quote.event is not None
        remaining = min(budget.remaining, limit)
        start = remaining
        for i, segment in enumerate(quote.event.payload.segments):
            if i >= MAX_SEGMENTS:
                quote.truncated = True
                break
            if isinstance(segment, TextSegment):
                quote.segments.append(TextSegment(segment.text[:remaining]))
                if len(segment.text) > remaining:
                    quote.truncated = True
                    remaining = 0
                    break
                remaining -= len(segment.text)
                continue
            # 结构段整体保留或省略，避免切断媒体、提及及引用标记。
            cost = 1
            if isinstance(segment, AtSegment):
                cost += len(segment.display_name or segment.target_id)
            elif isinstance(segment, FaceSegment):
                cost += len(segment.face_id)
            elif isinstance(segment, UnknownSegment):
                cost += len(segment.original_type)
            if cost > remaining:
                quote.truncated = True
                break
            remaining -= cost
            quote.segments.append(segment)
            if isinstance(segment, ImageSegment) and (rid := segment.resource_id):
                if rid not in self._notes:
                    notes = await self.history.latest_observations(
                        self.key, {rid}, through=self.through
                    )
                    self._notes[rid] = notes.get(rid)
                if note := self._notes[rid]:
                    if remaining:
                        quote.notes[i] = note[:remaining]
                    if len(note) > remaining:
                        quote.truncated = True
                        remaining = 0
                        break
                    remaining -= len(note)
        budget.remaining -= start - remaining


@dataclass(frozen=True, slots=True)
class RemoteQuotes:
    providers: Mapping[str, AdapterProviders]
    resources: ResourceStore | None
    names: UserNameResolver | None = None
    policy: ActorPolicy = ActorPolicy()

    async def fetch(
        self, key: MessageKey, anchor: str, history: HistoryStore
    ) -> MessageEvent | None:
        scope = key.conversation
        if not scope.adapter_id or not key.message_id:
            return None
        providers = self.providers.get(scope.adapter_id)
        if not providers or not providers.message:
            return None
        source = await history.get(anchor)
        if (
            not source
            or not isinstance(source.event, MessageEvent)
            or ConversationKey.of(source) != scope
        ):
            return None
        # 平台请求在快照锁外，查询前后均核对最新撤回状态。
        if (
            await history.lookup_message(scope, key.message_id, body=False)
        ).status != "missing":
            return None
        try:
            async with asyncio.timeout(3):
                event = await providers.message.read_message(scope, key.message_id)
        except Exception as exc:
            logger.warning("引用消息补取失败 error_type=%s", type(exc).__name__)
            return None
        if (
            not isinstance(event, MessageEvent)
            or self.policy.ignores(event.payload.segments)
            or self.policy.mode(scope.conversation_type, scope.conversation_id)
            == "blocked"
            or event.platform != source.event.platform
            or event.account_id != scope.account_id
            or event.conversation_type != scope.conversation_type
            or event.conversation_id != scope.conversation_id
            or event.payload.message_id != key.message_id
        ):
            return None
        if (
            await history.lookup_message(scope, key.message_id, body=False)
        ).status != "missing":
            return None
        if self.names:
            resolved = self.names.resolve(event)
            if isinstance(resolved, MessageEvent):
                event = resolved
        if self.resources:
            event = await register_media(event, self.resources, scope.adapter_id)
        return event


class TurnQuotes:
    """仅在本轮续接中保留原消息。每次投影重新核对撤回和图片感知。"""

    def __init__(
        self,
        messages: ShortIndex[MessageKey],
        resources: ShortIndex[str],
        limit: int,
        remote: RemoteQuotes,
    ) -> None:
        self.remote = remote
        self._anchors: dict[MessageKey, str] = {}
        self.messages = messages
        self.resources = resources
        self.remaining = limit
        self._snapshot = messages.snapshot()
        self._attempted: set[MessageKey] = set()
        self._loaded: dict[MessageKey, Quote] = {}
        self._target: MessageKey | None = None
        self._failure = ""
        self.images: dict[str, str] = {}
        self.forwards: dict[str, str] = {}

    @property
    def active(self) -> bool:
        return bool(self._loaded or self._target or self._failure)

    def snapshot(self, replies: Replies) -> None:
        self._snapshot = self.messages.snapshot()
        self._anchors = {
            q.key: q.anchor for q in walk_quotes(replies) if q.key and q.event is None
        }
        for quote in self._loaded.values():
            for child in quote.replies.values():
                if child.key:
                    self._anchors.setdefault(child.key, child.anchor)

    def visible_senders(self) -> Iterator[MessageEvent]:
        for quote in self._loaded.values():
            if quote.event:
                yield quote.event

    def select(self, index: int) -> bool:
        if not self.remaining:
            return False
        self.remaining -= 1
        key = self._snapshot.get(index)
        if key is None:
            self._failure = "编号无效"
        elif key in self._attempted:
            self._failure = "本轮已尝试读取该消息"
        else:
            self._attempted.add(key)
            self._target = key
            # 续接同步可能裁掉原消息，先保留本次请求选中的编号。
            self.messages.temporary([*self._identities(), key])
        return True

    def _identities(self) -> Iterator[MessageKey]:
        for root in self._loaded.values():
            for node in root.walk():
                if node.key is not None:
                    yield node.key

    async def project(self, reader: QuoteReader) -> str:
        target, self._target = self._target, None
        failure, self._failure = self._failure, ""
        keys = list(self._loaded)
        if target is not None:
            keys.append(target)
        for key in keys:
            cached = self._loaded.get(key)
            result = await reader.lookup(key, body=cached is None)
            anchor = self._anchors.get(key)
            if result.status in ("found", "missing") and cached and cached.event:
                anchor = cached.anchor
                event = (
                    cached.event if await reader.recalls.allows_anchor(anchor) else None
                )
            elif result.envelope and isinstance(result.envelope.event, MessageEvent):
                event, anchor = result.envelope.event, result.envelope.event_id
            elif (
                result.status == "missing"
                and anchor
                and key == target
                and await reader.recalls.allows_anchor(anchor)
            ):
                event = await self.remote.fetch(key, anchor, reader.history)
            else:
                event = None
            if event is None or anchor is None:
                self._loaded.pop(key, None)
                reason = "消息已撤回" if result.status == "recalled" else "消息不可用"
                index = next(i for i, k in self._snapshot.items() if k == key)
                failure = f"上一请求中的 m{index} {reason}"
                continue
            self._loaded[key] = await reader.read_message(
                key,
                event,
                anchor,
                lunia_sent=cached.lunia_sent
                if cached
                else bool(result.envelope and result.envelope.is_lunia_message),
            )
        media = [
            (seg, q.anchor)
            for q in self._loaded.values()
            for seg in q.media()
            if seg.resource_id
        ]
        self.forwards = {
            seg.resource_id: anchor
            for seg, anchor in media
            if isinstance(seg, ForwardSegment) and seg.resource_id
        }
        self.images = {
            seg.resource_id: anchor
            for seg, anchor in media
            if isinstance(seg, ImageSegment) and seg.resource_id
        }
        numbers = self.messages.temporary(self._identities())
        indices = self.resources.temporary(
            seg.resource_id for seg, _ in media if seg.resource_id
        )
        parts = [
            "[消息读取]\n" + format_quote(q, numbers, indices, direct=True)
            for q in self._loaded.values()
        ]
        if failure:
            parts.append(f"[消息读取失败：{failure}]")
        return "\n\n".join(parts)

    def close(self) -> None:
        if self._attempted:
            self.messages.temporary(())
            self.resources.temporary(())
        self._loaded.clear()
        self._anchors.clear()
        self.images.clear()
        self.forwards.clear()
        self._snapshot = {}
