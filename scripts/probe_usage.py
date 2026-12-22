"""手动对照实验。每次仅执行一组，C 组继续生成可能产生额外费用。"""

import argparse
import asyncio
import json
import os
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import asdict
from time import perf_counter

from lunia.llm.estimate import estimator, text_units
from lunia.llm.models import Message, StreamEnd, StreamEvent, TextDelta, TextPart
from lunia.llm.protocols.openai import OpenAICompatibleClient
from lunia.resources.store import ResourceStore
from lunia.xmlite import Perceive, XMLiteParser

PROMPT = Message(
    "user",
    (TextPart("请逐字输出 <perceive>#1</perceive>，再输出一段约六十字的天气描述。"),),
)


async def measure(group: str, stream: AsyncGenerator[StreamEvent], model: str):
    parser = XMLiteParser()
    start = perf_counter()
    text = ""
    trigger = None
    when = None
    end = None
    error = None
    try:
        async with aclosing(stream):
            async for event in stream:
                if isinstance(event, StreamEnd):
                    end = event
                    break
                if not isinstance(event, TextDelta):
                    continue
                offset = len(text)
                text += event.text
                if trigger is None:
                    # 只解析至首个有效指令，连同一分块内的尾部也不交给解析器。
                    for i, ch in enumerate(event.text, 1):
                        if any(isinstance(x, Perceive) for x in parser.feed(ch)):
                            trigger = offset + i
                            when = perf_counter()
                            break
                if trigger is not None and group == "B":
                    break
    except Exception as exc:
        error = type(exc).__name__
    done = perf_counter()
    return dict(
        group=group,
        received=text,
        trigger_chars=trigger,
        remaining_received=text[trigger:] if trigger is not None else None,
        elapsed_ms=round((done - start) * 1000, 2),
        after_trigger_ms=round((done - when) * 1000, 2) if when else None,
        completed=end is not None,
        finish_reason=end.finish_reason if end else None,
        error=error,
        usage=asdict(end.usage) if end and end.usage else None,
        estimated_input=estimator.input(("probe", model), [PROMPT]),
        estimated_received_output=text_units(len(text.encode())) if text else None,
    )


async def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("group", choices=("A", "B", "C"))
    args.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="确认发出一次可能收费的请求。B 组关流后服务端生成量未知。",
    )
    group = args.parse_args().group
    url, model, secret = (
        os.environ["LUNIA_PROBE_" + k] for k in ("BASE_URL", "MODEL", "API_KEY")
    )
    store = ResourceStore()
    try:
        client = OpenAICompatibleClient(url, secret, store, "probe")
        try:
            result = await measure(
                group,
                client.stream(model, [PROMPT], max_tokens=256, temperature=0),
                model,
            )
            for key in ("received", "remaining_received"):
                value = result[key]
                if isinstance(value, str):
                    result[key] = value.replace(secret, "***")
            print(json.dumps(result, ensure_ascii=False))
        finally:
            await client.close()
    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
