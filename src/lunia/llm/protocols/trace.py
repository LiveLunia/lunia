import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from time import perf_counter
from types import TracebackType
from uuid import uuid4

from openai import APITimeoutError
from openai.types.chat import (
    ChatCompletionFunctionToolParam,
    ChatCompletionMessageParam,
)

from lunia.llm.estimate import estimator, text_units
from lunia.llm.models import ImagePart, Message, Usage
from lunia.logging import (
    conversation,
    output_enabled,
    prompt_enabled,
    redact,
    request_scope,
    turn,
)

logger = logging.getLogger("lunia.llm.protocols.openai")


def _image_bytes(url: str) -> int:
    # 本协议生成的 data URL 使用带填充的标准 Base64。
    return (
        (len(url) - url.index(",") - 1) // 4 * 3
        - int(url.endswith("="))
        - int(url.endswith("=="))
    )


@dataclass(frozen=True, slots=True)
class InputSize:
    """统计已组装的消息正文，不含工具定义、协议包装或 Token 估算。"""

    messages: int
    text_chars: int
    text_bytes: int
    system_chars: int
    images: int
    image_bytes: int


def measure_input(payload: list[ChatCompletionMessageParam]) -> InputSize:
    texts: list[str] = []
    system_chars = images = image_bytes = 0
    for wire in payload:
        content = wire.get("content")
        if isinstance(content, str):
            texts.append(content)
            if wire["role"] == "system":
                system_chars += len(content)
        elif wire["role"] == "user" and not isinstance(wire["content"], str):
            for part in wire["content"]:
                if part["type"] == "text":
                    texts.append(part["text"])
                elif part["type"] == "image_url":
                    images += 1
                    image_bytes += _image_bytes(part["image_url"]["url"])
    return InputSize(
        len(payload),
        sum(map(len, texts)),
        sum(len(t.encode("utf-8")) for t in texts),
        system_chars,
        images,
        image_bytes,
    )


def _context(
    payload: list[ChatCompletionMessageParam],
    messages: list[Message],
    tools: list[ChatCompletionFunctionToolParam] | None,
) -> str:
    lines: list[str] = []
    for number, (wire, message) in enumerate(zip(payload, messages, strict=True), 1):
        lines.append(f"  [{number}] {wire['role']}")
        content = wire.get("content")
        if isinstance(content, str):
            lines.append(content)
        elif wire["role"] == "user" and not isinstance(wire["content"], str):
            images = iter(
                p.resource_id for p in message.content if isinstance(p, ImagePart)
            )
            for part in wire["content"]:
                if part["type"] == "text":
                    lines.append("    text: " + part["text"])
                elif part["type"] == "image_url":
                    url = part["image_url"]["url"]
                    mime = url[5 : url.find(";")]
                    size = _image_bytes(url)
                    lines.append(
                        f"    image_url: resource_id={next(images)} mime={mime} bytes={size}"
                    )
        if wire["role"] == "assistant":
            for call in wire.get("tool_calls") or ():
                if call["type"] == "function":
                    function = call["function"]
                    lines.append(
                        f"    call {call['id']} {function['name']} {function['arguments']}"
                    )
        if wire["role"] == "tool":
            lines.append(f"    tool_call_id={wire['tool_call_id']}")
    for tool in tools or ():
        definition = tool["function"]
        lines.append(
            f"  tool {definition['name']} {definition.get('description')}\n    {definition.get('parameters')}"
        )
    return "\n".join(lines)


