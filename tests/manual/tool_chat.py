"""终端 Tool Calling 联调，使用 TOOL_BASE_URL、TOOL_API_KEY 和 TOOL_MODEL。"""

import asyncio
import json
import os
from contextlib import AsyncExitStack
from datetime import datetime
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openai import APIStatusError, OpenAIError

from lunia.core.logging import setup_logging
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager
from lunia.llm.models import (
    LLMRequest,
    LLMResponse,
    Message,
    TextPart,
    ToolCall,
    ToolDefinition,
    parts_to_text,
)
from lunia.resources.store import ResourceStore

GET_TIME = ToolDefinition(
    name="get_time",
    description="获取指定 IANA 时区的当前本地时间。",
    parameters={
        "type": "object",
        "properties": {
            "timezone": {"type": "string", "description": "例如 Asia/Shanghai"},
        },
        "required": ["timezone"],
        "additionalProperties": False,
    },
)


def show_response(label: str, response: LLMResponse) -> None:
    text = parts_to_text(response.message.content)
    print(f"{label}文本：\n{text}" if text else f"{label}无文本。")
    for call in response.message.tool_calls:
        print(f"工具调用 id={call.id!r} name={call.name!r}")
        print(f"原始 arguments：\n{call.arguments}")
    print(f"Token 用量：{response.usage}")
    print(f"finish_reason：{response.finish_reason}")


def get_time_result(call: ToolCall) -> Message:
    if call.name != GET_TIME.name:
        raise ValueError(f"未知工具 {call.name!r}")

    raw_arguments = cast(object, call.arguments)
    if not isinstance(raw_arguments, str):
        raise ValueError(f"工具调用 id={call.id!r} 的 arguments 不是字符串")
    arguments = cast(object, json.loads(raw_arguments))
    if not isinstance(arguments, dict) or arguments.keys() != {"timezone"}:
        raise ValueError("arguments 必须是仅包含 timezone 的 JSON 对象")
    timezone = cast(object, arguments["timezone"])
    if not isinstance(timezone, str) or not timezone.strip():
        raise ValueError("timezone 必须是非空字符串")

    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"无效的 IANA 时区 {timezone!r}") from error

    result = json.dumps(
        {"timezone": timezone, "time": datetime.now(zone).isoformat(timespec="seconds")}
    )
    return Message("tool", (TextPart(result),), tool_call_id=call.id)


async def run_question(llm: LLMManager, question: str) -> None:
    messages = [Message("user", (TextPart(question),))]
    tools = (GET_TIME,)
    print("发送第一次请求。")
    first = await llm.complete(LLMRequest("tool", messages, tools=tools))
    show_response("第一次响应", first)
    calls = first.message.tool_calls

    if first.finish_reason == "length":
        print("第一次响应被截断，结束本题。")
        return
    if first.finish_reason not in {"stop", "tool_calls"}:
        print("第一次响应异常结束，结束本题。")
        return
    if not calls:
        if first.finish_reason == "tool_calls":
            print("第一次响应的 finish_reason 为 tool_calls，但未返回工具调用。")
        else:
            print("模型直接返回了文字，本题未发生工具调用。")
        return
    if first.finish_reason != "tool_calls":
        print("第一次响应包含工具调用，但 finish_reason 与之不匹配。")
        return

    ids: list[object] = [call.id for call in calls]
    if any(not isinstance(call_id, str) or not call_id.strip() for call_id in ids):
        print("工具调用缺少有效 ID，结束本题。")
        return
    if len(set(ids)) != len(ids):
        print("工具调用 ID 重复，结束本题。")
        return

    try:
        results = [get_time_result(call) for call in calls]
    except ValueError as error:
        print(f"工具调用无法执行：{error}")
        return

    messages.append(first.message)
    for result in results:
        print(
            f"回填 tool_call_id={result.tool_call_id!r}：{parts_to_text(result.content)}"
        )
    messages.extend(results)

    print("发送第二次请求。")
    final = await llm.complete(LLMRequest("tool", messages, tools=tools))
    show_response("最终响应", final)
    if final.finish_reason == "length":
        print("第二次响应被截断，结束本题。")
    elif final.message.tool_calls:
        print("第二次响应仍有工具调用，结束本题。")
    elif (
        final.finish_reason != "stop"
        or not parts_to_text(final.message.content).strip()
    ):
        print("第二次响应未正常结束并返回完整文本。")
    else:
        print("工具结果已回填，第二次响应以文本结束。")


async def main() -> None:
    base_url = os.getenv("TOOL_BASE_URL")
    api_key = os.getenv("TOOL_API_KEY")
    model_id = os.getenv("TOOL_MODEL")
    if not (base_url and api_key and model_id):
        raise SystemExit("请设置 TOOL_BASE_URL、TOOL_API_KEY 和 TOOL_MODEL。")
    try:
        _ = ZoneInfo("Etc/UTC")
    except ZoneInfoNotFoundError:
        raise SystemExit(
            "缺少 IANA 时区数据，请使用 uv run --with tzdata 运行。"
        ) from None

    setup_logging()
    async with AsyncExitStack() as cleanup:
        resources = ResourceStore()
        _ = cleanup.push_async_callback(resources.close)
        llm = LLMManager(
            providers={"tool": ProviderConfig(base_url, api_key)},
            models={"tool": ModelConfig("tool", model_id)},
            resources=resources,
        )
        _ = cleanup.push_async_callback(llm.close)

        while True:
            try:
                question = input(
                    "你（例如：请用工具查询上海现在几点。/exit 退出）："
                ).strip()
            except EOFError:
                return
            if question == "/exit":
                return
            if not question:
                continue
            try:
                await run_question(llm, question)
            except APIStatusError as error:
                print(f"API 请求失败，HTTP {error.status_code}。")
            except OpenAIError as error:
                print(f"API 请求失败，{type(error).__name__}。")
            except ValueError as error:
                print(f"请求转换或响应解析失败：{error}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n已退出。")
