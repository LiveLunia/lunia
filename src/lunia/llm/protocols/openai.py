import base64
import json
import logging
import re
from collections.abc import AsyncGenerator
from time import perf_counter
from typing import cast

from openai import AsyncOpenAI, omit
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionFunctionToolParam,
    ChatCompletionMessage,
    ChatCompletionMessageFunctionToolCallParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionToolMessageParam,
    ChatCompletionUserMessageParam,
)
from openai.types.shared import ReasoningEffort

from lunia.core.logging import get_opt_in_debug_logger
from lunia.llm.models import (
    ContentPart,
    FilePart,
    ImagePart,
    LLMResponse,
    Message,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallDelta,
    ToolDefinition,
    Usage,
    parts_to_text,
    to_text,
)
from lunia.resources.models import FileSource, URLSource
from lunia.resources.store import ResourceStore

logger = get_opt_in_debug_logger(__name__)


def _image_url_for_log(url: str) -> str:
    """截断调试日志中超长的 Base64 Data URL，避免完整图片载荷刷屏。"""
    if url[:5].lower() != "data:":
        return url
    separator = url.find(",")
    if separator == -1 or not url[:separator].lower().endswith(";base64"):
        return url

    encoded_start = separator + 1
    encoded_length = len(url) - encoded_start
    if encoded_length <= 64:
        return url
    return f"{url[: encoded_start + 64]}… [已截断，原始 Base64 长度={encoded_length}]"


def _messages_for_log(
    payload: list[ChatCompletionMessageParam],
) -> list[ChatCompletionMessageParam]:
    """生成仅用于调试日志的消息副本，对其中的图片 Data URL 做截断脱敏。"""
    preview: list[ChatCompletionMessageParam] = []
    for message in payload:
        if message["role"] == "user" and not isinstance(message["content"], str):
            parts: list[ChatCompletionContentPartParam] = []
            for part in message["content"]:
                if part["type"] == "image_url":
                    image_url = part["image_url"].copy()
                    image_url["url"] = _image_url_for_log(image_url["url"])
                    part = part.copy()
                    part["image_url"] = image_url
                parts.append(part)
            message = message.copy()
            message["content"] = parts
        preview.append(message)
    return preview


def _log_request(
    model: str,
    max_tokens: int | None,
    payload: list[ChatCompletionMessageParam],
    tools: list[ChatCompletionFunctionToolParam] | None,
    *,
    stream: bool = False,
) -> None:
    """在开启 LUNIA_DEBUG=1 时记录脱敏后的完整请求体，不记录 API Key 与鉴权头。"""
    if not logger.isEnabledFor(logging.DEBUG):
        return

    preview: dict[str, object] = {"messages": _messages_for_log(payload)}
    if tools is not None:
        preview["tools"] = tools
    if stream:
        preview["stream"] = True
        preview["stream_options"] = {"include_usage": True}
    logger.debug(
        "LLM 请求 model=%s max_tokens=%s\n%s",
        model,
        max_tokens,
        json.dumps(preview, ensure_ascii=False, indent=2),
    )


async def to_image_url(
    part: ImagePart,
    resources: ResourceStore,
) -> str:
    """将 ImagePart 解析为协议可用的图片 URL 或 Base64 Data URL。

    URLSource 直接透传远程地址而不触发本地下载；FileSource / BytesSource
    需具备合法 image/* MIME 类型，按需读取后编码为 data URL。
    """
    resource_id = part.resource_id
    resource = resources.get(resource_id)
    if logger.isEnabledFor(logging.DEBUG):
        location = None
        match resource.source:
            case URLSource(url=url):
                location = _image_url_for_log(url)
            case FileSource(path=path):
                location = str(path)
        logger.debug(
            "LLM 图片 resource_id=%s source=%s location=%r mime_type=%r",
            resource_id,
            type(resource.source).__name__,
            location,
            resource.mime_type,
        )
    match resource.source:
        case URLSource(url=url):
            return url

    mime_type = resource.mime_type
    if (
        mime_type is None
        or re.fullmatch(
            r"image/[a-z0-9][a-z0-9!#$&^_.+-]*",
            mime_type.partition(";")[0].rstrip(),
            flags=re.IGNORECASE | re.ASCII,
        )
        is None
    ):
        raise ValueError("Resource has no valid image MIME type")
    data = await resources.read(resource_id)
    encoded = base64.b64encode(data).decode("ascii")

    return f"data:{mime_type};base64,{encoded}"


