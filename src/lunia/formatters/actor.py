from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, tzinfo
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lunia.actor.quotes import Quote
    from lunia.core.identity import MessageKey

from lunia.core.events.models import (
    ChatEvent,
    EventEnvelope,
    ImageSegment,
    LuniaEvent,
    MessageEvent,
    MessageSegment,
    ObservationEvent,
    PokeEvent,
    RecallEvent,
)
from lunia.core.providers.message import ForwardNode

from .models import PerceptionBlock
from .segments import format_display_name, format_segments
from .ui import format_location

_WEEKDAYS = "一二三四五六日"


def _format_actor_name(event: LuniaEvent) -> str:
    if event.actor_id == event.account_id:
        return "你"

    return format_display_name(
        event.actor_id,
        event.actor_name,
        event.actor_alias,
    )


def _format_behavior(event: ChatEvent) -> str:
    actor = _format_actor_name(event)

    if isinstance(event, PokeEvent):
        payload = event.payload
        target_id = payload.target_id

        target = (
            "自己"
            if target_id == event.actor_id
            else "你"
            if target_id == event.account_id
            else format_display_name(
                target_id,
                payload.target_name,
                payload.target_alias,
            )
        )

        return f"{actor}{payload.action_text}{target}{payload.suffix_text}"

    elif isinstance(event, RecallEvent):
        payload = event.payload

        if event.actor_id == payload.sender_id:
            return f"{actor}撤回了一条消息"

        sender = format_display_name(
            payload.sender_id,
            payload.sender_name,
            payload.sender_alias,
        )

        return f"{actor}撤回了{sender}的消息"

    raise TypeError(f"Unsupported behavior event: {type(event).__name__}")


def format_actor_event(event: ChatEvent) -> str:
    """将已补全的聊天事件格式化为角色视角的纯字符串。

    自身账号呈现为「你」或「自己」；纯字符串转换，不执行 I/O 或引用展开。
    """
    location = format_location(event)

    if isinstance(event, MessageEvent):
        actor = _format_actor_name(event)
        content = format_segments(event.payload.segments)

        return f"{location} {actor}: {content}"

    return f"{location} {_format_behavior(event)}"


def _can_merge(
    previous: EventEnvelope,
    current: EventEnvelope,
    timezone: tzinfo,
    gap_ms: int,
) -> bool:
    prev = previous.event
    curr = current.event

    if not isinstance(prev, MessageEvent):
        return False

    if not isinstance(curr, MessageEvent):
        return False

    return (
        _location_key(previous) == _location_key(current)
        and prev.actor_id is not None
        and bool(prev.actor_id.strip())
        and prev.actor_id == curr.actor_id
        and previous.is_lunia_message == current.is_lunia_message
        and 0 <= current.created_at - previous.created_at <= gap_ms
        and (
            _event_time(previous, timezone).date()
            == _event_time(current, timezone).date()
        )
    )


def _group_events(
    envelopes: Sequence[EventEnvelope],
    timezone: tzinfo,
    gap_ms: int,
) -> list[list[EventEnvelope]]:
    groups: list[list[EventEnvelope]] = []

    for envelope in envelopes:
        if groups and _can_merge(groups[-1][-1], envelope, timezone, gap_ms):
            groups[-1].append(envelope)
        else:
            groups.append([envelope])

    return groups


def _event_time(
    envelope: EventEnvelope,
    timezone: tzinfo,
) -> datetime:
    return datetime.fromtimestamp(
        envelope.created_at / 1000,
        tz=timezone,
    )


def _format_time_marker(
    current: EventEnvelope,
    previous: EventEnvelope | None,
    timezone: tzinfo,
    gap_ms: int,
) -> str | None:
    now = _event_time(current, timezone)

    if previous is None:
        return f"—— {now:%Y-%m-%d} 周{_WEEKDAYS[now.weekday()]} {now:%H:%M} ——"

    last = _event_time(previous, timezone)

    if now.date() != last.date():
        return f"—— {now:%Y-%m-%d} 周{_WEEKDAYS[now.weekday()]} {now:%H:%M} ——"

    if current.created_at - previous.created_at > gap_ms:
        return now.strftime("—— %H:%M ——")

    return None


def _location_key(envelope: EventEnvelope) -> tuple:
    event = envelope.event

    return (
        envelope.adapter_id,
        event.platform,
        event.account_id,
        event.conversation_type,
        event.conversation_id,
    )


def _body_lines(
    segments: Sequence[MessageSegment],
    indices: Mapping[str, int] | None,
    notes: Mapping[int, str],
    replies: Mapping[int, str],
) -> list[str]:
    lines: list[str] = []
    start = 0
    for i in sorted(notes.keys() | replies.keys()):
        if i in notes and any(isinstance(s, ImageSegment) for s in segments[start:i]):
            lines.extend(
                format_segments(
                    tuple(segments[start:i]), resource_indices=indices
                ).split("\n")
            )
            start = i
        end = i if i in replies else i + 1
        if start < end:
            lines.extend(
                format_segments(
                    tuple(segments[start:end]), resource_indices=indices
                ).split("\n")
            )
        if i in replies:
            lines.extend(replies[i].split("\n"))
        else:
            lines.extend(f"[我的感知] {notes[i]}".split("\n"))
        start = i + 1
    if start < len(segments):
        lines.extend(
            format_segments(tuple(segments[start:]), resource_indices=indices).split(
                "\n"
            )
        )
    return lines


