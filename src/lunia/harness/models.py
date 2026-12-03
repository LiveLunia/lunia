from dataclasses import dataclass

from lunia.llm.models import LLMResponse, Message, Usage


@dataclass(frozen=True, slots=True)
class HarnessResult:
    response: LLMResponse
    messages: tuple[Message, ...]
    usage: Usage | None = None


@dataclass(frozen=True, slots=True)
class Turn:
    messages: tuple[Message, ...]
