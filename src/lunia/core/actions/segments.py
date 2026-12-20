from dataclasses import dataclass

from lunia.core.events.models import TextSegment
from lunia.core.identity import MessageKey


@dataclass(frozen=True, slots=True)
class SendAt:
    user_id: str


@dataclass(frozen=True, slots=True)
class SendReply:
    target: MessageKey


@dataclass(frozen=True, slots=True)
class SendImage:
    resource_id: str


@dataclass(frozen=True, slots=True)
class SendFace:
    face_id: str


type OutboundSegment = TextSegment | SendAt | SendReply | SendImage | SendFace
