from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from lunia.core.events.models import (
    ChatEvent,
    ConversationType,
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    MessagePayload,
    Platform,
    PokeEvent,
    PokePayload,
    RecallEvent,
    RecallPayload,
    ReplySegment,
    TextSegment,
)
from lunia.formatters.actor import format_actor_event, format_actor_events
from lunia.formatters.models import PerceptionBlock
from lunia.formatters.ui import format_chat_event

MESSAGE = MessageEvent(
    platform="qq",
    account_id="1",
    conversation_type="group",
    conversation_id="10",
    conversation_name="夜谈群",
    actor_id="2",
    actor_name="小明",
    actor_alias="群名片",
    timestamp=123,
    payload=MessagePayload(
        "42",
        (ReplySegment("41"), TextSegment("看这里"), ImageSegment("photo.jpg", None)),
    ),
)


def assert_format(event: ChatEvent, location: str, content: str) -> None:
    assert format_actor_event(event) == f"{location} {content}"
    assert format_chat_event(event) == f"{location} <- {content}"


@pytest.mark.parametrize(
    ("platform", "conversation_type", "conversation_name", "location"),
    [
        ("qq", "group", "夜谈群", "[QQ][群聊 | 夜谈群]"),
        ("wechat", "private", "私聊名称不展示", "[WeChat][私聊]"),
        ("telegram", "group", None, "[Telegram][群聊 | (10)未知会话]"),
        ("discord", "channel", "general", "[Discord][频道 | general]"),
        ("web", "channel", None, "[Web][频道 | (10)未知会话]"),
        ("cli", "private", None, "[CLI][私聊]"),
    ],
)
def test_message_formats_platform_location_and_placeholders(
    platform: Platform,
    conversation_type: ConversationType,
    conversation_name: str | None,
    location: str,
) -> None:
    event = replace(
        MESSAGE,
        platform=platform,
        conversation_type=conversation_type,
        conversation_name=conversation_name,
    )

    assert_format(event, location, "(小明)群名片: [引用消息] 看这里[图片]")


def test_message_shows_self_and_falls_back_to_unknown_user() -> None:
    payload = MessagePayload("43", (TextSegment("你好"),))
    own = replace(MESSAGE, actor_id="1", payload=payload)
    unknown = replace(MESSAGE, actor_name=None, actor_alias=None, payload=payload)

    assert_format(own, "[QQ][群聊 | 夜谈群]", "你: 你好")
    assert_format(unknown, "[QQ][群聊 | 夜谈群]", "(2)未知用户: 你好")


@pytest.mark.parametrize(
    ("actor_id", "target_id", "content"),
    [
        ("2", "1", "(小明)群名片戳了戳你一下"),
        ("1", "2", "你戳了戳(小明)群名片一下"),
        ("2", "2", "(小明)群名片戳了戳自己一下"),
        ("1", "1", "你戳了戳自己一下"),
    ],
)
def test_poke_formats_actor_and_target_perspectives(
    actor_id: str, target_id: str, content: str
) -> None:
    event = PokeEvent(
        "qq",
        "1",
        "group",
        "10",
        "夜谈群",
        actor_id,
        "小明",
        "群名片",
        123,
        PokePayload(target_id, "小明", "群名片", "戳了戳", "一下"),
    )

    assert_format(event, "[QQ][群聊 | 夜谈群]", content)

    assert_behavior_block(event, content)


@pytest.mark.parametrize(
    ("actor_id", "sender_id", "content"),
    [
        ("1", "1", "你撤回了一条消息"),
        ("2", "2", "(小明)群名片撤回了一条消息"),
        ("2", "3", "(小明)群名片撤回了(小华)华的消息"),
    ],
)
def test_recall_formats_the_operator_and_original_sender(
    actor_id: str, sender_id: str, content: str
) -> None:
    event = RecallEvent(
        "qq",
        "1",
        "group",
        "10",
        "夜谈群",
        actor_id,
        "小明",
        "群名片",
        123,
        RecallPayload("42", sender_id, "小华", "华"),
    )

    assert_format(event, "[QQ][群聊 | 夜谈群]", content)

    assert_behavior_block(event, content)


BASE_MS = int(datetime(2026, 1, 1, 15, 45, tzinfo=UTC).timestamp() * 1000)
LOCATION = "[QQ][群聊 | 夜谈群]"
HEADER = f"—— 2026-01-01 周四 15:45 ——\n\n{LOCATION}\n\n"
TEXT = replace(MESSAGE, payload=MessagePayload("42", (TextSegment("你好"),)))
BODY = "(小明)群名片:\n  [m1] 你好"


def envelope(event: ChatEvent, offset_ms: int = 0, sequence: int = 0) -> EventEnvelope:
    ms = BASE_MS + offset_ms
    return EventEnvelope(event, "main", f"evt_{ms:012x}70008000{sequence:012x}")


def render(events, *, first=1, **kwargs):
    numbers = {e.event_id: 1 for e in events}
    if events:
        numbers[events[0].event_id] = first
    return format_actor_events(events, message_indices=numbers, **kwargs)


def assert_behavior_block(event: PokeEvent | RecallEvent, content: str) -> None:
    message = replace(TEXT, actor_id=event.actor_id)
    before = envelope(message)
    behavior = envelope(event, 1)
    after = envelope(message, 2)
    first, middle, last = render([before, behavior, after])
    assert first.event_ids == (before.event_id,)
    assert middle == PerceptionBlock(content, (behavior.event_id,), False)
    assert last.event_ids == (after.event_id,)
    assert first.content == HEADER + last.content


