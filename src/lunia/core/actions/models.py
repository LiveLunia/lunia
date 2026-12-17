from dataclasses import dataclass, field
from typing import Protocol

from lunia.core.events.models import ConversationType, EventEnvelope


class Action(Protocol):
    """描述可以按 Adapter 实例路由的行动。"""

    @property
    def adapter_id(self) -> str: ...


@dataclass(frozen=True, slots=True)
class SendMessage:
    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str
    content: str


@dataclass(frozen=True, slots=True)
class Poke:
    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str
    user_id: str


@dataclass(frozen=True, slots=True)
class SendMessageResult:
    """平台确认发送，可能同时返回消息标识。"""

    message_id: str | None = None
    feedback: EventEnvelope | None = field(default=None, compare=False)


type ActionResult = SendMessageResult | None
