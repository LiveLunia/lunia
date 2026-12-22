from dataclasses import dataclass

from lunia.core.events.models import EventEnvelope, MessageEvent


@dataclass(frozen=True, slots=True)
class ConversationKey:
    adapter_id: str | None
    account_id: str
    conversation_type: str
    conversation_id: str
    platform: str = "qq"

    @classmethod
    def of(cls, envelope: EventEnvelope) -> ConversationKey:
        event = envelope.event
        return cls(
            envelope.adapter_id,
            event.account_id,
            event.conversation_type,
            event.conversation_id,
            event.platform,
        )


@dataclass(frozen=True, slots=True)
class MessageKey:
    conversation: ConversationKey
    message_id: str | None
    event_id: str | None = None

    @classmethod
    def of(cls, envelope: EventEnvelope) -> MessageKey:
        assert isinstance(envelope.event, MessageEvent)
        mid = envelope.event.payload.message_id
        if mid.strip():
            return cls(ConversationKey.of(envelope), mid)
        return cls(ConversationKey.of(envelope), None, envelope.event_id)