class RequestLog:
    def __init__(self, model: str, provider: str, secret: str, stream: bool) -> None:
        self.output = output_enabled()
        self.context = prompt_enabled()
        self.started_at = datetime.now(UTC)
        self.request_context = None
        self.provider = provider
        self.secret = secret
        self.model = model
        self.model_key = (provider, model)
        self.raw_input = 0
        self.output_bytes = 0
        self.size: InputSize | None = None
        self.usage: Usage | None = None
        self.reason: str | None = None
        self.request_id = uuid4().hex[:12]
        scope = request_scope.get()
        turn_label = (
            turn.get() or f"turn_id={self.request_id} step=0 continuation=False"
        )
        step = turn_label.partition("step=")[2].partition(" ")[0]
        self.step = int(step) if step.isdecimal() else 0
        self.turn_id = turn_label.partition(" ")[0].removeprefix("turn_id=")
        self.label = redact(
            f"request_id={self.request_id} {turn_label} provider={provider} model={model} stream={stream}",
            secret,
        )
        if scope is not None:
            scope.label = self.label
            scope.secret = secret
        self.chunks: list[str] = []
        self.calls: dict[str, list[str]] = {}
        self.started = perf_counter()

    def request(
        self,
        payload: list[ChatCompletionMessageParam],
        messages: list[Message],
        tools: list[ChatCompletionFunctionToolParam] | None,
        max_tokens: int | None,
        temperature: float | None,
        reasoning_effort: str | None,
    ) -> None:
        self.size = measure_input(payload)
        extra = sum(
            len(
                json.dumps(
                    {k: v for k, v in m.items() if k in ("tool_calls", "tool_call_id")},
                    ensure_ascii=False,
                ).encode()
            )
            for m in payload
            if "tool_calls" in m or "tool_call_id" in m
        )
        self.raw_input = estimator.raw(
            self.size.messages, self.size.text_bytes + extra, self.size.images, tools
        )
        if self.context:
            options = f"messages={len(payload)} max_tokens={max_tokens} temperature={temperature} reasoning_effort={reasoning_effort}"
            self.request_context = redact(
                _context(payload, messages, tools), self.secret
            )
            self._raw("REQUEST", options, self.request_context)
        self.started = perf_counter()

    def _raw(self, kind: str, options: str, body: str) -> None:
        logger.info(
            "LLM RAW %s %s %s\n%s",
            kind,
            self.label,
            redact(options, self.secret),
            redact(body, self.secret),
            extra={"channel": "raw"},
        )

    def delta(self, text: str) -> None:
        self.output_bytes += len(str(text).encode())
        if self.output:
            self.chunks.append(str(text))

    def tool(
        self, index: int, call_id: str | None, name: str | None, arguments: str | None
    ) -> None:
        self.output_bytes += sum(
            len(s.encode()) for s in (call_id, name, arguments) if isinstance(s, str)
        )
        parts = self.calls.setdefault(str(index), [])
        if call_id:
            parts.append(f"{call_id} ")
        if name:
            parts.append(f"{name} ")
        if arguments:
            parts.append(str(arguments))

    def __enter__(self) -> RequestLog:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        elapsed = perf_counter() - self.started
        if isinstance(error, GeneratorExit):
            task = asyncio.current_task()
            status = "cancelled" if task and task.cancelling() else "interrupted"
        elif isinstance(error, asyncio.CancelledError):
            status = "cancelled"
        elif isinstance(error, (TimeoutError, APITimeoutError)):
            status = "timeout"
        elif error is not None or self.reason not in ("stop", "tool_calls"):
            status = "failed"
        else:
            status = "complete"
        result = f"status={status} finish_reason={self.reason or 'unknown'}"
        # Perceive 等消费者提前关闭流时，GeneratorExit 只是迭代结束信号。
        error_type = (
            kind.__name__ if kind is not None and status != "interrupted" else None
        )
        if error_type:
            result += f" error_type={error_type}"
        body = None
        if self.output:
            body = "".join(self.chunks)
            body += "".join(
                f"\n  call[{index}] {''.join(parts)}"
                for index, parts in self.calls.items()
            )
            self._raw("RESPONSE", result, body)
        usage = self.usage
        estimate = None
        if self.raw_input and status == "complete" and usage:
            estimator.observe(self.model_key, self.raw_input, usage.input_tokens)
        if self.raw_input and (self.output_bytes or status == "complete"):
            inp = estimator.adjust(self.model_key, self.raw_input)
            out = text_units(self.output_bytes)
            estimate = dict(input_tokens=inp, output_tokens=out, total_tokens=inp + out)
        logger.info(
            "LLM COMPLETE %s response_model=%s %s input_tokens=%s output_tokens=%s total_tokens=%s elapsed=%.3fs input_size=%s",
            self.label,
            redact(self.model, self.secret),
            redact(result, self.secret),
            usage.input_tokens if usage else "-",
            usage.output_tokens if usage else "-",
            usage.total_tokens if usage else "-",
            elapsed,
            self.size,
            extra={
                "request_detail": dict(
                    turn_id=self.turn_id,
                    request_id=self.request_id,
                    step=self.step,
                    estimate=estimate,
                    conversation=conversation.get(),
                    started_at=self.started_at.isoformat(),
                    model=self.model,
                    provider=self.provider,
                    status=status,
                    duration_ms=round(elapsed * 1000),
                    usage=asdict(usage) if usage else None,
                    finish_reason=self.reason,
                    error=error_type,
                    context=self.request_context,
                    output=redact(body, self.secret) if body is not None else None,
                )
            },
        )
