import json
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import aiosqlite

from lunia.core.identity import ConversationKey
from lunia.logging import get_logger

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


def _key(origin: ResourceOrigin) -> str | None:
    scope = (
        origin.platform,
        origin.adapter_id,
        origin.account_id,
        origin.conversation_type,
        origin.conversation_id,
    )
    index = origin.segment_index
    if (
        not all(isinstance(v, str) and v.strip() for v in scope)
        or type(index) is not int
        or index < 0
    ):
        return None
    if origin.forward_parent is not None:
        if (
            not isinstance(origin.forward_parent, str)
            or not origin.forward_parent
            or type(origin.forward_node) is not int
            or origin.forward_node < 0
        ):
            return None
        return json.dumps(
            ("forward", *scope, origin.forward_parent, origin.forward_node, index)
        )
    if not isinstance(origin.message_id, str) or not origin.message_id.strip():
        return None
    return json.dumps((*scope, origin.message_id, index))


async def _upgrade(db: aiosqlite.Connection, path: Path) -> None:
    (row,) = await db.execute_fetchall("PRAGMA user_version")
    version = row[0]
    if version == 1:
        return
    if version:
        raise ValueError("Unsupported resource database version")
    await db.execute("BEGIN IMMEDIATE")
    keys: dict[str, str | None] = {}
    parents: dict[str, tuple[str, ConversationKey]] = {}
    scopes: dict[str, ConversationKey] = {}
    if not await db.execute_fetchall(
        "SELECT 1 FROM sqlite_master WHERE name='resources'"
    ):
        for statement in _SCHEMA.split(";"):
            if statement.strip():
                await db.execute(statement)
    else:
        async with db.execute(
            "SELECT id,origin,segment_index,event_id FROM resources"
        ) as cursor:
            async for rid, raw, index, eid in cursor:
                keys[rid] = None
                try:
                    origin = ResourceOrigin(**json.loads(raw))
                    if origin.segment_index != index or origin.event_id != eid:
                        continue
                    keys[rid] = _key(origin)
                    scopes[rid] = origin.scope
                    if isinstance(origin.forward_parent, str) and origin.forward_parent:
                        parents[rid] = (origin.forward_parent, origin.scope)
                except ValueError, TypeError:
                    continue
    counts = Counter(keys.values())
    bad = {rid for rid, k in keys.items() if not k or counts[k] > 1}
    for rid in parents:
        seen = set()
        current = rid
        while current in parents:
            parent, scope = parents[current]
            if parent in seen or parent in bad or scopes.get(parent) != scope:
                bad.add(rid)
                break
            seen.add(parent)
            current = parent
    if keys:
        backup = path.with_name(f"{path.name}.pre-scope-{uuid4().hex}.bak")
        backup.touch(mode=0o600, exist_ok=False)
        async with (
            aiosqlite.connect(path) as source,
            aiosqlite.connect(backup) as target,
        ):
            await source.backup(target)
    try:
        await db.execute(
            "CREATE TABLE resource_quarantine(id TEXT PRIMARY KEY,old_key TEXT,old_event TEXT)"
        )
        await db.executemany(
            "INSERT INTO resource_quarantine SELECT id,message_key,event_id FROM resources WHERE id=?",
            ((rid,) for rid in bad),
        )
        if keys:
            await db.execute("UPDATE resources SET message_key=NULL")
            await db.execute(
                "UPDATE resources SET event_id=NULL WHERE id IN (SELECT id FROM resource_quarantine)"
            )
            await db.executemany(
                "UPDATE resources SET message_key=? WHERE id=?",
                ((k, rid) for rid, k in keys.items() if rid not in bad),
            )
        await db.execute("PRAGMA user_version=1")
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    if bad:
        get_logger(__name__).warning("已隔离来源不明或冲突的旧资源 count=%d", len(bad))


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
            await _upgrade(db, self.path)
            await db.execute("PRAGMA journal_mode=WAL")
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
        index = origin.segment_index
        message_key = _key(origin)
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
        existing = _metadata(rows[0])
        if existing.origin.scope != origin.scope or (
            message_key and _key(existing.origin) != message_key
        ):
            raise ValueError("Conflicting resource scope")
        return existing

    async def get(self, resource_id: str) -> ResourceMetadata:
        async with self.db.execute(
            f"SELECT {_FIELDS} FROM resources WHERE id=? AND id NOT IN (SELECT id FROM resource_quarantine)",
            (resource_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            raise KeyError(resource_id)
        return _metadata(row)

    async def staged_bytes(self, resource_id: str) -> bytes:
        async with self.db.execute(
            "SELECT staged FROM resources WHERE id=? AND id NOT IN (SELECT id FROM resource_quarantine)",
            (resource_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None or row[0] is None:
            raise FileNotFoundError(resource_id)
        return row[0]

    async def pending(self, after: int) -> tuple[int, str] | None:
        async with self.db.execute(
            "SELECT rowid,id FROM resources WHERE status='pending' AND id NOT IN (SELECT id FROM resource_quarantine) AND rowid>? ORDER BY rowid LIMIT 1",
            (after,),
        ) as cursor:
            row = await cursor.fetchone()
        return (row[0], row[1]) if row else None

    async def retry_failed(self) -> None:
        await self.db.execute(
            "UPDATE resources SET status='pending',error=NULL WHERE status='failed' AND id NOT IN (SELECT id FROM resource_quarantine) AND source_kind!='unavailable'"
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
