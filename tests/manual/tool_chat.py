"""终端 Harness 工具循环联调，使用 TOOL_BASE_URL、TOOL_API_KEY 和 TOOL_MODEL。"""

import asyncio
import json
import os
from contextlib import AsyncExitStack
from datetime import datetime
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openai import APIStatusError, OpenAIError

from lunia.core.logging import setup_logging
from lunia.harness import (
    ConvService,
    HarnessEngine,
    HarnessResult,
    SessionKey,
    SessionStore,
)
from lunia.harness.models import PromptInjection
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager
from lunia.llm.models import (
    Message,
    TextPart,
    ToolDefinition,
    parts_to_text,
    to_text,
)
from lunia.resources.store import ResourceStore
from lunia.tools.executor import ToolExecutor
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry

GET_TIME = ToolDefinition(
    name="get_time",
    description="获取指定 IANA 时区的当前本地时间。",
    parameters={
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "minLength": 1,
                "description": "例如 Asia/Shanghai",
            },
        },
        "required": ["timezone"],
        "additionalProperties": False,
    },
)


async def get_time(arguments: dict[str, object]) -> str:
    timezone = cast(str, arguments["timezone"])
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return "无效的 IANA 时区，请使用 Asia/Shanghai 这类时区名称。"

    return json.dumps(
        {"timezone": timezone, "time": datetime.now(zone).isoformat(timespec="seconds")}
    )


def show_result(result: HarnessResult) -> None:
    for message in result.messages:
        for call in message.tool_calls:
            print(f"工具调用 id={call.id!r} name={call.name!r}")
            print(f"原始 arguments：\n{call.arguments}")
        if message.role == "tool":
            print(
                f"回填 tool_call_id={message.tool_call_id!r}：{parts_to_text(message.content)}"
            )
    print(f"最终响应：{to_text(result.response.message)}")
    print(f"完成原因：{result.response.finish_reason}")
    print(f"本轮累计 Usage：{result.usage}")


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
        registry = ToolRegistry()
        registry.register(Tool(GET_TIME, get_time))
        tools = registry.definitions()
        store = SessionStore()
        harness = ConvService(
            engine=HarnessEngine(llm, ToolExecutor(registry)),
            store=store,
            max_turns=10,
        )
        injections = (
            PromptInjection("当用户询问某地当前时间时，使用 get_time 工具查询。"),
        )
        key = SessionKey("terminal", "private", "tool")
        session = store.get_or_create(key)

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
                result = await harness.chat(
                    key,
                    Message("user", (TextPart(question),)),
                    injections=injections,
                    model="tool",
                    tools=tools,
                )
            except APIStatusError as error:
                print(f"API 请求失败，HTTP {error.status_code}。")
            except OpenAIError as error:
                print(f"API 请求失败，{type(error).__name__}。")
            except (ValueError, RuntimeError) as error:
                print(f"本轮执行失败：{error}")
            else:
                show_result(result)
                roles = " → ".join(
                    message.role for message in session.turns[-1].messages
                )
                print(f"本轮消息顺序：{roles}")
            print(f"Session Turn 数：{len(session.turns)}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n已退出。")
