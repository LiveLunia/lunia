from dataclasses import dataclass
from typing import Literal

from lunia.core.events.models import ConversationType

type Presence = Literal["online", "offline"]
type Activity = Literal["idle", "chatting"]


@dataclass(frozen=True, slots=True)
class ActorIdentity:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Focus:
    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str


@dataclass(slots=True)
class ActorState:
    presence: Presence = "offline"
    activity: Activity = "idle"
    focus: Focus | None = None
