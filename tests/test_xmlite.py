import pytest

from lunia.xmlite import Diagnostic, Intent, Poke, PokeSelf, Speech, XMLiteParser


def parse(*chunks: str):
    parser = XMLiteParser()
    items = [item for chunk in chunks for item in parser.feed(chunk)]
    return [*items, *parser.finish()]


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
