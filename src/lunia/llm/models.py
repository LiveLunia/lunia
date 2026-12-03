from dataclasses import dataclass
from typing import Literal

type Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True, slots=True)
class TextPart:
    text: str


@dataclass(frozen=True, slots=True)
class ImagePart:
    resource_id: str


@dataclass(frozen=True, slots=True)
class FilePart:
    resource_id: str


type ContentPart = TextPart | ImagePart | FilePart


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, object]


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: tuple[ContentPart, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


def parts_to_text(content: tuple[ContentPart, ...]) -> str:
    texts: list[str] = []
    for part in content:
        if not isinstance(part, TextPart):
            raise ValueError(f"不支持将 {type(part).__name__} 转换为纯文本")
        texts.append(part.text)

    return "".join(texts)


def to_text(message: Message) -> str:
    if message.tool_calls or message.tool_call_id is not None:
        raise ValueError("不支持将工具调用消息转换为纯文本")

    return parts_to_text(message.content)


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass(frozen=True, slots=True)
class LLMRequest:
    model: str  # 内部模型名称
    messages: list[Message]
    max_tokens: int | None = None
    tools: tuple[ToolDefinition, ...] = ()


@dataclass(frozen=True, slots=True)
class LLMResponse:
    message: Message
    model: str
    usage: Usage | None = None
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class TextDelta:
    """模型生成的文本增量。"""

    text: str


@dataclass(frozen=True, slots=True)
class ToolCallDelta:
    """尚未聚合完成的工具调用片段。"""

    index: int
    id: str | None = None
    name: str | None = None
    arguments: str | None = None


@dataclass(frozen=True, slots=True)
class StreamEnd:
    """流式响应正常接收结束后的元数据。"""

    model: str
    finish_reason: str
    usage: Usage | None = None


type StreamEvent = TextDelta | ToolCallDelta | StreamEnd
