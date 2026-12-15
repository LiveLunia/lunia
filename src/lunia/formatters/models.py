from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PerceptionBlock:
    content: str
    event_ids: tuple[str, ...]
    is_self: bool
