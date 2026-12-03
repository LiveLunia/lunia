from contextlib import aclosing
from dataclasses import replace

from lunia.core.logging import get_opt_in_debug_logger
from lunia.llm import LLMManager
from lunia.llm.aggregator import StreamAggregator
from lunia.llm.models import LLMRequest, LLMResponse, Message, Usage
from lunia.tools.executor import ToolExecutor

from .models import HarnessResult, StreamHandler

logger = get_opt_in_debug_logger(__name__)


def add_usage(left: Usage, right: Usage) -> Usage:
    return Usage(
        input_tokens=left.input_tokens + right.input_tokens,
        output_tokens=left.output_tokens + right.output_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
    )


class HarnessEngine:
    def __init__(
        self,
        llm: LLMManager,
        executor: ToolExecutor,
        max_steps: int = 8,
    ) -> None:
        if (
            isinstance(max_steps, bool)
            or not isinstance(max_steps, int)
            or max_steps <= 0
        ):
            raise ValueError("max_steps must be a positive integer")
        self._llm = llm
        self._executor = executor
        self._max_steps = max_steps

    async def _invoke(
        self,
        request: LLMRequest,
        stream: bool,
        on_event: StreamHandler | None = None,
    ) -> LLMResponse:
        """执行一次模型请求，统一返回完整响应。"""

        if not stream:
            return await self._llm.complete(request)

        aggregator = StreamAggregator()
        events = self._llm.stream(request)

        async with aclosing(events):
            async for event in events:
                aggregator.feed(event)

                if on_event is not None:
                    await on_event(event)

        response = aggregator.build()
        logger.debug("LLM 流式响应 %r", response)
        return response

    async def run(
        self,
        request: LLMRequest,
        *,
        stream: bool = False,
        on_event: StreamHandler | None = None,
    ) -> HarnessResult:
        messages = list(request.messages)
        generated: list[Message] = []
        allowed_tools = frozenset(tool.name for tool in request.tools)

        usage: Usage | None = Usage(
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
        )

        for step in range(self._max_steps):
            current_request = replace(
                request,
                messages=messages,
            )
            response = await self._invoke(
                current_request,
                stream=stream,
                on_event=on_event,
            )
            if usage is not None and response.usage is not None:
                usage = add_usage(usage, response.usage)
            else:
                usage = None

            message = response.message

            if response.finish_reason not in ("stop", "tool_calls"):
                raise ValueError(f"LLM 请求异常结束: {response.finish_reason!r}")

            if response.finish_reason == "stop":
                generated.append(message)
                return HarnessResult(
                    response=response,
                    messages=tuple(generated),
                    usage=usage,
                )

            if response.finish_reason == "tool_calls":
                if step + 1 >= self._max_steps:
                    raise RuntimeError("Harness 达到最大执行步数")
                messages.append(message)
                generated.append(message)
                for call in response.message.tool_calls:
                    result = await self._executor.execute(call, allowed_tools)
                    messages.append(result)
                    generated.append(result)

        raise RuntimeError("Harness 达到最大执行步数")
