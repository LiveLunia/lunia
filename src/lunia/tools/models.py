from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from lunia.llm.models import ToolDefinition

type ToolHandler = Callable[
    [dict[str, object]],
    Awaitable[str],
]


@dataclass(frozen=True, slots=True)
class Tool:
    definition: ToolDefinition
    handler: ToolHandler
