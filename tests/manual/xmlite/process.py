"""单次用户输入内的模拟任务。只有对外提交需要排队。"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass

from .parser import Behavior

MAX_CALLS = 3
TIMEOUT = 5.0
STICKER = "一只小猫张开双臂，做出拥抱的动作"


@dataclass(frozen=True)
class Result:
    status: str
    perception: str


async def prepare(kind: str, scenario: str) -> Result:
    await asyncio.sleep(2)
    if kind == "weather":
        return Result(
            "ok",
            "你查到所询地点和时段的天气为多云，18～24°C，降雨概率 20%（模拟数据）。",
        )
    if kind == "unknown":
        return Result("unsupported", "你请求的能力暂不可用。")
    if scenario == "missing":
        return Result("not_found", "你想找一张表情包，但没有找到合适的图片。")
    return Result("ready", STICKER)


class Process:
    def __init__(self, log: Callable[[str], None], scenario: str) -> None:
        self.log = log
        self.scenario = scenario
        self.jobs: dict[str, asyncio.Task[Result]] = {}
        self.reported: set[str] = set()
        self.waited: set[str] = set()
        self.tail: asyncio.Task | None = None

    async def submit(self, previous: asyncio.Task | None, item: Behavior) -> None:
        if previous:
            await previous
        self.log(f"{item.kind} {item.text!r}")

    async def run(self, key: str, kind: str, previous: asyncio.Task | None) -> Result:
        try:
            async with asyncio.timeout(TIMEOUT):
                result = await prepare(kind, self.scenario)
        except TimeoutError:
            result = Result("timeout", "能力准备超时，未取得结果，也未发送。")
        except Exception as error:
            self.log(f"{key} 准备异常 {error!r}")
            result = Result("error", "能力执行失败，没有取得结果。")

        if result.status == "ready":
            self.log(f"{key} 检索完成，等待发送")
        # 即使检索失败，后续消息也不能绕过更早的提交。
        if previous:
            await previous
        if result.status == "ready":
            if self.scenario == "send-failed":
                result = Result(
                    "send_failed", "你找到了一张合适的表情包，但发送失败了。"
                )
            else:
                result = Result("sent", f"你发送了一张表情包：{result.perception}。")
        self.log(f"capability 完成 {key} [{result.status}] {result.perception}")
        return result

    def dispatch(self, item: Behavior) -> str | None:
        if item.kind == "intent":
            self.log(f"intent {item.text!r}")
            return None
        if item.kind in {"speech", "action"}:
            self.tail = asyncio.create_task(self.submit(self.tail, item))
            return None

        key = item.task_id
        if item.kind == "await":
            if key not in self.jobs or key in self.waited:
                raise ValueError(f"无效或已等待的引用 {key!r}")
        else:
            if len(self.jobs) >= MAX_CALLS:
                raise ValueError("capability 已达本轮上限")
            key = key or f"@{len(self.jobs) + 1}"
            if key in self.jobs:
                raise ValueError(f"重复任务 ID {key!r}")
            text = item.text.lower()
            if "表情" in text or "sticker" in text:
                kind = "sticker"
            elif "天气" in text or "weather" in text:
                kind = "weather"
            else:
                kind = "unknown"
            self.log(f"capability 请求 {key} {item.text!r}")
            previous = self.tail if kind == "sticker" else None
            self.jobs[key] = asyncio.create_task(self.run(key, kind, previous))
            if kind == "sticker":
                self.tail = self.jobs[key]
            if not item.wait:
                return None
        self.waited.add(key)
        return key

    def results(self) -> str | None:
        ready = []
        for key, job in self.jobs.items():
            if job.done() and key not in self.reported:
                ready.append({"id": key, **asdict(job.result())})
                self.reported.add(key)
        if ready:
            return "【模拟能力结果】" + json.dumps(ready, ensure_ascii=False)
        return None

    async def finish(self) -> None:
        if self.tail:
            await self.tail
        await asyncio.gather(*self.jobs.values())
