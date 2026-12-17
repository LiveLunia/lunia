"""uv run python -m pytest tests/manual/xmlite/test_xmlite.py"""

import asyncio
import json
from io import StringIO
from time import perf_counter

import pytest

from tests.integration.test_streaming import DONE, Body, chunk, frames, offline_manager
from tests.manual.xmlite import __main__ as playground
from tests.manual.xmlite import process
from tests.manual.xmlite.parser import Behavior, Parser


def parse(chunks):
    parser = Parser()
    items = [item for chunk in chunks for item in parser.feed(chunk)]
    return items + list(parser.finish())


def test_chunk_boundaries():
    raw = (
        "<intent>问候</intent>\n<speech>早\n安</speech><speech>醒了吗</speech>"
        "<action>招手</action><capability>查天气</capability>"
    )
    expected = [
        Behavior("intent", "问候"),
        Behavior("speech", "早\n安"),
        Behavior("speech", "醒了吗"),
        Behavior("action", "招手"),
        Behavior("capability", "查天气"),
    ]
    assert parse(list(raw)) == expected
    for i in range(len(raw) + 1):
        assert parse([raw[:i], raw[i:]]) == expected


@pytest.mark.parametrize(
    ("raw", "issue"),
    [
        ("正文", "游离文本"),
        ("<foo><speech>内部</speech></foo>", "未知"),
        ("<speech id='1'>内容</speech>", "非法"),
        ("<speech>内容<action>挥手</action></speech>", "嵌套"),
        ("<speech>内容</action>", "错误闭合"),
        ("</intent>", "多余闭合"),
        ("<action> </action>", "空行为"),
        ("<speech>没有结束", "未闭合"),
        ("<speech>半截</spe", "未完成"),
    ],
)
def test_invalid_blocks(raw, issue):
    items = parse(list(raw))
    assert all(isinstance(item, str) for item in items)
    assert any(issue in item for item in items)


def reply(text):
    return Body(frames(chunk({"content": text}), chunk(finish="stop"), DONE))


def test_weather_continuation(monkeypatch, capsys):
    log = StringIO()
    question = "<speech>哪个城市？</speech>"
    first = "<speech>我查一下</speech>"
    call = "<capability>杭州明天天气</capability>"
    tail = "<speech>越界</speech>"
    answer = "<action>抬头</action><speech>多云</speech>"

    async def interrupted():
        yield chunk({"content": first[:5]})
        yield chunk({"content": first[5:] + call[:-3]})
        assert "speech '我查一下'" in log.getvalue()
        yield chunk({"content": call[-3:] + tail})
        pytest.fail("中断后仍在读取 HTTP 流")

    body = Body(interrupted())

    async def run():
        history = []
        view = playground.View(log)
        async with offline_manager(
            monkeypatch, reply(question), body, reply(answer)
        ) as (llm, requests):
            await playground.turn(llm, "chat", history, "明天天气？", view)
            start = perf_counter()
            await playground.turn(llm, "chat", history, "杭州", view)
            assert perf_counter() - start >= 1.99
            assert body.closed and len(requests) == 3
            payload = json.loads(requests[2].content)
            assert "tools" not in payload
            messages = payload["messages"]
            assert [m["role"] for m in messages] == [
                "user",
                "assistant",
                "user",
                "assistant",
                "system",
            ]
            assert [m["content"] for m in messages[:-1]] == [
                "明天天气？",
                question,
                "杭州",
                first + call,
            ]
            assert "多云" in messages[-1]["content"]
            assert history[-1].content[0].text == answer

    asyncio.run(run())
    raw = capsys.readouterr().out
    assert first + call + tail in raw
    output = log.getvalue()
    print(raw, output)
    assert "越界" not in output and "DEBUG" not in output
    assert output.count("我查一下") == 1
    assert (
        output.index("capability 完成")
        < output.index("action")
        < output.index("speech '多云'")
    )


STICKER = '<capability id="s" await="false">发送表情包</capability>'
WAIT = '<await ref="s"/>'


def test_attributes():
    raw = STICKER + WAIT + '<capability await="true" id="w">天气</capability>'
    expected = [
        Behavior("capability", "发送表情包", "s", False),
        Behavior("await", "", "s"),
        Behavior("capability", "天气", "w"),
    ]
    assert parse(list(raw)) == expected
    for i in range(len(raw) + 1):
        assert parse([raw[:i], raw[i:]]) == expected
    for bad in [
        "<await/>",
        '<await ref=""/>',
        '<capability await="no">x</capability>',
        '<capability id="x" id="y">x</capability>',
    ]:
        assert all(isinstance(item, str) for item in parse(bad))


def results(request):
    messages = json.loads(request.content)["messages"]
    return [
        item
        for m in messages
        if m["role"] == "system"
        for item in json.loads(m["content"].removeprefix("【模拟能力结果】"))
    ]