def format_quote(
    quote: Quote,
    numbers: Mapping[MessageKey, int],
    resources: Mapping[str, int],
    *,
    direct: bool = False,
) -> str:
    if quote.key is None:
        return {
            "recalled": "[引用消息已撤回]",
            "cycle": "[循环引用]",
            "unavailable": "[引用消息不可用]",
        }[quote.status]
    index = numbers[quote.key]
    if quote.event is None:
        return f"[引用消息 m{index}]"
    replies = {
        i: format_quote(child, numbers, resources) for i, child in quote.replies.items()
    }
    lines = _body_lines(quote.segments, resources, quote.notes, replies)
    if quote.retained:
        lines.append("[该消息已撤回]")
    if quote.truncated:
        lines.append("[已截断]")
    author = (
        "本账号"
        if quote.event.actor_id == quote.event.account_id and not quote.lunia_sent
        else _format_actor_name(quote.event)
    )
    header = f"[m{index}] {author}:"
    if lines and 0 not in replies:
        header += " " + lines.pop(0)
    if direct:
        return "\n".join([header, *("    " + line for line in lines)])
    return "\n".join("│ " + line for line in [header, *lines])


def _format_message_group(
    group: list[EventEnvelope],
    message_indices: Mapping[str, int],
    resource_indices: Mapping[str, int] | None,
    notes: Mapping[str, Mapping[int, str]] | None,
    quotes: Mapping[str, Mapping[int, str]] | None,
    retained: set[str] | None,
) -> str:
    first = group[0]
    actor = (
        "本账号"
        if first.event.actor_id == first.event.account_id and not first.is_lunia_message
        else _format_actor_name(first.event)
    )
    lines = [f"{actor}:"]

    for envelope in group:
        event = envelope.event

        if not isinstance(event, MessageEvent):
            raise TypeError("Expected a message event")

        replies = quotes.get(envelope.event_id, {}) if quotes else {}
        parts = _body_lines(
            event.payload.segments,
            resource_indices,
            notes.get(envelope.event_id, {}) if notes else {},
            replies,
        )
        header = f"  [m{message_indices[envelope.event_id]}]"
        if parts and 0 not in replies:
            header += " " + parts.pop(0)
        lines.append(header)
        lines.extend(f"    {part}" for part in parts)
        if retained and envelope.event_id in retained:
            lines.append("    [该消息已撤回]")

    return "\n".join(lines)


def format_actor_events(
    envelopes: Sequence[EventEnvelope],
    *,
    message_indices: Mapping[str, int],
    timezone: tzinfo = UTC,
    time_gap_minutes: int = 30,
    previous: EventEnvelope | None = None,
    resource_indices: Mapping[str, int] | None = None,
    notes: Mapping[str, Mapping[int, str]] | None = None,
    quotes: Mapping[str, Mapping[int, str]] | None = None,
    retained: set[str] | None = None,
) -> list[PerceptionBlock]:
    blocks: list[PerceptionBlock] = []

    for group in _group_events(envelopes, timezone, time_gap_minutes * 60_000):
        first = group[0]
        event = first.event
        if isinstance(event, ObservationEvent):
            continue
        parts: list[str] = []

        # 时间标记
        marker = _format_time_marker(
            first,
            previous,
            timezone,
            time_gap_minutes * 60_000,
        )

        if marker is not None:
            parts.append(marker)

        # 环境标记
        if previous is None or _location_key(first) != _location_key(previous):
            parts.append(format_location(event))

        # 感知正文
        message_body = None
        if isinstance(event, MessageEvent):
            message_body = _format_message_group(
                group, message_indices, resource_indices, notes, quotes, retained
            )
            parts.append(message_body)
        else:
            parts.append(_format_behavior(event))

        blocks.append(
            PerceptionBlock(
                content="\n\n".join(parts),
                event_ids=tuple(envelope.event_id for envelope in group),
                is_self=first.is_lunia_message,
                message_body=message_body,
            )
        )

        previous = group[-1]

    return blocks


def format_forward(
    index: int,
    nodes: tuple[ForwardNode, ...],
    indices: Mapping[str, int],
    notes: Mapping[str, str],
    note_budget: int,
) -> str:
    lines = [f"[合并转发 #{index}]"]
    for i, node in enumerate(nodes):
        if i:
            lines.append("  │")
        lines.append(f"  │ {node.sender}:")
        for segment in node.segments:
            body = format_segments((segment,), resource_indices=indices)
            lines.extend("  │   " + line for line in body.splitlines())
            if (
                isinstance(segment, ImageSegment)
                and segment.resource_id
                and (note := notes.get(segment.resource_id))
            ):
                if len(note) > note_budget:
                    note = note[:note_budget] + "…"
                note_budget = max(0, note_budget - len(note))
                lines.extend(
                    "  │     " + line for line in f"[我的感知] {note}".splitlines()
                )
    lines.append("[合并转发结束]")
    return "\n".join(lines)