async def to_openai_parts(
    content: tuple[ContentPart, ...],
    resources: ResourceStore,
) -> list[ChatCompletionContentPartParam]:
    result: list[ChatCompletionContentPartParam] = []

    for part in content:
        match part:
            case TextPart(text=text):
                result.append(
                    ChatCompletionContentPartTextParam(
                        type="text",
                        text=text,
                    )
                )
            case ImagePart():
                url = await to_image_url(part, resources)
                result.append(
                    ChatCompletionContentPartImageParam(
                        type="image_url",
                        image_url={"url": url},
                    )
                )
            case FilePart():
                raise NotImplementedError("OpenAI file input is not supported yet")

    return result


def to_openai_tools(
    tools: tuple[ToolDefinition, ...],
) -> list[ChatCompletionFunctionToolParam]:
    result: list[ChatCompletionFunctionToolParam] = []

    for tool in tools:
        result.append(
            ChatCompletionFunctionToolParam(
                type="function",
                function={
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            )
        )

    return result


def _record_tool_call_id(call_id: object, seen: set[str]) -> str:
    if not isinstance(call_id, str) or not call_id.strip():
        raise ValueError("ToolCall ID 必须为非空、非纯空白字符串")
    if call_id in seen:
        raise ValueError(f"同批 ToolCall ID 重复: {call_id!r}")
    seen.add(call_id)
    return call_id


def to_openai_tool_calls(
    calls: tuple[ToolCall, ...],
) -> list[ChatCompletionMessageFunctionToolCallParam]:
    result: list[ChatCompletionMessageFunctionToolCallParam] = []
    seen: set[str] = set()

    for call in calls:
        result.append(
            ChatCompletionMessageFunctionToolCallParam(
                id=_record_tool_call_id(call.id, seen),
                type="function",
                function={
                    "name": call.name,
                    "arguments": call.arguments,
                },
            )
        )

    return result


async def to_openai_messages(
    messages: list[Message],
    resources: ResourceStore,
) -> list[ChatCompletionMessageParam]:
    """将统一消息列表转换为 Chat Completions 载荷，并校验工具调用配对顺序。

    遇到含 tool_calls 的 assistant 消息后，后续必须紧跟同批全部 tool_call_id
    的 tool 结果（允许同批乱序，但禁止缺失、重复、未知 ID 或中途插入其他角色）。
    """
    result: list[ChatCompletionMessageParam] = []
    # 记录当前待回填的同批 tool_call_id；全部消除前禁止出现非 tool 消息。
    pending_tool_ids: set[str] = set()

    for message in messages:
        if pending_tool_ids and message.role != "tool":
            raise ValueError(f"工具结果尚未齐全，不能插入 {message.role} 消息")

        match message.role:
            case "system":
                result.append(
                    ChatCompletionSystemMessageParam(
                        role="system",
                        content=to_text(message),
                    )
                )
            case "user":
                # 纯文本 user 消息降级为字符串载荷，兼容不支持数组 content 的端点。
                if all(isinstance(part, TextPart) for part in message.content):
                    content = to_text(message)
                else:
                    if message.tool_calls or message.tool_call_id is not None:
                        raise ValueError("OpenAI 请求不支持工具调用")
                    content = await to_openai_parts(message.content, resources)
                result.append(
                    ChatCompletionUserMessageParam(
                        role="user",
                        content=content,
                    )
                )
            case "assistant":
                if message.tool_call_id is not None:
                    raise ValueError("assistant 携带非法字段")

                calls = message.tool_calls
                content = parts_to_text(message.content)

                assistant = ChatCompletionAssistantMessageParam(
                    role="assistant",
                    content=content if content else None,
                )

                if calls:
                    tool_calls = to_openai_tool_calls(calls)
                    assistant["tool_calls"] = tool_calls
                    pending_tool_ids = {call["id"] for call in tool_calls}

                if not content.strip() and not calls:
                    raise ValueError("assistant 消息没有有效内容")

                result.append(assistant)

            case "tool":
                tool_call_id = message.tool_call_id
                if not isinstance(tool_call_id, str) or not tool_call_id.strip():
                    raise ValueError("tool 未携带有效字段")
                if message.tool_calls:
                    raise ValueError("tool 携带非法字段")
                if tool_call_id not in pending_tool_ids:
                    raise ValueError(
                        f"tool_call_id={tool_call_id!r} 没有对应的待回填调用"
                    )
                pending_tool_ids.remove(tool_call_id)

                result.append(
                    ChatCompletionToolMessageParam(
                        role="tool",
                        tool_call_id=tool_call_id,
                        content=parts_to_text(message.content),
                    )
                )

    if pending_tool_ids:
        raise ValueError(f"缺少工具结果: {sorted(pending_tool_ids)!r}")

    return result


def from_openai_message(
    message: ChatCompletionMessage,
    *,
    finish_reason: str | None = None,
) -> Message:
    """将非流式协议消息转换为统一 Message，严格校验终态与工具调用一致性。"""
    if finish_reason == "function_call":
        raise ValueError("不支持旧版工具调用协议")
    if message.function_call is not None:
        raise ValueError("拒绝旧版工具协议")

    content = (
        (TextPart(text=message.content),)
        if message.content and message.content.strip()
        else ()
    )
    if finish_reason is not None and finish_reason not in {"stop", "tool_calls"}:
        # 异常终态的工具字段可能不完整，仅保留文本。原始字段由 DEBUG 记录。
        return Message("assistant", content)

    if finish_reason == "stop" and message.tool_calls:
        raise ValueError("finish_reason 为 stop，但响应包含工具调用")
    if finish_reason == "tool_calls" and not message.tool_calls:
        raise ValueError("finish_reason 为 tool_calls，但响应未返回工具调用")

    calls: list[ToolCall] = []
    seen: set[str] = set()
    for call in message.tool_calls or []:
        if call.type != "function":
            raise ValueError("携带非法字段")
        calls.append(
            ToolCall(
                id=_record_tool_call_id(call.id, seen),
                name=call.function.name,
                arguments=call.function.arguments,
            )
        )

    if not calls and not content:
        raise ValueError("response 没有有效内容")

    return Message(
        role="assistant",
        content=tuple(content),
        tool_calls=tuple(calls),
    )


class OpenAICompatibleClient:
    """OpenAI Chat Completions 兼容协议客户端。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        resources: ResourceStore,
    ) -> None:
        self._client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=30.0,
            max_retries=1,
        )
        self._resources = resources

    async def complete(
        self,
        model: str,
        messages: list[Message],
        max_tokens: int | None = None,
        tools: tuple[ToolDefinition, ...] = (),
        *,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
    ) -> LLMResponse:
        """发起非流式 Chat Completions 请求并校验返回终态、消息与用量。

        可选生成参数为 None 时通过 SDK `omit` 省略，沿用远端默认值。
        """
        payload = await to_openai_messages(messages, self._resources)
        tool_payload = to_openai_tools(tools) if tools else None
        _log_request(model, max_tokens, payload, tool_payload)
        started = perf_counter()
        response = await self._client.chat.completions.create(
            model=model,
            messages=payload,
            max_tokens=max_tokens if max_tokens is not None else omit,
            temperature=temperature if temperature is not None else omit,
            reasoning_effort=cast(ReasoningEffort, reasoning_effort)
            if reasoning_effort is not None
            else omit,
            tools=tool_payload if tool_payload is not None else omit,
        )
        elapsed = perf_counter() - started

        if not response.choices:
            logger.debug("LLM 响应 response_model=%s choices=[]", response.model)
            raise ValueError("LLM 未返回任何候选结果")

        choice = response.choices[0]
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "LLM 响应 response_model=%s finish_reason=%s\n%s",
                response.model,
                choice.finish_reason,
                json.dumps(
                    choice.message.model_dump(
                        include={"role", "content", "tool_calls", "function_call"},
                        exclude_unset=True,
                        warnings=False,
                    ),
                    ensure_ascii=False,
                    indent=2,
                ),
            )
        finish_reason = choice.finish_reason
        if not isinstance(finish_reason, str) or not finish_reason.strip():
            raise ValueError("LLM 未返回有效的 finish_reason")
        message = from_openai_message(choice.message, finish_reason=finish_reason)

        usage = None
        if response.usage is not None:
            usage = Usage(
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
                total_tokens=response.usage.total_tokens,
            )

        logger.info(
            "LLM 请求 model=%s response_model=%s usage=%s elapsed=%.3fs finish_reason=%s",
            model,
            response.model,
            usage,
            elapsed,
            finish_reason,
        )
        return LLMResponse(
            message=message,
            model=response.model,
            usage=usage,
            finish_reason=finish_reason,
        )

    async def stream(
        self,
        model: str,
        messages: list[Message],
        max_tokens: int | None = None,
        tools: tuple[ToolDefinition, ...] = (),
        *,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
    ) -> AsyncGenerator[StreamEvent]:
        """发起流式 Chat Completions 请求，持续产出标准化 StreamEvent。

        仅在收到合法 finish_reason 且底层 SSE 流完整结束后产出唯一的 StreamEnd；
        提前关闭、校验报错、网络异常或协程取消都会通过 async with stream 立即释放连接。
        可选生成参数为 None 时同样通过 `omit` 省略。
        """

        payload = await to_openai_messages(messages, self._resources)
        tool_payload = to_openai_tools(tools) if tools else None
        _log_request(model, max_tokens, payload, tool_payload, stream=True)

        started = perf_counter()
        stream = await self._client.chat.completions.create(
            model=model,
            messages=payload,
            max_tokens=max_tokens if max_tokens is not None else omit,
            temperature=temperature if temperature is not None else omit,
            reasoning_effort=cast(ReasoningEffort, reasoning_effort)
            if reasoning_effort is not None
            else omit,
            tools=tool_payload if tool_payload is not None else omit,
            stream=True,
            stream_options={"include_usage": True},
        )

        response_model = model
        finish_reason: str | None = None
        usage: Usage | None = None
        # 绑定底层 SDK 流的生命周期，确保上层 aclose() 或取消时立即关闭 HTTP 连接。
        async with stream:
            async for chunk in stream:
                response_model = chunk.model or response_model

                if chunk.usage is not None:
                    usage = Usage(
                        input_tokens=chunk.usage.prompt_tokens,
                        output_tokens=chunk.usage.completion_tokens,
                        total_tokens=chunk.usage.total_tokens,
                    )

                if not chunk.choices:
                    continue

                choice = chunk.choices[0]
                delta = choice.delta
                reason = choice.finish_reason

                if reason == "function_call" or (
                    delta is not None and delta.function_call is not None
                ):
                    raise ValueError("不支持旧版工具调用协议")

                # 兼容 OpenAI 尾部 usage 分块：收到 finish_reason 后继续读完尾部 chunk，
                # 但禁止再次出现 finish_reason 或新的内容/工具增量。
                if finish_reason is not None:
                    if reason is not None:
                        raise ValueError("流式响应重复返回 finish_reason")
                    if delta is not None and (delta.content or delta.tool_calls):
                        raise ValueError("流式响应结束后收到额外增量")
                    continue

                if reason is not None:
                    if not isinstance(reason, str) or not reason.strip():
                        raise ValueError("流式响应缺少有效的 finish_reason")
                    finish_reason = reason

                if delta is None:
                    continue

                if delta.content:
                    yield TextDelta(text=delta.content)

                for call in delta.tool_calls or []:
                    if call.type not in ("function", None):
                        raise ValueError(f"不支持的工具类型: {call.type!r}")
                    function = call.function
                    name = function.name if function is not None else None
                    arguments = function.arguments if function is not None else None

                    yield ToolCallDelta(
                        index=call.index,
                        id=call.id,
                        name=name,
                        arguments=arguments,
                    )

        if finish_reason is None:
            raise ValueError("流式响应缺少有效的 finish_reason")

        logger.info(
            "LLM 流式请求 model=%s response_model=%s finish_reason=%s usage=%s elapsed=%.3fs",
            model,
            response_model,
            finish_reason,
            usage,
            perf_counter() - started,
        )
        yield StreamEnd(
            model=response_model,
            finish_reason=finish_reason,
            usage=usage,
        )

    async def close(self) -> None:
        await self._client.close()
