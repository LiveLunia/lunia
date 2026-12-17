from collections.abc import Sequence
from datetime import UTC, datetime, tzinfo

from lunia.core.events.models import (
    ChatEvent,
    EventEnvelope,
    MessageEvent,
    PokeEvent,
    RecallEvent,
)

from .models import PerceptionBlock
from .ui import (
    format_display_name,
    format_location,
    format_segments,
)

_TIME_GAP_MS = 30 * 60 * 1000


def _format_actor_name(event: ChatEvent) -> str:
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
        and 0 <= current.created_at - previous.created_at < _TIME_GAP_MS
        and (
            _event_time(previous, timezone).date()
            == _event_time(current, timezone).date()
        )
    )


def _group_events(
    envelopes: Sequence[EventEnvelope],
    timezone: tzinfo,
) -> list[list[EventEnvelope]]:
    groups: list[list[EventEnvelope]] = []

    for envelope in envelopes:
        if groups and _can_merge(groups[-1][-1], envelope, timezone):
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
) -> str | None:
    now = _event_time(current, timezone)

    if previous is None:
        return now.strftime("—— %Y-%m-%d %H:%M ——")

    last = _event_time(previous, timezone)

    if now.date() != last.date():
        return now.strftime("—— %Y-%m-%d %H:%M ——")

    if current.created_at - previous.created_at >= _TIME_GAP_MS:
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


def _format_message_group(
    group: list[EventEnvelope],
) -> str:
    actor = _format_actor_name(group[0].event)
    lines = [f"{actor}:"]

    for envelope in group:
        event = envelope.event

        if not isinstance(event, MessageEvent):
            raise TypeError("Expected a message event")

        content = format_segments(event.payload.segments)
        parts = content.split("\n")

        lines.append(f"  · {parts[0]}")

        for part in parts[1:]:
            lines.append(f"    {part}")

    return "\n".join(lines)


def format_actor_events(
    envelopes: Sequence[EventEnvelope],
    *,
    timezone: tzinfo = UTC,
    previous: EventEnvelope | None = None,
) -> list[PerceptionBlock]:
    blocks: list[PerceptionBlock] = []

    for group in _group_events(envelopes, timezone):
        first = group[0]
        event = first.event
        parts: list[str] = []

        # 时间标记
        marker = _format_time_marker(
            first,
            previous,
            timezone,
        )

        if marker is not None:
            parts.append(marker)

        # 环境标记
        if previous is None or _location_key(first) != _location_key(previous):
            parts.append(format_location(event))

        # 感知正文
        if isinstance(event, MessageEvent):
            parts.append(_format_message_group(group))
        else:
            parts.append(_format_behavior(event))

        blocks.append(
            PerceptionBlock(
                content="\n\n".join(parts),
                event_ids=tuple(envelope.event_id for envelope in group),
                is_self=(event.actor_id == event.account_id),
            )
        )

        previous = group[-1]

    return blocks
