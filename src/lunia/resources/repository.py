import json
import time
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import aiosqlite

from .models import ResourceMetadata, ResourceOrigin

_SCHEMA = """
CREATE TABLE IF NOT EXISTS resources (
    id TEXT PRIMARY KEY NOT NULL,
    media_type TEXT NOT NULL,
    origin TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','ready','failed')),
    created_at INTEGER NOT NULL,
    mime_type TEXT,
    filename TEXT,
    size INTEGER,
    storage_key TEXT,
    error TEXT,
    event_id TEXT,
    segment_index INTEGER,
    message_key TEXT UNIQUE,
    staged BLOB,
    UNIQUE(event_id, segment_index)
);
CREATE INDEX IF NOT EXISTS resources_status ON resources(status);
"""
_FIELDS = "id,media_type,origin,source_kind,status,created_at,mime_type,filename,size,storage_key,error"


def _metadata(row: aiosqlite.Row) -> ResourceMetadata:
    fields = dict(row)
    fields["origin"] = ResourceOrigin(**json.loads(fields["origin"]))
    return ResourceMetadata(**fields)


class ResourceRepository:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._db: aiosqlite.Connection | None = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Resource repository not started")
        return self._db

    async def start(self) -> None:
        if self._db is not None:
            return
        if self.path.resolve() != self.path.absolute():
            raise ValueError("Redirected resource database")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = await aiosqlite.connect(self.path, isolation_level=None)
        try:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA journal_mode=WAL")
            await db.executescript(_SCHEMA)
        except BaseException:
            await db.close()
            raise
        self._db = db

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    async def register(
        self,
        origin: ResourceOrigin,
        media_type: str,
        source_kind: str,
        mime_type: str | None = None,
        filename: str | None = None,
        staged: bytes | None = None,
    ) -> ResourceMetadata:
        identity = (
            origin.platform,
            origin.account_id,
            origin.conversation_type,
            origin.conversation_id,
            origin.message_id,
        )
        index = origin.segment_index
        message_key = (
            json.dumps((*identity, index))
            if all(identity) and index is not None
            else None
        )
        if origin.forward_parent is not None:
            message_key = json.dumps(
                (
                    "forward",
                    origin.adapter_id,
                    origin.forward_parent,
                    origin.forward_node,
                    index,
                )
            )
        resource_id = f"res_{uuid4().hex}"
        async with self.db.execute(
            """INSERT INTO resources
            (id,media_type,origin,source_kind,status,created_at,mime_type,filename,
             event_id,segment_index,message_key,staged)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT DO NOTHING""",
            (
                resource_id,
                media_type,
                json.dumps(asdict(origin)),
                source_kind,
                "ready" if source_kind == "structured" else "pending",
                time.time_ns() // 1_000_000,
                mime_type,
                filename,
                origin.event_id,
                index,
                message_key,
                staged,
            ),
        ) as cursor:
            if cursor.rowcount:
                return await self.get(resource_id)
        async with self.db.execute(
            f"SELECT {_FIELDS} FROM resources WHERE (event_id=? AND segment_index=?) OR message_key=?",
            (origin.event_id, index, message_key),
        ) as cursor:
            rows = list(await cursor.fetchall())
        if len(rows) != 1:
            raise ValueError("Conflicting resource identity")
        return _metadata(rows[0])

    async def get(self, resource_id: str) -> ResourceMetadata:
        async with self.db.execute(
            f"SELECT {_FIELDS} FROM resources WHERE id=?", (resource_id,)
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            raise KeyError(resource_id)
        return _metadata(row)

    async def staged_bytes(self, resource_id: str) -> bytes:
        async with self.db.execute(
            "SELECT staged FROM resources WHERE id=?", (resource_id,)
        ) as cursor:
            row = await cursor.fetchone()
        if row is None or row[0] is None:
            raise FileNotFoundError(resource_id)
        return row[0]

    async def pending(self, after: int) -> tuple[int, str] | None:
        async with self.db.execute(
            "SELECT rowid,id FROM resources WHERE status='pending' AND rowid>? ORDER BY rowid LIMIT 1",
            (after,),
        ) as cursor:
            row = await cursor.fetchone()
        return (row[0], row[1]) if row else None

    async def retry_failed(self) -> None:
        await self.db.execute(
            "UPDATE resources SET status='pending',error=NULL WHERE status='failed' AND source_kind!='unavailable'"
        )

    async def prepare(self, resource_id: str, size: int, mime_type: str | None) -> None:
        await self.db.execute(
            "UPDATE resources SET size=?,mime_type=? WHERE id=?",
            (size, mime_type, resource_id),
        )

    async def ready(
        self, resource_id: str, key: str, size: int, mime_type: str | None
    ) -> None:
        await self.db.execute(
            """UPDATE resources SET status='ready',storage_key=?,size=?,mime_type=?,
            staged=NULL,error=NULL WHERE id=?""",
            (key, size, mime_type, resource_id),
        )

    async def failed(self, resource_id: str, reason: str) -> None:
        await self.db.execute(
            "UPDATE resources SET status='failed',error=? WHERE id=?",
            (reason, resource_id),
        )
