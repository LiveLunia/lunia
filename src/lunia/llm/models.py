from dataclasses import dataclass
from typing import Literal

type Role = Literal["system", "user", "assistant", "tool"]


class ImageInputError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class TextPart:
    """纯文本内容片段。"""

    text: str


@dataclass(frozen=True, slots=True)
class ImagePart:
    """图片内容片段，仅持有 ResourceStore 颁发的轻量 resource_id 引用。"""

    resource_id: str


@dataclass(frozen=True, slots=True)
class FilePart:
    """文件内容片段引用（当前仅预留类型，协议层尚未支持）。"""

    resource_id: str


type ContentPart = TextPart | ImagePart | FilePart


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """向模型暴露的工具声明，parameters 为 Draft 2020-12 JSON Schema 对象。"""

    name: str
    description: str
    parameters: dict[str, object]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """模型发起的单次工具调用，arguments 保留原始 JSON 字符串供执行器校验。"""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class Message:
    """与具体模型协议解耦的不可变对话消息。

    tool_calls 仅用于 assistant 消息，tool_call_id 仅用于回填结果的 tool 消息。
    """

    role: Role
    content: tuple[ContentPart, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


def parts_to_text(content: tuple[ContentPart, ...]) -> str:
    """按顺序拼接纯文本片段；遇到非 TextPart 时显式报错，防止静默丢弃多模态内容。"""
    texts: list[str] = []
    for part in content:
        if not isinstance(part, TextPart):
            raise ValueError(f"不支持将 {type(part).__name__} 转换为纯文本")
        texts.append(part.text)

    return "".join(texts)


def to_text(message: Message) -> str:
    """提取纯文本消息正文；携带工具字段或非文本片段时显式报错。"""
    if message.tool_calls or message.tool_call_id is not None:
        raise ValueError("不支持将工具调用消息转换为纯文本")

    return parts_to_text(message.content)


@dataclass(frozen=True, slots=True)
class Usage:
    """单次模型调用或整轮累计的 token 用量统计。"""

    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass(frozen=True, slots=True)
class LLMRequest:
    """统一模型请求契约；model 为内部别名，tools 为本轮授权工具集合。

    可选生成参数非 None 时覆盖 ModelConfig 默认值，仍为 None 时协议层省略。
    """

    model: str  # 内部模型名称
    messages: list[Message]
    max_tokens: int | None = None
    tools: tuple[ToolDefinition, ...] = ()
    temperature: float | None = None
    reasoning_effort: str | None = None


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """统一模型完整响应，model 为服务端实际返回的模型标识。"""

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
    """按 index 关联的流式工具调用增量片段，id/name/arguments 可分片到达。"""

    index: int
    id: str | None = None
    name: str | None = None
    arguments: str | None = None


@dataclass(frozen=True, slots=True)
class StreamEnd:
    """流式响应正常接收结束后的唯一终态事件；流异常中断或取消时不会产出。"""

    model: str
    finish_reason: str
    usage: Usage | None = None


# 协议层流式输出的标准事件联合，供 StreamAggregator 聚合与 StreamHandler 实时观测。
type StreamEvent = TextDelta | ToolCallDelta | StreamEnd
