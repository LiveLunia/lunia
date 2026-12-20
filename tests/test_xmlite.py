import pytest

from lunia.xmlite import (
    At,
    Diagnostic,
    Intent,
    Observation,
    Perceive,
    Poke,
    PokeSelf,
    Recall,
    Reply,
    Speech,
    XMLiteParser,
)


def parse(*chunks: str):
    parser = XMLiteParser()
    items = [item for chunk in chunks for item in parser.feed(chunk)]
    return [*items, *parser.finish()]


def test_observation_stream():
    raw = "<observation>有点眼熟</observation><speech>嗯</speech><perceive>#2</perceive><observation>丢弃</observation>"
    assert parse(*raw) == [Observation("有点眼熟"), Speech("嗯"), Perceive(2)]
    for invalid in ("<observation>  </observation>", "<observation>未完成"):
        assert all(isinstance(item, Diagnostic) for item in parse(invalid))


def test_chunk_boundaries():
    raw = (
        " \n<intent>和对方打招呼</intent>\n<speech> 晚上好呀~\r\n🌙 </speech>"
        "<poke/><speech>嘿嘿！</speech><speech>嘿嘿！</speech><poke/><poke/>\t"
    )
    expected = [
        Intent("和对方打招呼"),
        Speech(" 晚上好呀~\r\n🌙 "),
        Poke(),
        Speech("嘿嘿！"),
        Speech("嘿嘿！"),
        Poke(),
        Poke(),
    ]
    assert parse(raw) == parse(*raw) == expected
    for i in range(len(raw) + 1):
        assert parse(raw[:i], "", raw[i:]) == expected


def test_message_perceive_terminates_at_every_chunk_boundary():
    raw = "<perceive>m37</perceive><speech>丢弃</speech>"
    for i in range(len(raw) + 1):
        assert parse(raw[:i], raw[i:]) == [Perceive(37, "message")]


def test_perceive_terminates_at_every_chunk_boundary():
    raw = (
        "<intent>看图</intent><speech>等一下</speech><poke/><pokeself/>"
        "<perceive>#12</perceive><speech>丢弃</speech><poke/><perceive>#2</perceive><"
    )
    expected = [Intent("看图"), Speech("等一下"), Poke(), PokeSelf(), Perceive(12)]
    assert parse(*raw) == expected
    for i in range(len(raw) + 1):
        assert parse(raw[:i], raw[i:]) == expected
    parser = XMLiteParser()
    assert parser.feed("<perceive>#1</perceive>") == [Perceive(1)]
    assert parser.feed("<poke/>") == []
    assert parser.finish() == []
    assert parser.feed("<poke/>") == [Poke()]


@pytest.mark.parametrize(
    "index",
    [
        "",
        "1",
        "m0",
        "m-1",
        "m01",
        "m１",
        "[m1]",
        "#0",
        "#01",
        "#-1",
        "#１",
        "#1 ",
        "#" + "9" * 5000,
    ],
)
def test_invalid_perceive_does_not_terminate(index):
    diagnostic, speech = parse(f"<perceive>{index}</perceive><speech>继续</speech>")
    assert isinstance(diagnostic, Diagnostic)
    assert speech == Speech("继续")


def test_poke_forms_across_chunks():
    raw = "<poke/><poke>Tlipoca</poke><pokeself/><speech>在吗</speech><poke>小明</poke>"
    expected = [Poke(), Poke("Tlipoca"), PokeSelf(), Speech("在吗"), Poke("小明")]
    assert parse(*raw) == expected
    for i in range(len(raw) + 1):
        assert parse(raw[:i], raw[i:]) == expected


