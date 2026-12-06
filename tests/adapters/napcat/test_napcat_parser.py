import asyncio
from dataclasses import FrozenInstanceError
from operator import setitem
from types import MappingProxyType
from unittest.mock import Mock

import pytest

from lunia.adapters.napcat.parser import parse_chat, parse_segments
from lunia.core.actions.models import Poke
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    AtSegment,
    ConversationType,
    EventEnvelope,
    ForwardSegment,
    ImageSegment,
    JsonSegment,
    MessageEvent,
    MessagePayload,
    MessageSegment,
    PokeEvent,
    PokePayload,
    RecallEvent,
    RecallPayload,
    RecordSegment,
    ReplySegment,
    TextSegment,
    UnknownSegment,
    VideoSegment,
)
from lunia.demo.chat_events import reply_to_poke
from lunia.formatters.ui import format_segments


@pytest.mark.parametrize(
    ("conversation_type", "group", "conversation_id", "conversation_name", "alias"),
    [
        ("group", {"group_id": 10, "group_name": "测试群"}, "10", "测试群", "群名片"),
        ("private", {}, "2", None, "私聊备注"),
    ],
)
def test_parse_message(
    conversation_type: ConversationType,
    group: dict[str, object],
    conversation_id: str,
    conversation_name: str | None,
    alias: str,
) -> None:
    event = parse_chat(
        {
            "post_type": "message",
            "self_id": 1,
            "user_id": 2,
            "message_id": 42,
            "time": 123,
            "message": [{"type": "text", "data": {"text": "hello"}}],
            "sender": {"nickname": "昵称", "card": "群名片", "remark": "私聊备注"},
            **group,
        }
    )

    assert event == MessageEvent(
        platform="qq",
        account_id="1",
        conversation_type=conversation_type,
        conversation_id=conversation_id,
        conversation_name=conversation_name,
        actor_id="2",
        actor_name="昵称",
        actor_alias=alias,
        timestamp=123,
        payload=MessagePayload("42", (TextSegment("hello"),)),
    )


@pytest.mark.parametrize(
    ("raw_info", "action_text", "suffix_text"),
    [
        (
            [
                {"type": "nor", "txt": "拍了拍"},
                {"type": "img"},
                {"type": "nor", "txt": "！"},
            ],
            "拍了拍",
            "！",
        ),
        (None, "戳了戳", ""),
    ],
)
def test_parse_poke(
    raw_info: list[dict[str, str]] | None, action_text: str, suffix_text: str
) -> None:
    event = parse_chat(
        {
            "post_type": "notice",
            "notice_type": "notify",
            "sub_type": "poke",
            "self_id": 1,
            "user_id": 2,
            "target_id": 3,
            "group_id": 10,
            "time": 123,
            "raw_info": raw_info,
        }
    )

    assert isinstance(event, PokeEvent)
    assert (event.kind, event.actor_id, event.conversation_id) == (
        "chat.poke",
        "2",
        "10",
    )
    assert event.payload == PokePayload("3", None, None, action_text, suffix_text)


@pytest.mark.parametrize(
    ("fields", "scope", "actor", "conversation", "target", "should_reply"),
    [
        pytest.param(
            {"user_id": 20, "sender_id": 2},
            "private",
            "2",
            "20",
            1,
            True,
            id="private-incoming",
        ),
        pytest.param(
            {"user_id": 2, "sender_id": 1},
            "private",
            "1",
            "2",
            2,
            False,
            id="private-own",
        ),
        pytest.param(
            {"group_id": 10, "user_id": 2, "sender_id": 1},
            "group",
            "2",
            "10",
            1,
            True,
            id="group-incoming",
        ),
        pytest.param(
            {"group_id": 10, "user_id": 1, "sender_id": 2},
            "group",
            "1",
            "10",
            2,
            False,
            id="group-own",
        ),
    ],
)
def test_poke_reply_uses_platform_actor_and_ignores_own_pokes(
    fields: dict[str, int],
    scope: ConversationType,
    actor: str,
    conversation: str,
    target: int,
    should_reply: bool,
) -> None:
    event = parse_chat(
        {
            "post_type": "notice",
            "notice_type": "notify",
            "sub_type": "poke",
            "self_id": 1,
            "target_id": target,
            "time": 123,
            **fields,
        }
    )
    assert isinstance(event, PokeEvent)
    assert (event.conversation_type, event.conversation_id, event.actor_id) == (
        scope,
        conversation,
        actor,
    )
    assert event.payload.target_id == str(target)
    actions = Mock(spec=ActionRouter)

    asyncio.run(reply_to_poke(EventEnvelope(event, "qq-test"), actions=actions))

    if should_reply:
        actions.execute.assert_awaited_once_with(
            Poke("qq-test", scope, conversation, actor)
        )
    else:
        actions.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("notice_type", "group", "actor_id", "conversation_type", "conversation_id"),
    [
        ("group_recall", {"group_id": 10, "operator_id": 3}, "3", "group", "10"),
        ("friend_recall", {}, "2", "private", "2"),
    ],
)
def test_parse_recall(
    notice_type: str,
    group: dict[str, int],
    actor_id: str,
    conversation_type: ConversationType,
    conversation_id: str,
) -> None:
    event = parse_chat(
        {
            "post_type": "notice",
            "notice_type": notice_type,
            "self_id": 1,
            "user_id": 2,
            "message_id": 42,
            "time": 123,
            **group,
        }
    )

    assert isinstance(event, RecallEvent)
    assert event.kind == "chat.recall"
    assert event.actor_id == actor_id
    assert event.conversation_type == conversation_type
    assert event.conversation_id == conversation_id
    assert event.payload == RecallPayload("42", "2", None, None)


