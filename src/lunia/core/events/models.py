import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID, uuid7

Platform = Literal["qq", "wechat", "telegram", "discord", "web", "cli"]
ConversationType = Literal["private", "group", "channel"]
type EventKind = Literal[
    "chat.message", "chat.poke", "chat.recall", "actor.observation"
]

type JsonValue = (
    str | int | float | bool | None | tuple[JsonValue, ...] | Mapping[str, JsonValue]
)


@dataclass(frozen=True, slots=True)
class TextSegment:
    text: str
    type: Literal["text"] = field(init=False, default="text")


@dataclass(frozen=True, slots=True)
class AtSegment:
    target_id: str
    display_name: str | None = None
    type: Literal["at"] = field(init=False, default="at")


@dataclass(frozen=True, slots=True)
class FaceSegment:
    face_id: str
    type: Literal["face"] = field(init=False, default="face")


@dataclass(frozen=True, slots=True)
class ReplySegment:
    message_id: str
    type: Literal["reply"] = field(init=False, default="reply")


@dataclass(frozen=True, slots=True)
class ImageSegment:
    file: str | None
    url: str | None
    resource_id: str | None = None
    file_id: str | None = None
    type: Literal["image"] = field(init=False, default="image")


@dataclass(frozen=True, slots=True)
class RecordSegment:
    file: str | None
    url: str | None
    path: str | None
    resource_id: str | None = None
    file_id: str | None = None
    type: Literal["record"] = field(init=False, default="record")


@dataclass(frozen=True, slots=True)
class VideoSegment:
    file: str | None
    url: str | None
    resource_id: str | None = None
    file_id: str | None = None
    type: Literal["video"] = field(init=False, default="video")


@dataclass(frozen=True, slots=True)
class ForwardSegment:
    forward_id: str
    resource_id: str | None = None
    type: Literal["forward"] = field(init=False, default="forward")


@dataclass(frozen=True, slots=True)
class JsonSegment:
    data: str | Mapping[str, JsonValue]
    type: Literal["json"] = field(init=False, default="json")


@dataclass(frozen=True, slots=True)
class UnknownSegment:
    original_type: str
    data: JsonValue
    type: Literal["unknown"] = field(init=False, default="unknown")


type MessageSegment = (
    TextSegment
    | AtSegment
    | FaceSegment
    | ReplySegment
    | ImageSegment
    | RecordSegment
    | VideoSegment
    | ForwardSegment
    | JsonSegment
    | UnknownSegment
)


@dataclass(frozen=True, slots=True)
class MessagePayload:
    """消息字段"""

    message_id: str
    segments: tuple[MessageSegment, ...]


@dataclass(frozen=True, slots=True)
class PokePayload:
    """戳一戳字段"""

    target_id: str
    target_name: str | None
    target_alias: str | None
    action_text: str
    suffix_text: str


@dataclass(frozen=True, slots=True)
class RecallPayload:
    """撤回字段"""

    message_id: str
    sender_id: str | None
    sender_name: str | None
    sender_alias: str | None


@dataclass(frozen=True, slots=True)
class ChatEventBase:
    """基本聊天事件"""

    platform: Platform
    account_id: str
    conversation_type: ConversationType
    conversation_id: str
    conversation_name: str | None
    actor_id: str | None
    actor_name: str | None
    actor_alias: str | None
    timestamp: int


@dataclass(frozen=True, slots=True)
class MessageEvent(ChatEventBase):
    """消息事件"""

    payload: MessagePayload
    kind: Literal["chat.message"] = field(init=False, default="chat.message")


@dataclass(frozen=True, slots=True)
class PokeEvent(ChatEventBase):
    """戳一戳事件"""

    payload: PokePayload
    kind: Literal["chat.poke"] = field(init=False, default="chat.poke")


@dataclass(frozen=True, slots=True)
class RecallEvent(ChatEventBase):
    """撤回事件"""

    payload: RecallPayload
    kind: Literal["chat.recall"] = field(init=False, default="chat.recall")


type ChatEvent = MessageEvent | PokeEvent | RecallEvent


@dataclass(frozen=True, slots=True)
class ObservationPayload:
    resource_id: str
    description: str
    source_event_id: str


@dataclass(frozen=True, slots=True)
class ObservationEvent(ChatEventBase):
    payload: ObservationPayload
    kind: Literal["actor.observation"] = field(init=False, default="actor.observation")


type LuniaEvent = ChatEvent | ObservationEvent


def parse_event_id(event_id: str) -> UUID:
    if not isinstance(event_id, str):
        raise TypeError("event_id must be a string")
    if not re.fullmatch(r"evt_[0-9a-f]{32}", event_id):
        raise ValueError("event_id must be evt_ followed by 32 lowercase hex digits")
    uid = UUID(event_id.removeprefix("evt_"))
    if uid.version != 7:
        raise ValueError("Event ID must be a UUIDv7")
    return uid


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    event: LuniaEvent
    adapter_id: str | None = None
    event_id: str = field(default_factory=lambda: f"evt_{uuid7().hex}")
    created_at: int = field(init=False)
    # 仅内部发送成功反馈设置。持久化来源，不充当平台操作凭据。
    lunia_sent: bool = False

    @property
    def is_lunia_message(self) -> bool:
        return (
            self.lunia_sent
            and isinstance(self.event, MessageEvent)
            and self.event.actor_id == self.event.account_id
            and bool(self.event.payload.message_id.strip())
        )

    def __post_init__(self) -> None:
        object.__setattr__(self, "created_at", parse_event_id(self.event_id).time)
