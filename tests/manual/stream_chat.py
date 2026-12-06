"""PowerShell 联调 Streaming。Provider 需支持流式工具调用。
本轮累计 Usage 取决于 Provider 是否返回各次请求的用量。

启动方式
    $env:STREAM_BASE_URL = 'https://你的服务地址/v1'
    $env:STREAM_API_KEY = '你的 API Key'
    $env:STREAM_MODEL = '你的模型 ID'
    uv run --with tzdata python -m tests.manual.stream_chat
"""

import argparse
import asyncio
import os
from contextlib import ExitStack
from time import perf_counter
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openai import APIStatusError, OpenAIError

from lunia.core.logging import setup_logging
from lunia.harness import ConvService, HarnessEngine, SessionKey, SessionStore
from lunia.harness.models import PromptInjection
from lunia.llm import LLMManager, ModelConfig, ProviderConfig, StreamEnd, StreamEvent
from lunia.llm.models import Message, TextDelta, TextPart, ToolDefinition
from lunia.resources.store import ResourceStore
from lunia.tools.executor import ToolExecutor
from lunia.tools.models import Tool
from lunia.tools.registry import ToolRegistry

from .tool_chat import GET_TIME, get_time


async def show_get_time(arguments: dict[str, object]) -> str:
    print(f"[调用 get_time] {arguments['timezone']}", flush=True)
    result = await get_time(arguments)
    print(f"[get_time 结果] {result}", flush=True)
    return result


async def chat_turn(
    service: ConvService,
    key: SessionKey,
    question: str,
    tools: tuple[ToolDefinition, ...],
) -> None:
    started = perf_counter()
    first_text: float | None = None
    delta_count = 0
    line_open = False

    async def receive(event: StreamEvent) -> None:
        nonlocal first_text, delta_count, line_open
        if isinstance(event, TextDelta):
            if first_text is None:
                first_text = perf_counter() - started
            delta_count += 1
            if not line_open:
                print("Lunia：", end="", flush=True)
                line_open = True
            print(event.text, end="", flush=True)
        elif isinstance(event, StreamEnd) and line_open:
            print(flush=True)
            line_open = False

    try:
        result = await service.chat(
            key,
            Message("user", (TextPart(question),)),
            tools=tools,
            injections=(
                PromptInjection(
                    "请用中文回答。当用户询问某地当前时间时，使用 get_time 工具查询。"
                ),
            ),
            stream=True,
            on_event=receive,
        )
    finally:
        if line_open:
            print(flush=True)

    elapsed = perf_counter() - started
    first = f"{first_text:.3f}s" if first_text is not None else "未收到文本"
    usage = result.usage if result.usage is not None else "Provider 未完整返回"
    print(f"首个文本增量 {first}，文本增量 {delta_count} 个，整轮耗时 {elapsed:.3f}s")
    print(f"本轮累计 Usage：{usage}")


def main() -> None:
    base_url = os.getenv("STREAM_BASE_URL")
    api_key = os.getenv("STREAM_API_KEY")
    model_id = os.getenv("STREAM_MODEL")
    if not (base_url and api_key and model_id):
        raise SystemExit("请设置 STREAM_BASE_URL、STREAM_API_KEY 和 STREAM_MODEL。")
    try:
        _ = ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        raise SystemExit(
            "缺少 IANA 时区数据，请使用 uv run --with tzdata 运行。"
        ) from None

    setup_logging()
    with asyncio.Runner() as runner, ExitStack() as cleanup:
        resources = ResourceStore()
        _ = cleanup.callback(lambda: runner.run(resources.close()))
        llm = LLMManager(
            providers={"stream": ProviderConfig(base_url, api_key)},
            models={"chat": ModelConfig("stream", model_id)},
            resources=resources,
        )
        _ = cleanup.callback(lambda: runner.run(llm.close()))
        registry = ToolRegistry()
        registry.register(Tool(GET_TIME, show_get_time))
        tools = registry.definitions()
        service = ConvService(
            HarnessEngine(llm, ToolExecutor(registry)),
            SessionStore(),
            max_turns=10,
        )
        key = SessionKey("terminal", "private", "stream")

        while True:
            try:
                question = input("你（例如：上海现在几点？/exit 退出）：").strip()
            except EOFError:
                return
            if question == "/exit":
                return
            if not question:
                continue
            try:
                runner.run(chat_turn(service, key, question, tools))
            except APIStatusError as error:
                print(f"API 请求失败，HTTP {error.status_code}。")
            except OpenAIError as error:
                print(f"API 请求失败，{type(error).__name__}。")
            except (ValueError, RuntimeError) as error:
                print(f"本轮执行失败：{error}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Lunia 流式多轮对话与 get_time 联调。",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _ = parser.parse_args()
    try:
        main()
    except KeyboardInterrupt:
        print("\n已退出。")
