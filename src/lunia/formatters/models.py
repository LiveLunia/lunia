from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class PerceptionBlock:
    content: str
    event_ids: tuple[str, ...]
    is_self: bool
    message_body: str | None = field(default=None, compare=False, repr=False)
