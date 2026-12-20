import json
from dataclasses import replace
from types import MappingProxyType
from uuid import UUID, uuid4, uuid7

import pytest

from lunia.adapters.napcat.parser import parse_segments
from lunia.core.events.codec import decode_event, encode_event
from lunia.core.events.models import (
    AtSegment,
    EventEnvelope,
    FaceSegment,
    ForwardSegment,
    ImageSegment,
    JsonSegment,
    LuniaEvent,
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


def _message(*segments: MessageSegment) -> MessageEvent:
    return MessageEvent(
        platform="qq",
        account_id="1",
        conversation_type="group",
        conversation_id="10",
        conversation_name="测试群",
        actor_id="2",
        actor_name="小明",
        actor_alias=None,
        timestamp=123,
        payload=MessagePayload("42", segments),
    )


def test_legacy_media_without_resource_references():
    original = EventEnvelope(
        _message(
            ImageSegment("image", None),
            RecordSegment("voice", None, None),
            VideoSegment(None, "url"),
        ),
        "main",
    )
    encoded = json.loads(encode_event(original))
    for segment in encoded["event"]["payload"]["segments"]:
        del segment["resource_id"]
        del segment["file_id"]
    assert decode_event(json.dumps(encoded)) == original


def test_envelope_generates_unique_uuid7_per_instance() -> None:
    event = _message()
    envelopes = [EventEnvelope(event) for _ in range(128)]
    assert len({item.event_id for item in envelopes}) == len(envelopes)
    for item in envelopes:
        uid = UUID(item.event_id.removeprefix("evt_"))
        assert item.event_id == f"evt_{uid.hex}"
        assert uid.version == 7
        assert item.created_at == uid.time


def test_legacy_envelope_arguments_and_replace() -> None:
    event = _message()
    assert EventEnvelope(event).adapter_id is None
    for original in (
        EventEnvelope(event, "main"),
        EventEnvelope(event=event, adapter_id="main"),
    ):
        assert original.event is event
        assert original.adapter_id == "main"
        enriched = replace(original, event=replace(event, actor_alias="群名片"))
        assert enriched.event_id == original.event_id
        assert enriched.created_at == original.created_at


def test_explicit_id_determines_creation_time_independently_of_event_time() -> None:
    envelope = EventEnvelope(
        _message(), event_id="evt_018bcfe5680070008000000000000000"
    )
    assert envelope.created_at == 1_700_000_000_000
    assert envelope.event.timestamp == 123
    assert decode_event(encode_event(envelope)) == envelope


@pytest.mark.parametrize(
    "event_id",
    [
        pytest.param(uuid7().hex, id="missing-prefix"),
        pytest.param(f"msg_{uuid7().hex}", id="wrong-prefix"),
        "evt_",
        "evt_not-a-uuid",
        pytest.param(f"evt_{uuid4().hex}", id="uuid4"),
        pytest.param(f"evt_{uuid7()}", id="hyphenated"),
        "evt_018BCFE5680070008000000000000000",
        "evt_018bcfe568007000800000000000000",
        "evt_018bcfe56800700080000000000000000",
        "evt_018bcfe568007000800000000000000g",
        "evt_018bcfe5680070008000000000000000\n",
        pytest.param("evt_018bcfe5680070000000000000000000", id="invalid-variant"),
    ],
)
def test_invalid_id_rejected_on_creation_and_decode(event_id: str) -> None:
    event = _message()
    with pytest.raises(ValueError):
        EventEnvelope(event, event_id=event_id)
    fields = json.loads(encode_event(EventEnvelope(event)))
    fields["event_id"] = event_id
    with pytest.raises(ValueError):
        decode_event(json.dumps(fields))


@pytest.mark.parametrize(
    "event",
    [
        _message(
            TextSegment("你好，世界！\n第二行"),
            AtSegment("3"),
            ReplySegment("41"),
            ImageSegment(None, "https://example.invalid/图片"),
            RecordSegment("音频", None, "/语音/1"),
            VideoSegment("视频", None),
            ForwardSegment("合并转发"),
            JsonSegment('{"标题":"卡片"}'),
            JsonSegment({"对象": {"空": None, "数字": 1.5, "开关": False}}),
            FaceSegment("14"),
            UnknownSegment("face", {"id": 7, "名称": "微笑"}),
        ),
        _message(),
        PokeEvent(
            "qq",
            "1",
            "private",
            "2",
            None,
            "2",
            "小明",
            None,
            124,
            PokePayload("1", "露妮娅", None, "戳了戳", ""),
        ),
        RecallEvent(
            "qq",
            "1",
            "group",
            "10",
            "测试群",
            None,
            None,
            None,
            125,
            RecallPayload("42", "2", None, "小明"),
        ),
    ],
    ids=["all-segments", "empty-message", "poke", "recall"],
)
def test_event_round_trip(event: LuniaEvent) -> None:
    original = EventEnvelope(event, "main")
    encoded = encode_event(original)
    assert json.loads(encoded)["event"]["kind"] == event.kind
    restored = decode_event(encoded)
    assert restored == original
    if isinstance(restored.event, MessageEvent):
        assert isinstance(restored.event.payload.segments, tuple)


@pytest.mark.parametrize(
    "segment",
    [
        JsonSegment({"数组": (1, {"嵌套": (None, True, "中文")}, ())}),
        UnknownSegment("custom", ({"数组": (2.5, False)}, ())),
    ],
    ids=["json-object", "unknown-array"],
)
def test_nested_json_arrays_round_trip_as_tuples(segment: MessageSegment) -> None:
    original = EventEnvelope(_message(segment))
    restored = decode_event(encode_event(original))
    assert restored.event.payload == original.event.payload


@pytest.mark.parametrize("kind", ["json", "custom"])
def test_napcat_read_only_mapping_round_trip(kind: str) -> None:
    data = {"对象": [{"值": 1}]}
    segments = parse_segments(
        [{"type": kind, "data": {"data": data} if kind == "json" else data}]
    )
    original = EventEnvelope(_message(*segments))
    restored = decode_event(encode_event(original))
    assert restored == original
    assert isinstance(restored.event, MessageEvent)
    (segment,) = restored.event.payload.segments
    assert isinstance(segment, (JsonSegment, UnknownSegment))
    assert isinstance(segment.data, MappingProxyType)
    items = segment.data["对象"]
    assert isinstance(items, tuple)
    assert isinstance(items[0], MappingProxyType)
    assert encode_event(restored) == encode_event(original)


def test_unsupported_event_kind() -> None:
    fields = json.loads(encode_event(EventEnvelope(_message())))
    fields["event"]["kind"] = "chat.unsupported"
    with pytest.raises(ValueError, match="Unsupported event kind"):
        decode_event(json.dumps(fields))


def test_unsupported_segment_type() -> None:
    fields = json.loads(encode_event(EventEnvelope(_message(TextSegment("文本")))))
    fields["event"]["payload"]["segments"][0]["type"] = "unsupported"
    with pytest.raises(ValueError, match="Unsupported segment type"):
        decode_event(json.dumps(fields))


@pytest.mark.parametrize("event_id", [None, 123, False, [], {}])
def test_non_string_event_id_rejected_on_decode(event_id: object) -> None:
    fields = json.loads(encode_event(EventEnvelope(_message())))
    fields["event_id"] = event_id
    with pytest.raises(TypeError, match="event_id must be a string"):
        decode_event(json.dumps(fields))


def test_mismatched_creation_time() -> None:
    fields = json.loads(encode_event(EventEnvelope(_message())))
    fields["created_at"] += 1
    with pytest.raises(ValueError, match="timestamp mismatch"):
        decode_event(json.dumps(fields))


def test_truncated_json() -> None:
    encoded = encode_event(EventEnvelope(_message()))
    with pytest.raises(json.JSONDecodeError):
        decode_event(encoded[:-1])


def test_legacy_envelope_cannot_prove_lunia_sent():
    fields = json.loads(encode_event(EventEnvelope(_message(TextSegment("旧消息")))))
    del fields["lunia_sent"]
    assert not decode_event(json.dumps(fields)).is_lunia_message
