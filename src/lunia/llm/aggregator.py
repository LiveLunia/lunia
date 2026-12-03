from dataclasses import dataclass, field

from .models import (
    LLMResponse,
    Message,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallDelta,
)


@dataclass(slots=True)
class _ToolCallBuffer:
    """暂存尚未聚合完成的工具调用。"""

    id: str | None = None
    name: str | None = None
    arguments: list[str] = field(default_factory=list)


class StreamAggregator:
    """将流式增量聚合为完整的 LLMResponse。"""

    def __init__(self) -> None:
        self._texts: list[str] = []
        self._tool_calls: dict[int, _ToolCallBuffer] = {}
        self._end: StreamEnd | None = None

    def feed(self, event: StreamEvent) -> None:
        if self._end is not None:
            raise ValueError("流式响应结束后收到额外事件")

        match event:
            case TextDelta(text=text):
                self._texts.append(text)

            case ToolCallDelta():
                if type(event.index) is not int or event.index < 0:
                    raise ValueError(f"无效的工具调用 index: {event.index!r}")

                buffer = self._tool_calls.get(event.index)
                if buffer is None:
                    buffer = _ToolCallBuffer()
                    self._tool_calls[event.index] = buffer
                if event.id is not None:
                    if buffer.id is not None and event.id != buffer.id:
                        raise ValueError(f"工具调用 {event.index} 的 ID 冲突")
                    buffer.id = event.id
                if event.name is not None:
                    if buffer.name is not None and event.name != buffer.name:
                        raise ValueError(f"工具调用 {event.index} 的名称冲突")
                    buffer.name = event.name
                if event.arguments is not None:
                    buffer.arguments.append(event.arguments)

            case StreamEnd():
                if (
                    not isinstance(event.finish_reason, str)
                    or not event.finish_reason.strip()
                ):
                    raise ValueError("流式响应缺少有效的 finish_reason")
                self._end = event

    def build(self) -> LLMResponse:
        if self._end is None:
            raise ValueError("流式响应读取未完成")

        text = "".join(self._texts)
        content = (TextPart(text=text),) if text.strip() else ()

        finish_reason = self._end.finish_reason

        if finish_reason not in ("stop", "tool_calls"):
            return LLMResponse(
                message=Message(
                    role="assistant",
                    content=content,
                ),
                model=self._end.model,
                usage=self._end.usage,
                finish_reason=finish_reason,
            )

        calls: list[ToolCall] = []
        seen: set[str] = set()
        for index in sorted(self._tool_calls):
            buffer = self._tool_calls[index]

            if not isinstance(buffer.id, str) or not buffer.id.strip():
                raise ValueError("工具 id 不存在或为空")
            if not isinstance(buffer.name, str) or not buffer.name.strip():
                raise ValueError("工具名称不存在或为空")
            if buffer.id in seen:
                raise ValueError(f"工具 ID 重复: {buffer.id!r}")
            arguments = "".join(buffer.arguments)
            if not arguments.strip():
                raise ValueError(f"工具调用 {index} 缺少参数")

            seen.add(buffer.id)

            calls.append(
                ToolCall(
                    id=buffer.id,
                    name=buffer.name,
                    arguments=arguments,
                )
            )

        if finish_reason == "stop" and calls:
            raise ValueError("正常结束的响应不应包含工具调用")

        if finish_reason == "tool_calls" and not calls:
            raise ValueError("工具调用终态缺少工具调用")

        if not content and not calls:
            raise ValueError("响应没有有效内容")

        return LLMResponse(
            message=Message(
                role="assistant",
                content=content,
                tool_calls=tuple(calls),
            ),
            model=self._end.model,
            usage=self._end.usage,
            finish_reason=finish_reason,
        )