def test_parse_chat_ignores_unsupported_report() -> None:
    assert (
        parse_chat({"post_type": "meta_event", "meta_event_type": "heartbeat"}) is None
    )
    assert (
        parse_chat(
            {"post_type": "notice", "notice_type": "notify", "sub_type": "other"}
        )
        is None
    )


@pytest.mark.parametrize(
    ("fields", "field_name"),
    [
        ({"time": {"seconds": 123}}, "time"),
        ({"message": [{"type": "text", "data": {"text": ["hello"]}}]}, r"data\.text"),
        (
            {
                "post_type": "notice",
                "notice_type": "notify",
                "sub_type": "poke",
                "target_id": 1,
                "raw_info": [{"type": "nor", "txt": {"text": "hello"}}],
            },
            r"raw_info\.txt",
        ),
    ],
)
def test_parse_rejects_invalid_required_scalars(
    fields: dict[str, object], field_name: str
) -> None:
    with pytest.raises(TypeError, match=field_name):
        parse_chat(
            {
                "post_type": "message",
                "self_id": 1,
                "user_id": 2,
                "message_id": 42,
                "time": 123,
                "message": [],
                **fields,
            }
        )


def test_parse_treats_invalid_optional_names_as_missing() -> None:
    event = parse_chat(
        {
            "post_type": "message",
            "self_id": 1,
            "user_id": 2,
            "group_id": 10,
            "group_name": ["测试群"],
            "sender": {"nickname": {"text": "测试用户"}, "card": ""},
            "message_id": 42,
            "time": 123,
            "message": [],
        }
    )
    assert isinstance(event, MessageEvent)
    assert event.conversation_name is None
    assert event.actor_name is None
    assert event.actor_alias == ""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"type": "text", "data": {"text": "hello"}}, TextSegment("hello")),
        ({"type": "at", "data": {"qq": "all"}}, AtSegment("all")),
        ({"type": "reply", "data": {"id": 42}}, ReplySegment("42")),
        (
            {
                "type": "image",
                "data": {"file": "image.png", "url": "https://example.com"},
            },
            ImageSegment("image.png", "https://example.com"),
        ),
        (
            {
                "type": "record",
                "data": {"file": "voice.amr", "url": "", "path": "/voice"},
            },
            RecordSegment("voice.amr", None, "/voice"),
        ),
        (
            {"type": "video", "data": {"url": "https://example.com"}},
            VideoSegment(None, "https://example.com"),
        ),
        ({"type": "forward", "data": {"id": 99}}, ForwardSegment("99")),
        ({"type": "json", "data": {"data": '{"a":1}'}}, JsonSegment('{"a":1}')),
        ({"type": "json", "data": {"data": {"a": 1}}}, JsonSegment({"a": 1})),
        (
            {"type": "extension", "data": {"enabled": True}},
            UnknownSegment("extension", {"enabled": True}),
        ),
        (
            {"type": "json", "data": {"data": [None, 2]}},
            UnknownSegment("json", {"data": (None, 2)}),
        ),
    ],
)
def test_parse_segment_fields(raw: dict[str, object], expected: MessageSegment) -> None:
    assert parse_segments([raw]) == (expected,)


@pytest.mark.parametrize("segment_type", ["json", "extension"])
def test_parse_embedded_json_as_read_only_snapshot(segment_type: str) -> None:
    entry = {"text": "原始内容"}
    entries = [entry]
    fields = {"items": entries}
    data = {"data": fields} if segment_type == "json" else fields
    (segment,) = parse_segments([{"type": segment_type, "data": data}])

    assert isinstance(segment, (JsonSegment, UnknownSegment))
    assert isinstance(segment.data, MappingProxyType)
    frozen_entries = segment.data["items"]
    assert isinstance(frozen_entries, tuple)
    frozen_entry = frozen_entries[0]
    assert isinstance(frozen_entry, MappingProxyType)

    entry["text"] = "修改后"
    entries.clear()
    fields["items"] = []
    assert frozen_entries == ({"text": "原始内容"},)
    with pytest.raises(TypeError):
        setitem(segment.data, "items", ())  # pyright: ignore[reportCallIssue, reportArgumentType]
    with pytest.raises(TypeError):
        setitem(frozen_entry, "text", "修改后")


def test_event_and_envelope_fields_are_frozen() -> None:
    text = TextSegment("hello")
    payload = MessagePayload("42", (text,))
    event = MessageEvent("qq", "1", "private", "2", None, "2", None, None, 123, payload)
    envelope = EventEnvelope(event, adapter_id="napcat-main")

    for obj, field_name in (
        (text, "text"),
        (payload, "segments"),
        (event, "kind"),
        (envelope, "adapter_id"),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field_name, None)

    match envelope.event:
        case MessageEvent(
            payload=MessagePayload(segments=(TextSegment(text=content),))
        ):
            assert content == "hello"
        case _:
            pytest.fail("未匹配到含文本段的消息事件")


def test_format_segments_displays_placeholders_in_order() -> None:
    segments = (
        AtSegment("all"),
        TextSegment(" hello"),
        ReplySegment("42"),
        ImageSegment(None, None),
        RecordSegment(None, None, None),
        VideoSegment(None, None),
        ForwardSegment("99"),
        JsonSegment("{}"),
        UnknownSegment("extension", None),
    )
    assert format_segments(segments) == (
        "@全体成员 hello\n↳ [引用消息, 尚未展开]\n[图片][语音][视频][合并转发][JSON卡片][extension]"
    )