def test_empty_and_single_event() -> None:
    assert render([]) == []
    item = envelope(TEXT)
    assert render((item,)) == [PerceptionBlock(HEADER + BODY, (item.event_id,), False)]


def test_multiline_messages_preserve_input_order_and_provenance() -> None:
    multiline = replace(
        TEXT, payload=MessagePayload("43", (TextSegment("第一行\n第二行\n\n末行"),))
    )
    own = replace(TEXT, actor_id="1")
    events = [
        envelope(multiline, sequence=2),
        envelope(TEXT, sequence=1),
        replace(envelope(own, 1), lunia_sent=True),
        replace(envelope(own, 2), lunia_sent=True),
        envelope(TEXT, 3),
    ]
    original = deepcopy(events)
    ids = [item.event_id for item in events]
    expected = [
        PerceptionBlock(
            HEADER
            + "(小明)群名片:\n  [m2333] 第一行\n    第二行\n    \n    末行\n  [m1] 你好",
            (ids[0], ids[1]),
            False,
        ),
        PerceptionBlock("你:\n  [m1] 你好\n  [m1] 你好", (ids[2], ids[3]), True),
        PerceptionBlock(BODY, (ids[4],), False),
    ]
    assert render(events, first=2333) == expected
    assert render(events, first=2333) == expected
    assert events == original


@pytest.mark.parametrize(
    ("first_id", "next_id"),
    [("2", "3"), (None, None), ("", ""), ("  ", "  "), ("2", None)],
)
def test_display_name_alone_never_merges_speakers(
    first_id: str | None, next_id: str | None
) -> None:
    first = envelope(replace(TEXT, actor_id=first_id))
    second = envelope(replace(TEXT, actor_id=next_id), 1)
    assert render([first, second]) == [
        PerceptionBlock(HEADER + BODY, (first.event_id,), False),
        PerceptionBlock(BODY, (second.event_id,), False),
    ]


@pytest.mark.parametrize(
    ("second", "location"),
    [
        (envelope(replace(TEXT, platform="web"), 1), "[Web][群聊 | 夜谈群]"),
        (replace(envelope(TEXT, 1), adapter_id="other"), LOCATION),
        (envelope(replace(TEXT, account_id="9"), 1), LOCATION),
        (envelope(replace(TEXT, conversation_id="11"), 1), LOCATION),
        (envelope(replace(TEXT, conversation_type="private"), 1), "[QQ][私聊]"),
    ],
)
def test_location_change_repeats_header_even_when_names_match(
    second: EventEnvelope, location: str
) -> None:
    first = envelope(TEXT)
    assert render([first, second]) == [
        PerceptionBlock(HEADER + BODY, (first.event_id,), False),
        PerceptionBlock(f"{location}\n\n{BODY}", (second.event_id,), False),
    ]


@pytest.mark.parametrize("gap_ms", [1_800_001, 1_800_100])
def test_gap_is_measured_from_last_event_in_previous_block(gap_ms: int) -> None:
    first = envelope(TEXT)
    second = envelope(TEXT, 1_799_999)
    third = envelope(TEXT, 1_800_000)
    fourth = envelope(TEXT, 1_800_000 + gap_ms)
    assert render([fourth], previous=third) == [
        PerceptionBlock("—— 16:45 ——\n\n" + BODY, (fourth.event_id,), False),
    ]
    assert render([first, second, third, fourth]) == [
        PerceptionBlock(
            HEADER + BODY + "\n  [m1] 你好\n  [m1] 你好",
            (first.event_id, second.event_id, third.event_id),
            False,
        ),
        PerceptionBlock("—— 16:45 ——\n\n" + BODY, (fourth.event_id,), False),
    ]


def test_midnight_uses_supplied_timezone_for_grouping_and_markers() -> None:
    first = envelope(TEXT)
    second = envelope(TEXT, 15 * 60_000)
    events = [first, second]
    assert render(events) == [
        PerceptionBlock(
            HEADER + BODY + "\n  [m1] 你好", (first.event_id, second.event_id), False
        )
    ]
    assert render(events, timezone=timezone(timedelta(hours=8))) == [
        PerceptionBlock(
            f"—— 2026-01-01 周四 23:45 ——\n\n{LOCATION}\n\n{BODY}",
            (first.event_id,),
            False,
        ),
        PerceptionBlock(
            "—— 2026-01-02 周五 00:00 ——\n\n" + BODY, (second.event_id,), False
        ),
    ]


def test_manual_account_message_is_not_role_feedback():
    manual = envelope(replace(TEXT, actor_id="1"))
    assert isinstance(manual.event, MessageEvent)
    own = replace(envelope(manual.event, 1), lunia_sent=True)
    a, b = render([manual, own])
    assert not a.is_self and "本账号" in a.content
    assert b.is_self


def test_gap_threshold_is_strict():
    prev = envelope(TEXT)
    assert (
        "——"
        not in render([envelope(TEXT, 60000)], previous=prev, time_gap_minutes=1)[
            0
        ].content
    )
    assert (
        "—— 15:46 ——"
        in render([envelope(TEXT, 60001)], previous=prev, time_gap_minutes=1)[0].content
    )
