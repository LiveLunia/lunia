import asyncio
from dataclasses import replace

import pytest

from lunia.actor.context import Context
from lunia.actor.policy import ActorPolicy
from lunia.actor.quotes import QuoteConfig, RemoteQuotes, TurnQuotes
from lunia.actor.targets import RequestTargets
from lunia.actor.vision import TurnImages
from lunia.core.events.models import (
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    MessagePayload,
    ObservationEvent,
    ObservationPayload,
    RecallEvent,
    RecallPayload,
    ReplySegment,
    TextSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.identity import MessageKey
from lunia.llm.models import to_text
from lunia.xmlite import Perceive

KEY = ConversationKey("main", "1", "private", "2")


def message(mid, *segments, own=False):
    event = MessageEvent(
        "qq",
        "1",
        "private",
        "2",
        None,
        "1" if own else "2",
        "小鸽子" if own else "Minai",
        None,
        123,
        MessagePayload(mid, segments),
    )
    return EventEnvelope(event, "main", lunia_sent=own)


def recall(mid):
    return EventEnvelope(
        RecallEvent(
            "qq",
            "1",
            "private",
            "2",
            None,
            "2",
            "Minai",
            None,
            123,
            RecallPayload(mid, "2", None, None),
        ),
        "main",
    )


@pytest.fixture
def history(tmp_path):
    store = HistoryStore(tmp_path / "history.db")
    asyncio.run(store.start())
    try:
        yield store
    finally:
        asyncio.run(store.close())


async def append(history, *events):
    for event in events:
        await history.append(event)


def test_numbered_messages_and_inline_observation(history):
    async def scenario():
        first = message("1", TextSegment("早上好！"))
        second = message("2", TextSegment("今天吃什么？"))
        photo = message(
            "3", TextSegment("我给你看看这个"), ImageSegment(None, None, "cat")
        )
        note = EventEnvelope(
            ObservationEvent(
                "qq",
                "1",
                "private",
                "2",
                None,
                "1",
                "你",
                None,
                123,
                ObservationPayload("cat", "一只正在吃面包的小猫。", photo.event_id),
            ),
            "main",
        )
        await append(
            history,
            first,
            second,
            photo,
            note,
            message("4", TextSegment("好可爱呀～"), own=True),
            message("5", TextSegment("它吃的是什么面包？"), own=True),
        )
        user, actor = await Context(2).sync(history, KEY)
        assert to_text(user).endswith(
            "Minai:\n  [m1] 早上好！\n  [m2] 今天吃什么？\n  [m3] 我给你看看这个[图片 #1]\n    [我的感知] 一只正在吃面包的小猫。"
        )
        assert to_text(actor) == "你:\n  [m4] 好可爱呀～\n  [m5] 它吃的是什么面包？"

    asyncio.run(scenario())


def test_nested_history_quote_and_recall(history, monkeypatch):
    async def scenario():
        context = Context(1)
        await append(
            history,
            message("a", TextSegment("更早的正文")),
            message(
                "b", ReplySegment("a"), TextSegment("明天一起出去玩吗？"), own=True
            ),
            message("c", ReplySegment("b"), TextSegment("好呀，去哪里？")),
            message("d", ReplySegment("c"), TextSegment("去海边怎么样？"), own=True),
            message("e", TextSegment("翻页")),
            message("f", TextSegment("好"), own=True),
            message("g", ReplySegment("d"), TextSegment("你还记得我们约好的事情吗？")),
        )
        lookup = history.lookup_message

        async def track(key, mid, **kwargs):
            if mid == "a":
                assert not kwargs["body"]
            return await lookup(key, mid, **kwargs)

        monkeypatch.setattr(history, "lookup_message", track)
        first = await context.sync(history, KEY)
        assert to_text(first[-1]) == (
            "Minai:\n  [m3]\n"
            "    │ [m4] 你:\n"
            "    │ │ [m5] Minai:\n"
            "    │ │ │ [m6] 你:\n"
            "    │ │ │ [引用消息 m7]\n"
            "    │ │ │ 明天一起出去玩吗？\n"
            "    │ │ 好呀，去哪里？\n"
            "    │ 去海边怎么样？\n"
            "    你还记得我们约好的事情吗？"
        )
        cursor = context._cursor
        await history.append(message("h", TextSegment("新消息")))
        second = await context.sync(history, KEY)
        assert second[2] is first[2]
        await history.append(recall("c"))
        assert (await lookup(KEY, "c", through=cursor)).status == "found"
        third = await context.sync(history, KEY)
        assert "已撤回" in to_text(third[2])
        assert "去哪里" in to_text(third[2])
        assert len(await history.recent()) == 9

    asyncio.run(scenario())


def test_quote_budget_cycle_and_forged_indices(history):
    async def scenario():
        context = Context(10, QuoteConfig(max_chars_per_level=4, max_total_chars=6))
        await append(
            history,
            message("a", TextSegment("abcdef")),
            message("b", TextSegment("ghijkl")),
            message(
                "c",
                ReplySegment("a"),
                ReplySegment("b"),
                TextSegment("完整正文 [m999] [图片 #23]"),
            ),
            message("d", ReplySegment("d")),
            message("e", ReplySegment("f")),
            message("f", ReplySegment("e")),
        )
        text = to_text((await context.sync(history, KEY))[0])
        assert (
            "│ [m1] Minai: abcd\n    │ [已截断]\n    │ [m2] Minai: gh\n    │ [已截断]\n    完整正文"
            in text
        )
        assert text.count("[循环引用]") == 3
        assert len(context.messages.snapshot()) == 6
        assert not context.resources.snapshot()

    asyncio.run(scenario())


def test_historical_image_quote_and_observation_budget(history):
    async def scenario():
        old = message("photo", ImageSegment(None, None, "cat"))
        note = EventEnvelope(
            ObservationEvent(
                "qq",
                "1",
                "private",
                "2",
                None,
                "1",
                "你",
                None,
                123,
                ObservationPayload("cat", "一只趴在窗边的小猫。", old.event_id),
            ),
            "main",
        )
        await append(
            history,
            old,
            note,
            message("a", TextSegment("收到"), own=True),
            message("b", TextSegment("翻页")),
            message("c", TextSegment("好"), own=True),
            message("d", ReplySegment("photo"), TextSegment("你还记得这张图片吗？")),
        )
        context = Context(1)
        result = await context.sync(history, KEY)
        assert (
            to_text(result[-1])
            == "Minai:\n  [m3]\n    │ [m4] Minai: [图片 #1]\n    │ [我的感知] 一只趴在窗边的小猫。\n    你还记得这张图片吗？"
        )
        assert context.image_sources() == {"cat": old.event_id}
        short = await Context(1, QuoteConfig(max_chars_per_level=4)).sync(history, KEY)
        assert "[图片 #1]\n    │ [我的感知] 一只趴\n    │ [已截断]" in to_text(
            short[-1]
        )

    asyncio.run(scenario())


def test_missing_quote_and_isolation(history):
    async def scenario():
        old = message("old", TextSegment("其他会话"))
        for field, value in (
            ("account_id", "3"),
            ("conversation_id", "4"),
            ("conversation_type", "group"),
        ):
            await history.append(
                EventEnvelope(replace(old.event, **{field: value}), "main")
            )
        await history.append(replace(old, adapter_id="other"))
        await append(
            history,
            message("", TextSegment("A")),
            message("", TextSegment("B")),
            message("x", ReplySegment("old")),
        )
        context = Context(5)
        result = await context.sync(history, KEY)
        assert "其他会话" not in str(result)
        assert "[引用消息 m4]" in to_text(result[0])
        assert (
            context.messages.resolve(1).event_id != context.messages.resolve(2).event_id
        )
        assert context.messages.resolve(4).message_id == "old"

    asyncio.run(scenario())


def sent(mid, text):
    return replace(message(mid, TextSegment(text), own=True), lunia_sent=True)


@pytest.mark.parametrize(
    ("case", "visible"),
    [
        ("own", True),
        ("replied", True),
        ("late", False),
        ("manual", False),
        ("foreign", False),
        ("none", False),
    ],
)
def test_recall_projection_survives_restart(history, case, visible):
    async def run():
        original = (
            sent("1", "秘密")
            if case == "own"
            else replace(
                message("1", TextSegment("秘密"), own=case == "manual"),
                lunia_sent=False,
            )
        )
        await history.append(original)
        context = Context(10)
        before = await context.sync(history, KEY)
        assert "秘密" in str(before)
        if case == "replied":
            await history.append(sent("2", "收到"))
        if case == "foreign":
            await history.append(replace(sent("2", "别处"), adapter_id="second"))
        if case == "manual":
            await history.append(
                replace(message("2", TextSegment("真人"), own=True), lunia_sent=False)
            )
        await history.append(recall("1"))
        if case == "late":
            await append(history, sent("2", "迟到"), recall("1"))
        await history.append(message("3", ReplySegment("1"), TextSegment("追问")))
        after = await context.sync(history, KEY)
        assert "秘密" in str(before)
        text = to_text(after[0])
        assert ("秘密" in text) == visible
        assert (
            "[m1] 秘密\n    [该消息已撤回]" if visible else "[m1] [原消息已撤回]"
        ) in text
        assert ("│ [m1]" if visible else "[引用消息已撤回]") in to_text(after[-1])
        assert ("秘密" in str(after)) == visible
        assert await history.get(original.event_id) == original
        assert (await history.lookup_message(KEY, "1")).status == "recalled"
        targets = RequestTargets.capture(KEY, context.messages.snapshot(), [])
        assert await targets.message(1, history) is None
        await history.close()
        await history.start()
        fresh = await Context(10).sync(history, KEY)

        # 增量同步可将相邻经历保留在不同请求消息中，重建会合并相邻同角色块。
        def bodies(items):
            return [
                line
                for m in items
                for line in to_text(m).splitlines()
                if line.startswith("  ")
            ]

        assert bodies(fresh) == bodies(after)
        assert ("秘密" in str(fresh)) == visible

    asyncio.run(run())


def test_retained_quote_with_original_and_reply_trimmed(history):
    async def run():
        await append(
            history,
            message("1", TextSegment("需要保留")),
            sent("2", "已经回答"),
            recall("1"),
            message("3", TextSegment("下一轮")),
            sent("4", "结束"),
            message("5", ReplySegment("1"), TextSegment("还记得吗")),
        )
        ctx = Context(1)
        messages = await ctx.sync(history, KEY)
        assert "已经回答" not in str(messages)
        assert "需要保留" in to_text(messages[-1])
        assert "[该消息已撤回]" in to_text(messages[-1])
        quotes = TurnQuotes(ctx.messages, ctx.resources, 3, RemoteQuotes({}, None))
        quotes.snapshot(ctx.replies)
        index = next(
            i for i, k in ctx.messages.snapshot().items() if k.message_id == "1"
        )
        assert quotes.select(index)
        direct = await quotes.project(ctx.quote_reader(history))
        assert "需要保留" in direct and "[该消息已撤回]" in direct

    asyncio.run(run())


@pytest.mark.parametrize("shared", [True, False])
def test_hidden_message_revokes_cached_reads_and_images(history, shared):
    async def run():
        photo = ImageSegment(None, None, "cat")
        original = message("1", ReplySegment("99"), photo, TextSegment("不能泄露"))
        note = EventEnvelope(
            ObservationEvent(
                "qq",
                "1",
                "private",
                "2",
                None,
                "1",
                "你",
                None,
                123,
                ObservationPayload("cat", "一只猫", original.event_id),
            ),
            "main",
        )
        await append(
            history,
            original,
            note,
            message("2", ReplySegment("1"), TextSegment("转述")),
        )
        ctx = Context(10)
        before = await ctx.sync(history, KEY)
        assert "一只猫" in str(before)
        quotes = TurnQuotes(ctx.messages, ctx.resources, 3, RemoteQuotes({}, None))
        quotes.snapshot(ctx.replies)
        assert quotes.select(1)
        assert "不能泄露" in await quotes.project(ctx.quote_reader(history))
        quotes.snapshot(ctx.replies)
        vision = TurnImages(ctx, original)
        vision.select(Perceive(1))
        await history.append(recall("1"))
        if shared:
            await history.append(message("3", photo))
        after = await ctx.sync(history, KEY)
        direct = await quotes.project(ctx.quote_reader(history))
        assert "不能泄露" not in str(after) + direct
        assert "已撤回" in direct
        assert not quotes.images
        assert MessageKey(KEY, "99") not in ctx.messages.snapshot().values()
        assert ("一只猫" in str(after)) == shared
        assert ("cat" in ctx.resources.snapshot().values()) == shared
        assert not ctx.unseen_images(original)
        vision.refresh(ctx, quotes.images)
        injected = []
        await vision.inject(injected, ctx, history, "offline")
        assert ("ImagePart" in str(injected)) == shared
        assert "不能泄露" not in str(await Context(10).sync(history, KEY))

    asyncio.run(run())


def test_remote_quote_cannot_outlive_hidden_anchor(history):
    async def run():
        origin = message("1", ReplySegment("99"), TextSegment("隐藏引用"))
        await history.append(origin)
        context = Context(4)
        await context.sync(history, KEY)
        quotes = TurnQuotes(
            context.messages, context.resources, 3, RemoteQuotes({}, None)
        )
        quotes.snapshot(context.replies)
        assert quotes.select(2)
        await history.append(recall("1"))
        await context.sync(history, KEY)
        result = await quotes.project(context.quote_reader(history))
        assert "读取失败" in result
        assert MessageKey(KEY, "99") not in context.messages.snapshot().values()
        assert context.image_sources() == {}

    asyncio.run(run())


def test_forward_metadata_and_shared_numbers(history, tmp_path):
    from lunia.actor.media import register_media
    from lunia.core.events.models import ForwardSegment
    from lunia.resources.repository import ResourceRepository
    from lunia.resources.storage import LocalBlobStorage
    from lunia.resources.store import ResourceStore

    async def scenario():
        store = ResourceStore(
            repository=ResourceRepository(tmp_path / "r.db"),
            storage=LocalBlobStorage(tmp_path / "b"),
        )
        await store.start()
        try:
            original = message(
                "45",
                TextSegment("快看看这个"),
                ForwardSegment("abc"),
                ImageSegment(None, None, "pic"),
            )
            assert isinstance(original.event, MessageEvent)
            event = await register_media(
                original.event, store, "main", original.event_id
            )
            assert event == await register_media(original.event, store, "main")
            segment = event.payload.segments[1]
            assert isinstance(segment, ForwardSegment)
            rid = segment.resource_id
            assert rid is not None
            meta = await store.metadata(rid)
            assert (
                meta.media_type,
                meta.origin.file_id,
                meta.status,
                meta.storage_key,
            ) == ("forward", "abc", "ready", None)
            await append(
                history,
                replace(original, event=event),
                message("46", ReplySegment("45"), TextSegment("收到")),
            )
            ctx = Context(3)
            text = to_text((await ctx.sync(history, KEY))[0])
            assert text.count("快看看这个[合并转发 #1][图片 #2]") == 2
            assert ctx.resources.resolve(1) == rid
        finally:
            await store.close()

    asyncio.run(scenario())


def test_forward_snapshot_limits_and_recall(history, tmp_path):
    from unittest.mock import AsyncMock

    from lunia.actor.forwards import ForwardConfig, TurnForwards
    from lunia.actor.media import register_media
    from lunia.core.events.models import ForwardSegment, RecordSegment, VideoSegment
    from lunia.core.providers.message import ForwardNode
    from lunia.resources.repository import ResourceRepository
    from lunia.resources.storage import LocalBlobStorage
    from lunia.resources.store import ResourceStore

    async def scenario():
        store = ResourceStore(
            repository=ResourceRepository(tmp_path / "r.db"),
            storage=LocalBlobStorage(tmp_path / "b"),
            allowed_hosts=("media.test",),
        )
        store._read_url = AsyncMock()
        await store.start()
        try:
            raw = message("1", ForwardSegment("outer"), TextSegment("[合并转发 #99]"))
            assert isinstance(raw.event, MessageEvent)
            event = await register_media(raw.event, store, "main", raw.event_id)
            await append(history, replace(raw, event=event))
            ctx = Context(3)
            await ctx.sync(history, KEY)
            provider = AsyncMock()
            provider.read_forward.return_value = (
                ForwardNode(
                    "外人",
                    (
                        TextSegment("/blocked"),
                        ImageSegment(None, "https://media.test/secret"),
                    ),
                ),
                ForwardNode(
                    "外人",
                    (
                        TextSegment("秘密"),
                        ImageSegment("base64://aW1n", "https://bad.test/file"),
                        RecordSegment(None, None, "C:/local"),
                        VideoSegment(None, None),
                        ForwardSegment("nested"),
                    ),
                ),
            )
            turn = TurnForwards(
                ctx,
                provider,
                store,
                ForwardConfig(max_depth=1),
                ActorPolicy(ignore_prefixes=["/"]),
            )
            assert not turn.select(Perceive(99))
            assert turn.select(Perceive(1))
            ctx.resources.temporary(["quote"])
            await append(history, message("2", ImageSegment(None, None, "stable")))
            await ctx.sync(history, KEY)
            block = await turn.project(ctx, {})
            assert (
                "/blocked" not in block
                and "秘密" in block
                and "[图片 #4]" in block
                and "[语音 #5]" in block
                and "[视频 #6]" in block
                and "[合并转发 #7]" in block
            )
            photo = ctx.resources.resolve(4)
            with pytest.raises(OSError):
                await store.materialize(photo)
            store._read_url.assert_not_awaited()
            assert turn.select(Perceive(7))
            assert "嵌套过深" in await turn.project(ctx, {})
            old = ctx.resources.snapshot()
            vision = TurnImages(ctx, raw)
            vision.images.update(turn.images)
            vision.select(Perceive(4))
            await append(history, recall("1"))
            await ctx.sync(history, KEY)
            assert "秘密" not in await turn.project(ctx, {})
            vision.refresh(ctx, turn.images)
            messages = []
            await vision.inject(messages, ctx, history, "")
            assert vision.source is None and "感知失败" in to_text(messages[-1])
            turn.close()
            assert old[4] == photo and ctx.resources.snapshot() == {
                2: "quote",
                3: "stable",
            }
            assert ctx.resources.temporary(["next"])["next"] == 1
            provider.read_forward.assert_awaited_once()
        finally:
            await store.close()

    asyncio.run(scenario())


def test_shared_image_after_recall_matches_cold_restore(history):
    async def run():
        photo = ImageSegment(None, None, "shared")
        first, second, last = (message(str(i), photo) for i in range(1, 4))
        note = EventEnvelope(
            ObservationEvent(
                "qq",
                "1",
                "private",
                "2",
                None,
                "1",
                "你",
                None,
                123,
                ObservationPayload("shared", "纸箱里的猫", last.event_id),
            ),
            "main",
        )
        await append(history, first, second, last, note)
        ctx = Context(2)
        await ctx.sync(history, KEY)
        assert last.event_id in ctx._notes
        await history.append(recall("3"))
        await ctx.sync(history, KEY)
        restored = Context(2)
        await restored.sync(history, KEY)
        assert ctx._notes == restored._notes == {second.event_id: {0: "纸箱里的猫"}}
        assert (await history.get(last.event_id)) == last

    asyncio.run(run())


def test_filtered_quote_never_registers_images(history):
    from unittest.mock import AsyncMock

    from lunia.core.providers import AdapterProviders

    async def run():
        anchor = message("1", ReplySegment("2"))
        await history.append(anchor)
        provider, resources = AsyncMock(), AsyncMock()
        provider.read_message.return_value = message(
            "2", ImageSegment(None, None), TextSegment("/hidden")
        ).event
        remote = RemoteQuotes(
            {"main": AdapterProviders(message=provider)},
            resources,
            policy=ActorPolicy(ignore_prefixes=["/"]),
        )
        assert (
            await remote.fetch(MessageKey(KEY, "2"), anchor.event_id, history) is None
        )
        resources.register_persistent.assert_not_called()

    asyncio.run(run())
