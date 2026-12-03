import asyncio
import json
import logging
from math import isfinite
from sys import float_info
from time import perf_counter

from jsonschema import Draft202012Validator, ValidationError

from lunia.core.logging import get_logger
from lunia.llm.models import Message, TextPart, ToolCall

from .registry import ToolRegistry

logger = get_logger(__name__)


def _parse_finite_float(value: str) -> float:
    """拒绝 NaN、Infinity 及溢出为无穷大的 JSON 数值字面量。"""
    number = float(value)
    if not isfinite(number):
        raise ValueError("JSON 参数包含非有限数值")
    return number


def make_tool_result(call: ToolCall, text: str) -> Message:
    """构造与原 ToolCall.id 精确配对的 tool 回填消息。"""
    return Message(
        role="tool",
        content=(TextPart(text),),
        tool_call_id=call.id,
    )


class ToolExecutor:
    """受控执行单个工具调用，收口授权检查、参数校验、超时保护与脱敏错误回填。"""

    def __init__(
        self,
        registry: ToolRegistry,
        timeout: float = 30.0,
    ) -> None:
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not 0 < timeout <= float_info.max
        ):
            raise ValueError("工具超时必须是有限的正数")
        self._registry = registry
        self._timeout = float(timeout)

    async def execute(
        self,
        call: ToolCall,
        allowed_tools: frozenset[str],
    ) -> Message:
        """按授权白名单校验并执行工具，返回可安全回填给模型的 tool 消息。

        授权不足、工具缺失、参数非法、Handler 异常或超时均转为脱敏提示文本返回，
        避免泄露内部细节；外部任务取消（CancelledError）以及 Schema 内部引用错误
        会原样向上传播。
        """
        started = perf_counter()

        def log(status: str, level: int = logging.WARNING, detail: str = "") -> None:
            logger.log(
                level,
                "工具执行 name=%r call_id=%r status=%s elapsed=%.3fs%s",
                call.name,
                call.id,
                status,
                perf_counter() - started,
                detail,
            )

        # 先校验授权再查注册表，避免向未授权调用暴露未开放工具的存在性。
        if call.name not in allowed_tools:
            log("unauthorized")
            return make_tool_result(call, "工具未授权")

        try:
            tool = self._registry.get(call.name)
        except KeyError:
            log("not_registered")
            return make_tool_result(call, "工具不存在")

        try:
            arguments = json.loads(
                call.arguments,
                parse_constant=_parse_finite_float,
                parse_float=_parse_finite_float,
            )
        except (ValueError, TypeError, RecursionError):
            log("invalid_json")
            return make_tool_result(call, "非法的参数解析")

        if not isinstance(arguments, dict):
            log("invalid_argument_type")
            return make_tool_result(call, "非法的参数类型")

        try:
            Draft202012Validator(tool.definition.parameters).validate(arguments)
        except ValidationError as exc:
            log("schema_rejected")
            hint = f"参数校验失败，字段 {exc.json_path}，规则 {exc.validator}"
            if exc.validator == "required":
                hint += f"，必填字段 {exc.validator_value}"
            elif exc.validator == "type":
                hint += f"，期望类型 {exc.validator_value}"
            return make_tool_result(call, hint)

        deadline = asyncio.timeout(self._timeout)
        try:
            async with deadline:
                result = await tool.handler(arguments)
        except asyncio.CancelledError:
            # 仅外部取消会绕过 timeout 管理器命中此处，必须继续向上传播。
            log("cancelled", logging.INFO)
            raise
        except Exception as exc:
            # Handler 内部可能自行抛出 TimeoutError，需区分内部异常与执行器超时。
            if not deadline.expired():
                log("handler_error", logging.ERROR, f" error_type={type(exc).__name__}")
                return make_tool_result(call, "工具执行失败")
            result = None

        # 即使 Handler 吞掉取消并返回值，超时已发生时仍按未知外部状态处理，防止盲目重试。
        if deadline.expired():
            log("timeout")
            return make_tool_result(call, "工具执行超时，外部操作状态未知")
        if not isinstance(result, str):
            log("invalid_result", logging.ERROR)
            return make_tool_result(call, "工具执行失败")

        log("success", logging.INFO)
        return make_tool_result(call, result)
