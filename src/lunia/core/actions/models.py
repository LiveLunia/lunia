from dataclasses import dataclass, field
from typing import Protocol

from lunia.core.actions.segments import OutboundSegment
from lunia.core.events.models import ConversationType, EventEnvelope
from lunia.core.identity import MessageKey


class Action(Protocol):
    """描述可以按 Adapter 实例路由的行动。"""

    @property
    def adapter_id(self) -> str: ...


@dataclass(frozen=True, slots=True)
class SendMessage:
    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str
    segments: tuple[OutboundSegment, ...]
    account_id: str = field(kw_only=True)


@dataclass(frozen=True, slots=True)
class RecallMessage:
    adapter_id: str
    target: MessageKey


@dataclass(frozen=True, slots=True)
class RecallAccepted:
    """平台已受理。实际撤回由独立的 RecallEvent 确认。"""

    target: MessageKey


@dataclass(frozen=True, slots=True)
class Poke:
    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str
    user_id: str
    account_id: str = field(kw_only=True)


@dataclass(frozen=True, slots=True)
class SendMessageResult:
    """平台确认发送，可能同时返回消息标识。"""

    message_id: str | None = None
    feedback: EventEnvelope | None = field(default=None, compare=False)


type ActionResult = SendMessageResult | RecallAccepted | None
