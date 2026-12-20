import json
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass
from types import MappingProxyType
from typing import Any

from .models import (
    AtSegment,
    EventEnvelope,
    FaceSegment,
    ForwardSegment,
    ImageSegment,
    JsonSegment,
    JsonValue,
    LuniaEvent,
    MessageEvent,
    MessagePayload,
    MessageSegment,
    ObservationEvent,
    ObservationPayload,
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

_SEGMENT_TYPES: dict[str, type[MessageSegment]] = {
    "text": TextSegment,
    "face": FaceSegment,
    "at": AtSegment,
    "reply": ReplySegment,
    "image": ImageSegment,
    "record": RecordSegment,
    "video": VideoSegment,
    "forward": ForwardSegment,
    "json": JsonSegment,
    "unknown": UnknownSegment,
}


def _encode_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {key: _encode_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_encode_value(item) for item in value)
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _encode_value(getattr(value, field.name))
            for field in fields(value)
        }
    raise TypeError(f"Unsupported event value: {type(value).__name__}")


def _decode_json_value(value: object) -> JsonValue:
    if isinstance(value, dict):
        return MappingProxyType(
            {key: _decode_json_value(item) for key, item in value.items()}
        )
    if isinstance(value, list):
        return tuple(_decode_json_value(item) for item in value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


def _decode_segment(data: dict[str, Any]) -> MessageSegment:
    fields = data.copy()
    segment_type = fields.pop("type")

    cls = _SEGMENT_TYPES.get(segment_type)

    if cls is None:
        raise ValueError(f"Unsupported segment type: {segment_type}")

    if cls in (JsonSegment, UnknownSegment):
        fields["data"] = _decode_json_value(fields["data"])

    return cls(**fields)


def _decode_message(data: dict[str, Any]) -> MessageEvent:
    fields = data.copy()
    fields.pop("kind")

    payload = fields.pop("payload")

    return MessageEvent(
        **fields,
        payload=MessagePayload(
            message_id=payload["message_id"],
            segments=tuple(_decode_segment(segment) for segment in payload["segments"]),
        ),
    )


def _decode_poke(data: dict[str, Any]) -> PokeEvent:
    fields = data.copy()
    fields.pop("kind")

    payload = PokePayload(**fields.pop("payload"))

    return PokeEvent(**fields, payload=payload)


def _decode_recall(data: dict[str, Any]) -> RecallEvent:
    fields = data.copy()
    fields.pop("kind")

    payload = RecallPayload(**fields.pop("payload"))

    return RecallEvent(**fields, payload=payload)


def _decode_observation(data: dict[str, Any]) -> ObservationEvent:
    fields = data.copy()
    fields.pop("kind")
    payload = ObservationPayload(**fields.pop("payload"))
    return ObservationEvent(**fields, payload=payload)


_EVENT_DECODERS: dict[str, Callable[[dict[str, Any]], LuniaEvent]] = {
    "chat.message": _decode_message,
    "chat.poke": _decode_poke,
    "chat.recall": _decode_recall,
    "actor.observation": _decode_observation,
}


def decode_event(data: str) -> EventEnvelope:
    """从 JSON 恢复事件信封。"""
    fields = json.loads(data)

    event_data = fields["event"]
    kind = event_data["kind"]

    decoder = _EVENT_DECODERS.get(kind)

    if decoder is None:
        raise ValueError(f"Unsupported event kind: {kind}")

    envelope = EventEnvelope(
        event=decoder(event_data),
        adapter_id=fields["adapter_id"],
        event_id=fields["event_id"],
        lunia_sent=fields.get("lunia_sent") is True,
    )

    if envelope.created_at != fields["created_at"]:
        raise ValueError("Event creation timestamp mismatch")

    return envelope


def encode_event(envelope: EventEnvelope) -> str:
    """将事件信封序列化为 JSON。"""
    return json.dumps(
        _encode_value(envelope),
        ensure_ascii=False,
        separators=(",", ":"),
    )
