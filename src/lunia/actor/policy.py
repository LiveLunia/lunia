import re
from functools import cached_property
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    MessageSegment,
    ObservationEvent,
    RecallEvent,
    TextSegment,
)

type Mode = Literal["blocked", "listen", "interact"]
type Rule = Annotated[str, Field(min_length=1)]


class ActorPolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    groups: dict[Rule, Mode] = Field(default_factory=dict)
    private: dict[Rule, Mode] = Field(default_factory=dict)
    ignore_prefixes: list[Rule] = Field(default_factory=list)
    ignore_patterns: list[Rule] = Field(default_factory=list)

    @cached_property
    def patterns(self):
        return tuple(re.compile(s) for s in self.ignore_patterns)

    def ignores(self, segments: tuple[MessageSegment, ...]) -> bool:
        text = "".join(s.text for s in segments if isinstance(s, TextSegment))
        return text.lstrip().startswith(tuple(self.ignore_prefixes)) or any(
            r.search(text) for r in self.patterns
        )

    def mode(self, kind: str, cid: str) -> Mode:
        if kind == "group":
            return self.groups.get(cid, "interact")
        if kind == "private":
            return self.private.get(cid, "interact")
        return "interact"

    def accepts(self, envelope: EventEnvelope) -> bool:
        event = envelope.event
        if envelope.is_lunia_message or isinstance(
            event, (RecallEvent, ObservationEvent)
        ):
            return True
        return self.mode(
            event.conversation_type, event.conversation_id
        ) != "blocked" and not (
            isinstance(event, MessageEvent) and self.ignores(event.payload.segments)
        )


DEFAULT_POLICY = ActorPolicy()
