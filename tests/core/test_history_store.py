import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import patch
from uuid import UUID

import aiosqlite
import pytest

from lunia.core.events.codec import encode_event
from lunia.core.events.models import (
    EventEnvelope,
    JsonSegment,
    MessageEvent,
    MessagePayload,
    TextSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore


def _envelope(ms: int, sequence: int = 0) -> EventEnvelope:
    event = MessageEvent(
        platform="qq",
        account_id="1",
        conversation_type="group",
        conversation_id="10",
        conversation_name="测试群",
        actor_id="2",
        actor_name="小明",
        actor_alias=None,
        timestamp=123,
        payload=MessagePayload(
            str(sequence),
            (
                TextSegment("你好'); DROP TABLE events; --"),
                JsonSegment({"items": (1, True, None)}),
            ),
        ),
    )
    return EventEnvelope(
        event, adapter_id="main", event_id=f"evt_{ms:012x}70008000{sequence:012x}"
    )


@asynccontextmanager
async def _started(path: Path) -> AsyncIterator[HistoryStore]:
    store = HistoryStore(path)
    await store.start()
    try:
        yield store
    finally:
        await store.close()


def test_lifecycle_and_persistence(tmp_path: Path) -> None:
    async def scenario() -> None:
        path = tmp_path / "nested" / "history" / "events.db"
        envelope = _envelope(1_700_000_000_000, 42)
        store = HistoryStore(path)
        try:
            await store.start()
            assert path.is_file()
            assert await store.recent() == []
            await store.append(envelope)
            await store.start()
            assert await store.get(envelope.event_id) == envelope
            assert await store.get(_envelope(1).event_id) is None
        finally:
            await store.close()
            await store.close()

        with closing(sqlite3.connect(path)) as db:
            row = db.execute(
                "SELECT typeof(event_id), event_id, created_at, category FROM events"
            ).fetchone()
            uid = UUID(envelope.event_id.removeprefix("evt_"))
            assert row == ("blob", uid.bytes, uid.time, "chat")

        await store.start()
        try:
            assert await store.get(envelope.event_id) == envelope
            assert await store.recent() == [envelope]
        finally:
            await store.close()

    asyncio.run(scenario())


def test_failed_initialization_closes_connection(tmp_path: Path) -> None:
    async def scenario() -> None:
        path = tmp_path / "history.db"
        path.write_bytes(b"not a SQLite database")
        store = HistoryStore(path)
        connection = aiosqlite.connect(path, isolation_level=None)
        with patch.object(aiosqlite, "connect", return_value=connection):
            with pytest.raises(sqlite3.DatabaseError):
                await store.start()
        with pytest.raises(ValueError):
            await connection.execute("SELECT 1")
        with pytest.raises(RuntimeError, match="not started"):
            await store.recent()

    asyncio.run(scenario())


def test_get_requires_canonical_uuid7_event_id(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _started(tmp_path / "events.db") as store:
            envelope = _envelope(1_700_000_000_000)
            await store.append(envelope)
            uid = UUID(envelope.event_id.removeprefix("evt_"))
            for invalid in (None, 123, uid, uid.bytes):
                with pytest.raises(TypeError):
                    await store.get(cast(str, invalid))
            for invalid_id in (
                uid.hex,
                f"evt_{uid}",
                f"evt_{uid.hex.upper()}",
                f"msg_{uid.hex}",
                envelope.event_id + "\n",
                "evt_018bcfe5680040008000000000000000",
                "evt_018bcfe5680070000000000000000000",
            ):
                with pytest.raises(ValueError):
                    await store.get(invalid_id)

    asyncio.run(scenario())


def test_concurrent_start_opens_one_connection(tmp_path: Path) -> None:
    async def scenario() -> None:
        store = HistoryStore(tmp_path / "events.db")
        try:
            with patch.object(aiosqlite, "connect", wraps=aiosqlite.connect) as connect:
                await asyncio.gather(store.start(), store.start())
                connect.assert_called_once()
        finally:
            await store.close()

    asyncio.run(scenario())


def test_operations_require_started_store(tmp_path: Path) -> None:
    async def scenario() -> None:
        store = HistoryStore(tmp_path / "events.db")
        envelope = _envelope(1)
        for previously_started in (False, True):
            if previously_started:
                await store.start()
                await store.close()
            with pytest.raises(RuntimeError, match="not started"):
                await store.append(envelope)
            with pytest.raises(RuntimeError, match="not started"):
                await store.get(envelope.event_id)
            with pytest.raises(RuntimeError, match="not started"):
                await store.recent()

    asyncio.run(scenario())


def test_recent_orders_and_filters_before_limiting(tmp_path: Path) -> None:
    async def scenario() -> None:
        path = tmp_path / "events.db"
        first, second, third, last = (
            _envelope(1, 9),
            _envelope(2, 1),
            _envelope(2, 2),
            _envelope(3),
        )
        async with _started(path) as store:
            for item in (third, last, second, first):
                await store.append(item)
            assert await store.recent(3) == [second, third, last]
            assert await store.recent(2) == [third, last]

            # 当前事件模型只有 chat，单独调整最新一行的分类以验证筛选顺序。
            with closing(sqlite3.connect(path, autocommit=True)) as db:
                db.execute(
                    "UPDATE events SET category = 'other' WHERE created_at = ?",
                    (last.created_at,),
                )
            assert await store.recent(2, category="chat") == [second, third]
            assert await store.recent(category="other") == [last]
            assert await store.recent(category="chat.message") == []

    asyncio.run(scenario())


def test_query_inputs_cannot_change_sql(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _started(tmp_path / "events.db") as store:
            envelope = _envelope(1)
            await store.append(envelope)
            assert await store.recent(category="chat' OR 1=1 --") == []
            with pytest.raises(ValueError):
                await store.get(envelope.event_id + "' OR 1=1 --")
            for limit in (0, -1, True, 1.5, "1; DROP TABLE events; --"):
                with pytest.raises(ValueError, match="positive integer"):
                    await store.recent(cast(int, limit))
            assert await store.recent() == [envelope]

    asyncio.run(scenario())


def test_duplicate_does_not_overwrite_or_break_writes(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _started(tmp_path / "events.db") as store:
            original = _envelope(1)
            await store.append(original)
            with pytest.raises(sqlite3.IntegrityError):
                await store.append(replace(original, adapter_id="other"))
            assert await store.get(original.event_id) == original
            next_event = _envelope(2)
            await store.append(next_event)
            assert await store.recent() == [original, next_event]

    asyncio.run(scenario())


def test_concurrent_reads_and_writes(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _started(tmp_path / "events.db") as store:
            events = [_envelope(i) for i in range(105)]

            await store.append(events[0])

            async def round_trip(item: EventEnvelope) -> None:
                if item.created_at % 2:
                    assert await store.get(events[0].event_id) == events[0]
                await store.append(item)
                assert await store.get(item.event_id) == item

            await asyncio.gather(*(round_trip(item) for item in reversed(events[1:])))
            assert await store.recent() == events[-100:]
            assert await store.recent(105) == events

    asyncio.run(scenario())


def test_legacy_conversation_cursor_tracks_insertion_order(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    original = _envelope(500)
    key = ConversationKey.of(original)
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "CREATE TABLE events (event_id BLOB PRIMARY KEY NOT NULL, created_at INTEGER NOT NULL, category TEXT NOT NULL, data TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO events VALUES (?, ?, 'chat', ?)",
            (
                bytes.fromhex(original.event_id[4:]),
                original.created_at,
                encode_event(original),
            ),
        )
        db.commit()

    async def scenario() -> None:
        async with _started(path) as history:
            assert await history.get(original.event_id) == original
            ((cursor, saved),) = await history.conversation(key)
            assert saved == original
            for field, value in (
                ("account_id", "9"),
                ("conversation_id", "11"),
                ("conversation_type", "private"),
            ):
                await history.append(
                    EventEnvelope(replace(original.event, **{field: value}), "main")
                )
            await history.append(EventEnvelope(original.event, "other"))
            late = _envelope(100)
            await history.append(late)
            ((next_cursor, saved),) = await history.conversation(key, after=cursor)
            assert saved == late
            assert await history.conversation(key, after=next_cursor) == []

    asyncio.run(scenario())


def test_platform_is_part_of_conversation_identity(tmp_path):
    async def run():
        history = HistoryStore(tmp_path / "history.db")
        await history.start()
        try:
            one = _envelope(100)
            other = replace(_envelope(101), event=replace(one.event, platform="web"))
            for e in (one, other):
                await history.append(e)
            for e in (one, other):
                key = ConversationKey.of(e)
                assert (await history.lookup_message(key, "0")).envelope == e
                assert [row[1] for row in await history.conversation(key, after=0)] == [
                    e
                ]
        finally:
            await history.close()

    asyncio.run(run())


def test_durable_action_receipts_and_scoped_unknown(tmp_path):
    from unittest.mock import AsyncMock

    from lunia.core.actions.errors import ActionRejectedError
    from lunia.core.actions.models import RecallMessage, SendMessage, SendMessageResult
    from lunia.core.events.delivery import DeliveryLog
    from lunia.core.events.models import RecallEvent, RecallPayload
    from lunia.core.identity import MessageKey
    from lunia.core.providers import AdapterProviders

    async def run():
        store = HistoryStore(tmp_path / "history.db")
        await store.start()
        try:
            original = _envelope(100, 1)
            assert isinstance(original.event, MessageEvent)
            sent = replace(
                original, event=replace(original.event, actor_id="1"), lunia_sent=True
            )
            send = SendMessage("main", "group", "10", (), account_id="1")
            provider = AsyncMock()
            providers = AdapterProviders(message=provider)
            provider.send_message.side_effect = [
                TimeoutError(),
                SendMessageResult("1", sent),
                ActionRejectedError(),
            ]
            ledger = store.ledger
            assert ledger

            async def phases():
                assert store.ledger
                return [
                    r[0]
                    for r in await store.ledger.db.execute_fetchall(
                        "SELECT phase FROM actions ORDER BY rowid"
                    )
                ]

            with pytest.raises(TimeoutError):
                await ledger.execute(send, providers)
            await ledger.execute(send, providers)
            with pytest.raises(ActionRejectedError):
                await ledger.execute(send, providers)
            await store.append(replace(sent, event_id=_envelope(101).event_id))
            assert await phases() == ["unknown", "awaiting_history", "failed"]
            log = DeliveryLog()
            log.on_gap = ledger.gap
            log.reject(sent)
            log.reject(sent, consumer=True)
            await store.close()
            await store.start()
            ledger = store.ledger
            assert ledger
            assert (
                len(list(await ledger.db.execute_fetchall("SELECT * FROM fact_gaps")))
                == 1
            )
            await store.append(sent)
            await ledger.acknowledge(sent)
            assert await phases() == ["unknown", "confirmed", "failed"]
            recall = RecallMessage("main", MessageKey.of(sent))
            provider.recall_message.side_effect = TimeoutError()
            with pytest.raises(TimeoutError):
                await ledger.execute(recall, providers)
            with pytest.raises(ActionRejectedError):
                await ledger.execute(recall, providers)
            provider.recall_message.assert_awaited_once()
            event = RecallEvent(
                platform="qq",
                account_id="1",
                conversation_type="group",
                conversation_id="10",
                conversation_name=None,
                actor_id="1",
                actor_name=None,
                actor_alias=None,
                timestamp=234,
                payload=RecallPayload("1", "1", None, None),
            )
            await store.append(EventEnvelope(event, "elsewhere"))
            assert (await phases())[-1] == "unknown"
            await store.append(EventEnvelope(event, "main"))
            assert (await phases())[-1] == "confirmed"
            await ledger.db.execute(
                "UPDATE actions SET phase='executing' WHERE kind='recall'"
            )
            await store.close()
            await store.start()
            assert (await phases())[-1] == "confirmed"
            assert provider.send_message.await_count == 3
        finally:
            await store.close()

    asyncio.run(run())
