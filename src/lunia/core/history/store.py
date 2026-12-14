import asyncio
from pathlib import Path
from uuid import UUID

import aiosqlite

from lunia.core.events.codec import decode_event, encode_event
from lunia.core.events.models import EventEnvelope

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id BLOB PRIMARY KEY NOT NULL,
    created_at INTEGER NOT NULL,
    category TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_created_at
ON events (created_at, event_id);

CREATE INDEX IF NOT EXISTS idx_events_category_created_at
ON events (category, created_at, event_id);
"""


class HistoryStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._db: aiosqlite.Connection | None = None
        self._lifecycle_lock = asyncio.Lock()

    def _require_db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("HistoryStore is not started")

        return self._db

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._db is not None:
                return

            self._path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            db = await aiosqlite.connect(
                self._path,
                isolation_level=None,
            )

            try:
                await db.execute("PRAGMA journal_mode=WAL")
                await db.executescript(_SCHEMA)
            except BaseException:
                await db.close()
                raise

            self._db = db

    async def close(self) -> None:
        async with self._lifecycle_lock:
            if self._db is None:
                return

            await self._db.close()
            self._db = None

    async def append(self, envelope: EventEnvelope) -> None:
        db = self._require_db()

        event_id = UUID(envelope.event_id.removeprefix("evt_")).bytes

        category = envelope.event.kind.split(".", 1)[0]
        data = encode_event(envelope)

        async with db.execute(
            """
            INSERT INTO events (
                event_id, created_at, category, data
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                event_id,
                envelope.created_at,
                category,
                data,
            ),
        ):
            pass

    async def get(self, event_id: str) -> EventEnvelope | None:
        db = self._require_db()

        uid = UUID(event_id.removeprefix("evt_")).bytes

        async with db.execute(
            """
            SELECT data FROM events
            WHERE event_id = ?
            """,
            (uid,),
        ) as cursor:
            row = await cursor.fetchone()

        if row is None:
            return None

        return decode_event(row[0])

    async def recent(
        self,
        limit: int = 100,
        *,
        category: str | None = None,
    ) -> list[EventEnvelope]:
        if type(limit) is not int or limit <= 0:
            raise ValueError("limit must be a positive integer")

        db = self._require_db()

        if category is None:
            sql = """
                SELECT data FROM events
                ORDER BY created_at DESC, event_id DESC
                LIMIT ?
            """
            params = (limit,)
        else:
            sql = """
                SELECT data FROM events
                WHERE category = ?
                ORDER BY created_at DESC, event_id DESC
                LIMIT ?
            """
            params = (category, limit)

        async with db.execute(sql, params) as cursor:
            rows = await cursor.fetchall()

        events = [decode_event(row[0]) for row in rows]
        events.reverse()

        return events
