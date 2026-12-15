from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from lunia.llm.models import LLMResponse, Message, StreamEvent, Usage

type StreamHandler = Callable[[StreamEvent], Awaitable[None]]

type InjectionRole = Literal["system", "user", "assistant"]
type PromptPosition = Literal["start"] | int
type InjectionMode = Literal["append", "replace"]


@dataclass(frozen=True, slots=True)
class PromptInjection:
    content: str
    key: str | None = None
    role: InjectionRole = "system"
    position: PromptPosition = "start"
    mode: InjectionMode = "append"


@dataclass(frozen=True, slots=True)
class HarnessResult:
    response: LLMResponse
    messages: tuple[Message, ...]
    usage: Usage | None = None


@dataclass(frozen=True, slots=True)
class Turn:
    """会话历史中的最小原子提交与裁剪单位。

    完整打包一次用户输入及其触发的全部模型与工具消息，按整轮裁剪以避免破坏
    tool_calls 与对应 tool 结果的协议配对。
    """

    messages: tuple[Message, ...]
