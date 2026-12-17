"""uv run --env-file .env python -m tests.manual.xmlite [--debug] [--split] [--sticker SCENARIO]"""

import argparse
import asyncio
import sys
from contextlib import AsyncExitStack, aclosing
from pathlib import Path
from time import perf_counter
from typing import TextIO

from openai import OpenAIError

from lunia.config import ConfigError, load_config
from lunia.llm import LLMManager, StreamEnd
from lunia.llm.models import LLMRequest, Message, TextDelta, TextPart
from lunia.resources.store import ResourceStore

from .parser import Parser
from .process import Process

PROMPT = """按发生顺序输出平级 XMLite 标签，不加根节点或代码围栏。按需选择行为，
不必每轮都有意图、动作或能力。正文不用小于号。
<intent>简短目标</intent> 仅记录，如有置于最前。
<speech>发给用户的一条消息</speech> 不含感知记录格式、说话人或动作旁白。
<action>你做的动作</action>
能力正文写明“天气”或“表情包”和具体要求。查天气缺城市先问用户。
<capability id="weather" await="true">杭州明天天气</capability> 立即等待，默认 true。
<capability id="sticker" await="false">发送小猫抱抱表情包</capability> 异步发起，
可继续生成独立行为或并行请求；需要知道执行结果时再写 <await ref="sticker"/>。
每轮任务 ID 唯一，使用英文、数字或下划线，只等待本轮已发起且未等待的任务。
立即等待或写出 await 后立刻停止生成。系统将用【模拟能力结果】提供状态和你的感知。
发送按输出顺序提交，排队不代表成功。未收到结果前不得声称查到或发出。
根据实际成败继续此前行为，不重复已经输出的行为。"""


class View:
    def __init__(self, output: TextIO, debug: bool = False) -> None:
        self.output = output
        self.debug = debug
        self.start = perf_counter()
        self.line_open = False

    def raw(self, text: str) -> None:
        if not self.line_open:
            print("原流 │ ", end="")
        print(text, end="", flush=True)
        self.line_open = not text.endswith("\n")

    def newline(self) -> None:
        if self.line_open:
            print(flush=True)
            self.line_open = False

    def log(self, text: str) -> None:
        if self.output is sys.stdout:
            self.newline()
        print(
            f"[+{perf_counter() - self.start:8.3f}s] {text}",
            file=self.output,
            flush=True,
        )

    def trace(self, text: str) -> None:
        if self.debug:
            self.log(f"DEBUG {text}")


async def generate(
    llm: LLMManager, model: str, history: list[Message], view: View, process: Process
) -> str | None:
    parser = Parser()
    accepted = []
    request = LLMRequest(model, history.copy())
    view.trace("请求开始")
    try:
        async with aclosing(llm.stream(request)) as stream:
            async for event in stream:
                if isinstance(event, StreamEnd):
                    view.trace(f"生成结束 {event.finish_reason!r}")
                    return None
                if not isinstance(event, TextDelta):
                    view.trace(f"忽略 {type(event).__name__}")
                    continue
                view.trace(f"Chunk {event.text!r}")
                view.raw(event.text)
                for item in parser.feed(event.text):
                    if isinstance(item, str):
                        view.trace(f"诊断 {item}")
                        continue
                    view.trace(f"解析 {item.kind} {item.text!r}")
                    try:
                        wait_for = process.dispatch(item)
                    except ValueError as error:
                        view.log(f"停止本轮：{error}")
                        return None
                    accepted.append(item.xml())
                    view.trace(f"分发 {item.kind}")
                    if wait_for:
                        view.trace("中断生成，丢弃同流余文")
                        return wait_for
                # 缓冲中已有下一块时，也给准备和提交任务运行机会。
                await asyncio.sleep(0)
            raise RuntimeError("流中断，缺少 StreamEnd")
    finally:
        view.newline()
        for issue in parser.finish():
            view.trace(f"诊断 {issue}")
        if accepted:
            history.append(Message("assistant", (TextPart("".join(accepted)),)))


async def turn(
    llm: LLMManager,
    model: str,
    history: list[Message],
    question: str,
    view: View,
    scenario: str = "success",
) -> None:
    history.append(Message("user", (TextPart(question),)))
    process = Process(view.log, scenario)

    def collect() -> None:
        if results := process.results():
            history.append(Message("system", (TextPart(results),)))

    try:
        # 每次续写必须消耗一个未等待过的任务，次数受 MAX_CALLS 限制。
        while key := await generate(llm, model, history, view, process):
            view.log(f"等待 {key}，当前流已关闭")
            await process.jobs[key]
            if key in process.reported:
                notice = f"任务 {key} 已结束，请根据此前的模拟能力结果继续。"
                history.append(Message("system", (TextPart(notice),)))
            collect()
    finally:
        await process.finish()
        collect()


async def main() -> None:
    parser = argparse.ArgumentParser(description="XMLite 多轮行为实验")
    parser.add_argument(
        "--debug", action="store_true", help="显示增量、解析、分发和诊断"
    )
    parser.add_argument(
        "--split", action="store_true", help="执行序列追加到 logs/xmlite.log"
    )
    parser.add_argument(
        "--sticker",
        choices=("success", "missing", "send-failed"),
        default="success",
        help="表情包模拟场景",
    )
    args = parser.parse_args()
    config = load_config()
    model = config.actor.chat_model
    history = [
        Message("system", (TextPart(config.actor.system_prompt + "\n" + PROMPT),))
    ]
    async with AsyncExitStack() as cleanup:
        resources = ResourceStore()
        cleanup.push_async_callback(resources.close)
        llm = LLMManager(config.providers, config.models, resources)
        cleanup.push_async_callback(llm.close)
        output = sys.stdout
        if args.split:
            path = Path("logs/xmlite.log")
            path.parent.mkdir(exist_ok=True)
            output = cleanup.enter_context(path.open("a", encoding="utf-8"))
            print(
                "另一终端运行 Get-Content .\\logs\\xmlite.log -Encoding UTF8 -Tail 0 -Wait"
            )
        view = View(output, args.debug)
        print(f"XMLite | {model} | 会话仅存于内存，行为均为模拟，/exit 退出")
        while True:
            try:
                question = input("\n你 > ").strip()
            except EOFError:
                return
            if question == "/exit":
                return
            if not question:
                continue
            try:
                await turn(llm, model, history, question, view, args.sticker)
            except OpenAIError as error:
                print(f"请求失败 {type(error).__name__}")
            except (ValueError, RuntimeError) as error:
                print(f"本轮失败 {error!r}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ConfigError as error:
        raise SystemExit(str(error)) from None
    except KeyboardInterrupt:
        print("\n已退出。")
