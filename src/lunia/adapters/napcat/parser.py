from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, TypedDict

from lunia.core.events.models import (
    AtSegment,
    ChatEvent,
    ConversationType,
    FaceSegment,
    ForwardSegment,
    ImageSegment,
    JsonSegment,
    JsonValue,
    MessageEvent,
    MessagePayload,
    MessageSegment,
    Platform,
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


class _ChatEventFields(TypedDict):
    platform: Platform
    account_id: str
    conversation_type: ConversationType
    conversation_id: str
    conversation_name: str | None
    actor_id: str | None
    actor_name: str | None
    actor_alias: str | None
    timestamp: int


def optional_str(value: object) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"NapCat {field} 必须是字符串")
    return value


def _optional_name(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _freeze_json(value: object) -> JsonValue:
    if isinstance(value, dict):
        return _freeze_json_object(value)
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"消息段含有非 JSON 值: {type(value).__name__}")


def _freeze_json_object(value: dict[str, object]) -> Mapping[str, JsonValue]:
    return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})


def parse_segments(message: list[dict[str, Any]]) -> tuple[MessageSegment, ...]:
    """将 NapCat 消息段转换为内部消息段。"""
    segments: list[MessageSegment] = []

    for item in message:
        segment_type = item.get("type")
        data = item.get("data", {})

        if segment_type == "text":
            segments.append(
                TextSegment(text=_required_text(data.get("text", ""), "data.text"))
            )

        elif segment_type == "at":
            segments.append(AtSegment(target_id=str(data.get("qq", ""))))

        elif (
            segment_type == "face"
            and (face := str(data.get("id", ""))).isascii()
            and face.isdecimal()
        ):
            segments.append(FaceSegment(face))

        elif segment_type == "reply":
            segments.append(ReplySegment(message_id=str(data.get("id", ""))))

        elif segment_type == "image":
            segments.append(
                ImageSegment(
                    file=optional_str(data.get("file")),
                    file_id=optional_str(data.get("file_id")),
                    url=optional_str(data.get("url")),
                )
            )

        elif segment_type == "record":
            segments.append(
                RecordSegment(
                    file=optional_str(data.get("file")),
                    file_id=optional_str(data.get("file_id")),
                    url=optional_str(data.get("url")),
                    path=optional_str(data.get("path")),
                )
            )

        elif segment_type == "video":
            segments.append(
                VideoSegment(
                    file=optional_str(data.get("file")),
                    file_id=optional_str(data.get("file_id")),
                    url=optional_str(data.get("url")),
                )
            )

        elif segment_type == "forward":
            segments.append(ForwardSegment(forward_id=str(data.get("id", ""))))

        elif segment_type == "json":
            content = data.get("data")

            if isinstance(content, str):
                segments.append(JsonSegment(data=content))
            elif isinstance(content, dict):
                segments.append(JsonSegment(data=_freeze_json_object(content)))
            else:
                segments.append(
                    UnknownSegment(original_type="json", data=_freeze_json(data))
                )

        else:
            segments.append(
                UnknownSegment(original_type=str(segment_type), data=_freeze_json(data))
            )

    return tuple(segments)


def _parse_base(
    data: dict[str, Any],
    *,
    actor_id: str | None,
    actor_name: str | None = None,
    actor_alias: str | None = None,
) -> _ChatEventFields:
    group_id = data.get("group_id")
    is_group = group_id is not None
    timestamp = data["time"]
    if type(timestamp) is not int:
        raise TypeError("NapCat time 必须是整数")

    return {
        "platform": "qq",
        "account_id": str(data["self_id"]),
        "conversation_type": "group" if is_group else "private",
        "conversation_id": (str(group_id) if is_group else str(data["user_id"])),
        "conversation_name": _optional_name(data.get("group_name"))
        if is_group
        else None,
        "actor_id": actor_id,
        "actor_name": actor_name,
        "actor_alias": actor_alias,
        "timestamp": timestamp,
    }


def parse_message(data: dict[str, Any]) -> MessageEvent:
    sender = data.get("sender") or {}
    outgoing = data.get("post_type") == "message_sent"
    actor_id = str(data["self_id"] if outgoing else data["user_id"])

    group_id = data.get("group_id")
    is_group = group_id is not None

    fields = _parse_base(
        data,
        actor_id=actor_id,
        actor_name=_optional_name(sender.get("nickname")),
        actor_alias=_optional_name(sender.get("card" if is_group else "remark")),
    )
    if outgoing and not is_group and data.get("target_id") is not None:
        fields["conversation_id"] = str(data["target_id"])

    return MessageEvent(
        **fields,
        payload=MessagePayload(
            message_id=str(data["message_id"]),
            segments=parse_segments(data["message"]),
        ),
    )


def parse_poke(data: dict[str, Any]) -> PokeEvent:
    texts = [
        _required_text(item.get("txt", ""), "raw_info.txt")
        for item in (data.get("raw_info") or [])
        if isinstance(item, dict) and item.get("type") == "nor"
    ]

    is_group = data.get("group_id") is not None
    actor_id = str(data["user_id"] if is_group else data["sender_id"])

    return PokeEvent(
        **_parse_base(
            data,
            actor_id=actor_id,
        ),
        payload=PokePayload(
            target_id=str(data["target_id"]),
            target_name=None,
            target_alias=None,
            action_text=texts[0] if texts else "戳了戳",
            suffix_text="".join(texts[1:]),
        ),
    )


def parse_recall(data: dict[str, Any]) -> RecallEvent:
    is_group = data["notice_type"] == "group_recall"
    sender_id = str(data["user_id"])
    actor_id = str(data["operator_id"]) if is_group else sender_id

    fields = _parse_base(data, actor_id=actor_id)
    if not is_group:
        if data.get("group_id") is not None:
            raise ValueError("好友撤回包含群身份")
        if sender_id == fields["account_id"]:
            # 自身 friend_recall 的 user_id 是发送者。空对端等待感知入库前核实。
            peers = {
                str(data[k])
                for k in ("target_id", "peer_id")
                if data.get(k) is not None
            }
            if (
                len(peers) > 1
                or "" in peers
                or sender_id in peers
                or (
                    data.get("operator_id") is not None
                    and str(data["operator_id"]) != sender_id
                )
            ):
                raise ValueError("好友撤回身份冲突")
            fields["conversation_id"] = next(iter(peers), "")
    return RecallEvent(
        **fields,
        payload=RecallPayload(
            message_id=str(data["message_id"]),
            sender_id=sender_id,
            sender_name=None,
            sender_alias=None,
        ),
    )


def parse_chat(data: dict[str, Any]) -> ChatEvent | None:
    """将受支持的 NapCat 上报转换为聊天事件。"""

    post_type = data.get("post_type")
    notice_type = data.get("notice_type")

    if post_type in ("message", "message_sent"):
        return parse_message(data)
    if post_type == "notice":
        if notice_type == "notify" and data.get("sub_type") == "poke":
            return parse_poke(data)
        if notice_type in ("group_recall", "friend_recall"):
            return parse_recall(data)

    return None
