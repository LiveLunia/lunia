import asyncio
import re
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from referencing.exceptions import Unresolvable

from lunia.llm.models import Message, TextPart, ToolCall, ToolDefinition
from lunia.tools.executor import ToolExecutor
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry

LOGGER = "lunia.tools.executor"
ALLOWED = frozenset({"lookup"})
CALL = ToolCall("original-call-id", "lookup", '{"value": "私有参数"}')


@pytest.fixture
def handler() -> AsyncMock:
    return AsyncMock(return_value="工具结果")


@pytest.fixture
def registry(handler: AsyncMock) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        Tool(
            ToolDefinition(
                "lookup",
                "工具定义",
                {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                    "additionalProperties": False,
                },
            ),
            handler,
        )
    )
    return registry


def assert_result(response: Message, expected: str) -> None:
    assert response == Message("tool", (TextPart(expected),), tool_call_id=CALL.id)


def assert_log(caplog: pytest.LogCaptureFixture, status: str) -> str:
    (entry,) = [
        record.getMessage() for record in caplog.records if record.name == LOGGER
    ]
    assert f"name={CALL.name!r}" in entry
    assert f"call_id={CALL.id!r}" in entry
    assert f"status={status}" in entry
    assert re.search(r"elapsed=\d+\.\d+s", entry)
    return entry


@pytest.mark.parametrize(
    "timeout", [0, -1, True, False, float("nan"), float("inf"), -float("inf"), 10**400]
)
def test_executor_rejects_invalid_timeout(
    registry: ToolRegistry, timeout: float
) -> None:
    with pytest.raises(ValueError, match="超时"):
        ToolExecutor(registry, timeout=timeout)


def test_executor_returns_string_and_logs_summary(
    registry: ToolRegistry, handler: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger=LOGGER)
    result = asyncio.run(ToolExecutor(registry).execute(CALL, ALLOWED))

    assert_result(result, "工具结果")
    handler.assert_awaited_once_with({"value": "私有参数"})
    log = assert_log(caplog, "success")
    assert all(secret not in log for secret in ("私有参数", "工具结果", "工具定义"))


def test_executor_checks_authorization_before_lookup(
    registry: ToolRegistry,
    handler: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lookup = Mock(wraps=registry.get)
    monkeypatch.setattr(registry, "get", lookup)

    result = asyncio.run(ToolExecutor(registry).execute(CALL, frozenset()))

    assert_result(result, "工具未授权")
    assert_log(caplog, "unauthorized")
    lookup.assert_not_called()
    handler.assert_not_called()


def test_executor_reports_allowed_but_unregistered_tool(
    caplog: pytest.LogCaptureFixture,
) -> None:
    result = asyncio.run(ToolExecutor(ToolRegistry()).execute(CALL, ALLOWED))

    assert_result(result, "工具不存在")
    assert_log(caplog, "not_registered")


@pytest.mark.parametrize(
    ("arguments", "expected", "status"),
    [
        ('{"value":', "非法的参数解析", "invalid_json"),
        ('{"value": NaN}', "非法的参数解析", "invalid_json"),
        ('{"value": {"nested": [Infinity]}}', "非法的参数解析", "invalid_json"),
        ('{"value": -Infinity}', "非法的参数解析", "invalid_json"),
        ('{"value": 1e999}', "非法的参数解析", "invalid_json"),
        (None, "非法的参数解析", "invalid_json"),
        ('["私有参数"]', "非法的参数类型", "invalid_argument_type"),
        ("null", "非法的参数类型", "invalid_argument_type"),
        (
            "{}",
            "参数校验失败，字段 $，规则 required，必填字段 ['value']",
            "schema_rejected",
        ),
        (
            '{"value": ["私有参数"]}',
            "参数校验失败，字段 $.value，规则 type，期望类型 string",
            "schema_rejected",
        ),
    ],
    ids=[
        "bad-json",
        "nan",
        "nested-infinity",
        "negative-infinity",
        "float-overflow",
        "missing-json-string",
        "array",
        "null",
        "required-key",
        "invalid-value",
    ],
)
def test_executor_rejects_arguments_before_calling_handler(
    registry: ToolRegistry,
    handler: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    arguments: object,
    expected: str,
    status: str,
) -> None:
    call = ToolCall(CALL.id, CALL.name, cast(str, arguments))
    result = asyncio.run(ToolExecutor(registry).execute(call, ALLOWED))

    assert_result(result, expected)
    assert "私有参数" not in assert_log(caplog, status)
    handler.assert_not_called()


def test_executor_propagates_internal_schema_reference_error(
    handler: AsyncMock,
) -> None:
    registry = ToolRegistry()
    registry.register(
        Tool(ToolDefinition(CALL.name, "", {"$ref": "#/$defs/missing"}), handler)
    )

    with pytest.raises(Unresolvable, match="missing"):
        asyncio.run(ToolExecutor(registry).execute(CALL, ALLOWED))

    handler.assert_not_called()


@pytest.mark.parametrize("error_type", [RuntimeError, TimeoutError])
def test_executor_reports_handler_errors_without_exception_message(
    registry: ToolRegistry,
    handler: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    error_type: type[Exception],
) -> None:
    handler.side_effect = error_type("敏感异常详情")
    result = asyncio.run(ToolExecutor(registry).execute(CALL, ALLOWED))

    assert_result(result, "工具执行失败")
    log = assert_log(caplog, "handler_error")
    assert f"error_type={error_type.__name__}" in log
    assert "敏感异常详情" not in log


def test_executor_rejects_non_string_handler_result(
    registry: ToolRegistry, handler: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    handler.return_value = {"private": "敏感返回值"}
    result = asyncio.run(ToolExecutor(registry).execute(CALL, ALLOWED))

    assert_result(result, "工具执行失败")
    assert "敏感返回值" not in assert_log(caplog, "invalid_result")


@pytest.mark.parametrize("handle_timeout", [False, True], ids=["cancelled", "handled"])
def test_executor_reports_expired_deadline_without_assuming_side_effects(
    registry: ToolRegistry,
    handler: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    handle_timeout: bool,
) -> None:
    async def scenario() -> Message:
        entered = asyncio.Event()

        async def slow_handler(_arguments: dict[str, object]) -> str:
            entered.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                if handle_timeout:
                    return "Handler 已处理取消"
                raise
            raise AssertionError("测试 Future 不应完成")

        handler.side_effect = slow_handler
        result = await ToolExecutor(registry, timeout=0.01).execute(CALL, ALLOWED)
        assert entered.is_set()
        return result

    assert_result(asyncio.run(scenario()), "工具执行超时，外部操作状态未知")
    assert_log(caplog, "timeout")


def test_executor_propagates_external_task_cancellation(
    registry: ToolRegistry, handler: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger=LOGGER)

    async def scenario() -> None:
        entered, finished = asyncio.Event(), asyncio.Event()

        async def slow_handler(_arguments: dict[str, object]) -> str:
            entered.set()
            try:
                return await asyncio.Future()
            finally:
                finished.set()

        handler.side_effect = slow_handler
        task = asyncio.create_task(ToolExecutor(registry).execute(CALL, ALLOWED))
        async with asyncio.timeout(2):
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert finished.is_set()

    asyncio.run(scenario())
    assert_log(caplog, "cancelled")
