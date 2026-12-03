import asyncio
from dataclasses import dataclass, field

from lunia.core.events.models import ConversationType
from lunia.llm.models import Message

from .models import Turn


@dataclass(frozen=True, slots=True)
class SessionKey:
    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str


@dataclass(slots=True)
class Session:
    turns: list[Turn] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def get_messages(self) -> list[Message]:
        messages: list[Message] = []
        for turn in self.turns:
            messages.extend(turn.messages)
        return messages


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[SessionKey, Session] = {}

    def get_or_create(self, key: SessionKey) -> Session:
        if key not in self._sessions:
            self._sessions[key] = Session()

        return self._sessions[key]