@pytest.mark.parametrize(
    ("scenario", "status", "phrase"),
    [
        ("success", "sent", "你发送了一张"),
        ("missing", "not_found", "没有找到"),
        ("send-failed", "send_failed", "发送失败"),
    ],
)
def test_parallel_and_wait(monkeypatch, scenario, status, phrase):
    log = StringIO()
    started = asyncio.Event()
    release = asyncio.Event()
    original = process.prepare

    async def prepare(kind, scenario):
        if kind == "sticker":
            started.set()
            await release.wait()
        else:
            await started.wait()
        return await original(kind, scenario)

    monkeypatch.setattr(process, "prepare", prepare)
    weather = '<capability id="w">查询天气</capability>'
    first = reply(STICKER + "<speech>先聊聊</speech>" + weather)

    async def continuation():
        assert first.closed and started.is_set()
        assert "speech '先聊聊'" not in log.getvalue()
        assert "capability 完成 s" not in log.getvalue()
        yield chunk({"content": "<action>点头</action>" + WAIT[:-2]})
        release.set()
        yield chunk({"content": WAIT[-2:] + "<speech>越界</speech>"})
        pytest.fail("指定等待未中断流")

    second = Body(continuation())

    async def run():
        async with offline_manager(
            monkeypatch, first, second, reply("<speech>收到</speech>")
        ) as (llm, requests):
            await playground.turn(
                llm, "chat", [], "测试", playground.View(log), scenario
            )
            assert second.closed and len(requests) == 3
            assert [r["id"] for r in results(requests[1])] == ["w"]
            weather_result, sticker = results(requests[2])
            assert weather_result["status"] == "ok"
            assert sticker["id"] == "s" and sticker["status"] == status
            assert phrase in sticker["perception"]

    asyncio.run(asyncio.wait_for(run(), 8))
    output = log.getvalue()
    print(output)
    assert output.count("speech '先聊聊'") == 1
    assert (
        output.index("等待 s")
        < output.index("capability 完成 s")
        < output.index("speech '先聊聊'")
        < output.index("action '点头'")
        < output.index("speech '收到'")
    )
    assert "越界" not in output


def test_unawaited_timeout_next_turn(monkeypatch):
    monkeypatch.setattr(process, "TIMEOUT", 0.01)
    log = StringIO()

    async def run():
        history = []
        async with offline_manager(
            monkeypatch,
            reply(STICKER + "<speech>继续</speech>"),
            reply("<speech>好的</speech>"),
        ) as (llm, requests):
            for text in ["抱抱", "刚刚发了吗"]:
                await playground.turn(llm, "chat", history, text, playground.View(log))
            assert len(requests) == 2
            assert [r["status"] for r in results(requests[1])] == ["timeout"]

    asyncio.run(run())
    assert log.getvalue().index("[timeout]") < log.getvalue().index("speech '继续'")


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        (WAIT, "无效"),
        (STICKER + STICKER, "重复任务"),
        (STICKER + "<capability>天气</capability>", "上限"),
    ],
)
def test_stop(monkeypatch, raw, error):
    monkeypatch.setattr(process, "MAX_CALLS", 1 if error == "上限" else 3)
    monkeypatch.setattr(process, "TIMEOUT", 0.01)
    log = StringIO()
    body = reply("游离" + raw + "<speech>越界</speech>")

    async def run():
        history = []
        async with offline_manager(monkeypatch, body) as (llm, requests):
            await playground.turn(
                llm, "chat", history, "查一下", playground.View(log, True)
            )
            assert len(requests) == 1 and body.closed
            assert "越界" not in str(history)

    asyncio.run(run())
    output = log.getvalue()
    assert error in output and "诊断 游离文本" in output
    assert output.count("capability 请求") <= 1 and "分发 speech" not in output


def test_reverse_preparation_and_late_wait(monkeypatch):
    log = StringIO()
    second_ready = asyncio.Event()
    calls = []

    async def prepare(kind, scenario):
        calls.append(kind)
        if len(calls) == 1:
            await second_ready.wait()
            return process.Result("ready", "第一张")
        second_ready.set()
        return process.Result("ready", "第二张")

    monkeypatch.setattr(process, "prepare", prepare)
    other = STICKER.replace('id="s"', 'id="b"')
    first = reply(STICKER + other + '<await ref="b"/>')

    async def run():
        async with offline_manager(
            monkeypatch, first, reply(WAIT), reply("<speech>结束</speech>")
        ) as (llm, requests):
            await playground.turn(llm, "chat", [], "两张", playground.View(log))
            assert [r["status"] for r in results(requests[1])] == ["sent", "sent"]
            last = json.loads(requests[2].content)["messages"][-1]
            assert last["role"] == "system" and "任务 s 已结束" in last["content"]

    asyncio.run(asyncio.wait_for(run(), 2))
    output = log.getvalue()
    assert calls == ["sticker", "sticker"]
    assert output.count("[sent]") == 2
    assert (
        output.index("b 检索完成")
        < output.index("s 检索完成")
        < output.index("第一张")
        < output.index("第二张")
    )
