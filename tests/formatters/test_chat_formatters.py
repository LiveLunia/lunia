from dataclasses import replace

import pytest

from lunia.core.events.models import (
    ChatEvent,
    ConversationType,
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
from lunia.formatters.actor import format_actor_event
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

    assert_format(
        event, location, "(小明)群名片: \n↳ [引用消息, 尚未展开]\n看这里[图片]"
    )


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
