import base64
import json
import logging
import re
from time import perf_counter

from openai import AsyncOpenAI
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)

from lunia.core.logging import get_logger
from lunia.llm.models import (
    ContentPart,
    FilePart,
    ImagePart,
    LLMResponse,
    Message,
    TextPart,
    ToolDefinition,
    Usage,
    to_text,
)
from lunia.resources.models import FileSource, URLSource
from lunia.resources.store import ResourceStore

logger = get_logger(__name__)


def _image_url_for_log(url: str) -> str:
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


async def to_image_url(
    part: ImagePart,
    resources: ResourceStore,
) -> str:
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


async def to_openai_messages(
    messages: list[Message],
    resources: ResourceStore,
) -> list[ChatCompletionMessageParam]:
    result: list[ChatCompletionMessageParam] = []

    for message in messages:
        match message.role:
            case "system":
                result.append(
                    ChatCompletionSystemMessageParam(
                        role="system",
                        content=to_text(message),
                    )
                )
            case "user":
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
                result.append(
                    ChatCompletionAssistantMessageParam(
                        role="assistant",
                        content=to_text(message),
                    )
                )
            case "tool":
                raise ValueError("OpenAI 纯文本请求不支持 tool 角色")

    return result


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
    ) -> LLMResponse:
        if tools:
            raise ValueError("OpenAI 纯文本请求不支持 tools")
        payload = await to_openai_messages(messages, self._resources)
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "LLM 请求 model=%s max_tokens=%s\n%s",
                model,
                max_tokens,
                json.dumps(_messages_for_log(payload), ensure_ascii=False, indent=2),
            )
        started = perf_counter()
        response = await self._client.chat.completions.create(
            model=model,
            messages=payload,
            max_tokens=max_tokens,
        )

        if not response.choices:
            raise ValueError("LLM 未返回任何候选结果")

        choice = response.choices[0]
        if (
            choice.message.tool_calls
            or choice.message.function_call is not None
            or choice.finish_reason in ("tool_calls", "function_call")
        ):
            raise ValueError("OpenAI 纯文本响应不支持工具调用")
        content = choice.message.content
        if not content or not content.strip():
            raise ValueError("LLM 未返回有效文本")

        usage = None
        if response.usage is not None:
            usage = Usage(
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
                total_tokens=response.usage.total_tokens,
            )

        logger.info(
            "LLM 请求 model=%s response_model=%s usage=%s elapsed=%.3fs",
            model,
            response.model,
            usage,
            perf_counter() - started,
        )
        logger.debug("LLM 响应\n%s", content)
        return LLMResponse(
            message=Message(
                role="assistant",
                content=(TextPart(content),),
            ),
            model=response.model,
            usage=usage,
            finish_reason=choice.finish_reason,
        )

    async def close(self) -> None:
        await self._client.close()
