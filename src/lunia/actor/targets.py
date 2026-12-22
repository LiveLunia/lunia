"""单次模型请求可见的身份。只从结构化事件取值。"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from lunia import xmlite
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import RecallAccepted, RecallMessage
from lunia.core.actions.router import ActionRouter
from lunia.core.actions.segments import OutboundSegment, SendAt, SendReply
from lunia.core.events.models import (
    LuniaEvent,
    MessageEvent,
    PokeEvent,
    RecallEvent,
    TextSegment,
)
from lunia.core.history.store import HistoryStore
from lunia.core.identity import ConversationKey, MessageKey
from lunia.formatters.segments import format_display_name
from lunia.logging import request_scope, trace


def display_users(event: LuniaEvent) -> Iterator[tuple[str, str]]:
    users = [(event.actor_id, event.actor_name, event.actor_alias)]
    if isinstance(event, PokeEvent):
        poke = event.payload
        users.append((poke.target_id, poke.target_name, poke.target_alias))
    elif isinstance(event, RecallEvent):
        recall = event.payload
        users.append((recall.sender_id, recall.sender_name, recall.sender_alias))
    for uid, nickname, alias in users:
        if uid and uid != event.account_id:
            yield uid, format_display_name(uid, nickname, alias)


@dataclass(frozen=True, slots=True)
class RequestTargets:
    key: ConversationKey
    messages: Mapping[int, MessageKey]
    names: Mapping[str, str | None]

    @classmethod
    def capture(
        cls,
        key: ConversationKey,
        messages: Mapping[int, MessageKey],
        events: Iterable[LuniaEvent],
    ) -> RequestTargets:
        names: dict[str, str | None] = {}
        if key.conversation_type in ("group", "private"):
            for event in events:
                if (
                    event.platform,
                    event.account_id,
                    event.conversation_type,
                    event.conversation_id,
                ) != (
                    key.platform,
                    key.account_id,
                    key.conversation_type,
                    key.conversation_id,
                ):
                    continue
                for uid, name in display_users(event):
                    if names.setdefault(name, uid) != uid:
                        names[name] = None
        return cls(key, messages, MappingProxyType(names))

    def user(self, name: str) -> str | None:
        if name.strip().isdecimal() or name.strip().lower() in {
            "all",
            "全体成员",
            "@全体成员",
        }:
            return None
        uid = self.names.get(name)
        if self.key.conversation_type == "private" and uid != self.key.conversation_id:
            return None
        return uid

    async def message(
        self, index: int, history: HistoryStore, *, own: bool = False
    ) -> MessageKey | None:
        target = self.messages.get(index)
        if (
            target
            and target.conversation == self.key
            and target.message_id
            and target.event_id is None
        ):
            record = await history.lookup_message(self.key, target.message_id)
            if (
                record.status == "found"
                and record.envelope
                and isinstance(record.envelope.event, MessageEvent)
                and MessageKey.of(record.envelope) == target
                and (not own or record.envelope.is_lunia_message)
            ):
                trace("  target=m%d message_id=%s", index, target.message_id)
                return target
        trace("  status=rejected reason=unavailable_message index=m%d", index)
        return None

    async def recall(
        self, index: int, history: HistoryStore, actions: ActionRouter
    ) -> None:
        trace("  index: m%d", index)
        if not self.key.adapter_id or self.key.conversation_type not in (
            "group",
            "private",
        ):
            trace("  status=rejected reason=unsupported")
            return
        target = await self.message(index, history, own=True)
        if target is None:
            return
        trace("  permission=allowed check=actor")
        try:
            result = await actions.execute(RecallMessage(self.key.adapter_id, target))
        except ActionRejectedError:
            trace("  status=rejected reason=recall_denied")
            return
        except TimeoutError, ConnectionError:
            trace("  status=unknown reason=transport")
            return
        if isinstance(result, RecallAccepted) and result.target == target:
            trace("  status=accepted awaiting=platform_notice")
        else:
            trace("  status=unconfirmed")

    async def segments(
        self, speech: xmlite.Speech, history: HistoryStore
    ) -> tuple[OutboundSegment, ...] | None:
        scope = request_scope.get()
        if (
            scope
            and scope.enabled
            and any(not isinstance(p, str) for p in speech.parts)
        ):
            trace("  segments: %s", scope.preview(repr(speech.parts)))
        segments: list[OutboundSegment] = []
        for part in speech.parts:
            match part:
                case str():
                    segments.append(TextSegment(part))
                case xmlite.At(name):
                    uid = self.user(name)
                    if self.key.conversation_type != "group" or not uid:
                        trace("  status=rejected reason=invalid_at")
                        return None
                    trace("  at user_id=%s", uid)
                    segments.append(SendAt(uid))
                case xmlite.Reply(index):
                    target = await self.message(index, history)
                    if not target:
                        return None
                    segments.append(SendReply(target))
        return tuple(segments)