def test_emit_on_close_without_replaying():
    parser = XMLiteParser()
    assert parser.feed("<speech>你好</speech") == []
    assert parser.feed("><poke/") == [Speech("你好")]
    assert parser.feed("><intent>再见</intent>") == [Poke(), Intent("再见")]
    assert parser.finish() == []


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("普通回复", "游离文本"),
        ("<intent> \n</intent>", "空指令"),
        ("<speech></speech>", "空指令"),
        ("<poke></poke>", "空指令"),
        ("<poke> \n</poke>", "空指令"),
        ("<poke>名称</speech>", "错误闭合"),
        ("<pokeself>自己</pokeself>", "非法标签"),
        ("<poke><pokeself/></poke>", "嵌套"),
        ("<pokeself/", "未完成标签"),
        ('<poke target="1"/>', "非法标签"),
        ('<speech id="1">不应发出</speech>', "非法标签"),
        ("<speech/>", "非法标签"),
        ("<action>挥手</action>", "未知"),
        ("<capability><poke/></capability>", "未知"),
        ('<await ref="s"/>', "未知"),
        ("<speech>外层<poke/></speech>", "嵌套"),
        ("<intent><speech>内层</speech></intent>", "嵌套"),
        ("<speech>错误</intent><poke/></speech>", "错误闭合"),
        ("</speech>", "多余闭合"),
        ("<pok", "未完成标签"),
        ("<perceive>#1</per", "未完成标签"),
        ("<perceive>#1", "未闭合标签"),
        ("<speech><perceive>#1</perceive></speech>", "嵌套"),
        ("<speech>截断</spe", "未完成标签"),
        ("<intent>没有结束", "未闭合标签"),
    ],
)
def test_diagnostics_only(raw, reason):
    items = parse(raw)
    assert parse(*raw) == items
    assert all(isinstance(item, Diagnostic) for item in items)
    assert any(reason in item.message for item in items)


def test_mixed_stream_recovers_at_outer_boundary():
    items = parse(
        "<poke/>游离",
        "<unknown><speech>忽略</speech></unknown>",
        "<speech>继续</speech>",
    )
    assert items[0] == Poke()
    assert items[-1] == Speech("继续")
    assert all(isinstance(item, Diagnostic) for item in items[1:-1])
    assert "游离文本" in items[1].message


def test_finish_discards_partial_state():
    parser = XMLiteParser()
    assert parser.feed("<poke/><speech>半截</sp") == [Poke()]
    token, block = parser.finish()
    assert "未完成标签" in token.message and "未闭合标签" in block.message
    assert parser.finish() == []
    assert parser.feed("<speech>新流</speech>") == [Speech("新流")]


def test_structured_stream():
    raw = "<speech> \n<reply>m23</reply><at>A</at> 诶，<at>B</at>？</speech><recall>m7</recall><speech>继续</speech>"
    expected = [
        Speech(Reply(23), At("A"), " 诶，", At("B"), "？"),
        Recall(7),
        Speech("继续"),
    ]
    assert expected[0].text == " 诶，？"
    assert parse(*raw) == expected
    for i in range(len(raw) + 1):
        assert parse(raw[:i], raw[i:]) == expected
    parser = XMLiteParser()
    assert parser.feed("<speech><at>A</at>") == []
    assert parser.feed("</speech>") == [Speech(At("A"))]


@pytest.mark.parametrize(
    "bad",
    [
        "<speech><speech>逃逸</speech></speech>",
        "<speech><recall>m1</recall>正文</speech>",
        "<speech><x><poke/><recall>m4</recall></x>正文</speech>",
        "<speech><at><at>A</at></at>正文</speech>",
        "<speech><reply>m1</reply> </speech>",
        "<speech><at> </at>正文</speech>",
        "<speech><at n='1'>A</at>正文</speech>",
        "<speech>x<reply>m1</reply>正文</speech>",
        "<speech><reply>m1</reply><reply>m2</reply>正文</speech>",
        "<speech><at>A</at><reply>m1</reply>正文</speech>",
        "<at><speech>逃逸</speech></at>",
        "<speech><at>未闭合</speech><poke/>",
        "<speech>正文<reply>m22</reply>",
        "<intent><recall>m1</recall></intent>",
    ],
)
def test_invalid_structure_is_atomic(bad):
    items = parse(*bad)
    assert items and all(isinstance(x, Diagnostic) for x in items)


@pytest.mark.parametrize(
    "target", ["m0", "1", "m01", "M1", "m-1", "m１", " m1", "m" + "9" * 5000]
)
def test_message_targets(target):
    items = parse(
        f"<recall>{target}</recall><speech><reply>{target}</reply>丢弃</speech><speech>继续</speech>"
    )
    assert items[-1] == Speech("继续")
    assert len(items) == 3 and all(isinstance(i, Diagnostic) for i in items[:-1])
