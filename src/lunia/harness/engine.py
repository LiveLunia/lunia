from contextlib import aclosing
from dataclasses import replace

from lunia.llm import LLMManager
from lunia.llm.aggregator import StreamAggregator
from lunia.llm.models import LLMRequest, LLMResponse, Message, Usage
from lunia.logging import get_opt_in_debug_logger, opt_in_debug_enabled
from lunia.tools.executor import ToolExecutor

from .models import HarnessResult, StreamHandler

logger = get_opt_in_debug_logger(__name__)


def add_usage(left: Usage, right: Usage) -> Usage:
    """逐项累加两次模型调用的 token 用量。"""
    return Usage(
        input_tokens=left.input_tokens + right.input_tokens,
        output_tokens=left.output_tokens + right.output_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
    )


class HarnessEngine:
    """无状态的单轮模型与工具循环引擎，统一承接 complete 与 stream 双路径。

    只负责单轮内的多步推理、按序工具执行、结果回填与 Usage 累计，不持有会话状态，
    也不负责历史提交或持久化。
    """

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
        """执行单步模型请求，将 complete 与 stream 双路径收敛为统一的 LLMResponse。"""

        if not stream:
            return await self._llm.complete(request)

        aggregator = StreamAggregator()
        events = self._llm.stream(request)

        # 用 aclosing 包裹流生成器：一旦聚合校验报错、on_event 抛异常或协程被取消，
        # 立即触发下游 aclose() 关闭底层 SSE 连接，避免悬空连接泄漏。
        async with aclosing(events):
            async for event in events:
                aggregator.feed(event)

                if on_event is not None:
                    await on_event(event)

        response = aggregator.build()
        if opt_in_debug_enabled():
            logger.debug("LLM 流式响应 %r", response)
        return response

    async def run(
        self,
        request: LLMRequest,
        *,
        stream: bool = False,
        on_event: StreamHandler | None = None,
    ) -> HarnessResult:
        """执行单轮模型与工具调用循环，直到正常产出 stop 终态。

        - 在独立工作列表上推进，不原地修改调用方传入的 request.messages。
        - 本轮授权工具白名单直接取自可信调用方传入的 request.tools。
        - 任意一步缺失 Usage 时整轮累计 usage 降级为 None，避免用 0 补齐造成失真。
        - 外部取消、异常终态、回调异常或超出 max_steps 会中断循环并向上传播；
          中断前已执行工具产生的外部副作用不会自动回滚。
        """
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
            # 只要任意一步服务端未返回 usage，整轮累计值即降级为 None，不伪造部分总计。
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
                # 已达最后一步时直接报错并跳过该批工具，避免产生无法回填给模型的外部副作用。
                if step + 1 >= self._max_steps:
                    raise RuntimeError("Harness 达到最大执行步数")
                messages.append(message)
                generated.append(message)
                # 按模型发出顺序逐个执行工具；单个工具业务错误由执行器转为 tool 消息回填。
                for call in response.message.tool_calls:
                    result = await self._executor.execute(call, allowed_tools)
                    messages.append(result)
                    generated.append(result)

        raise RuntimeError("Harness 达到最大执行步数")
