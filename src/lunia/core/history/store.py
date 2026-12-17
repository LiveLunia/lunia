"""基于 SQLite 的持久化事件历史存储。"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from lunia.core.events.codec import decode_event, encode_event
from lunia.core.events.models import EventEnvelope, parse_event_id


@dataclass(frozen=True, slots=True)
class ConversationKey:
    adapter_id: str | None
    account_id: str
    conversation_type: str
    conversation_id: str

    @classmethod
    def of(cls, envelope: EventEnvelope) -> ConversationKey:
        event = envelope.event
        return cls(
            envelope.adapter_id,
            event.account_id,
            event.conversation_type,
            event.conversation_id,
        )


# 表只追加，索引末尾隐含的 rowid 即进程内同步游标。旧库直接建立表达式索引。
_SCOPE = """
json_extract(data, '$.adapter_id'),
json_extract(data, '$.event.account_id'),
json_extract(data, '$.event.conversation_type'),
json_extract(data, '$.event.conversation_id')
"""
_MATCH = f"({_SCOPE}) IS (?, ?, ?, ?)"
_MESSAGE_ID = "json_extract(data, '$.event.payload.message_id')"
_SELF = "json_extract(data, '$.event.actor_id') = json_extract(data, '$.event.account_id') AND json_extract(data, '$.event.kind') = 'chat.message'"

_SCHEMA = f"""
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

CREATE INDEX IF NOT EXISTS idx_events_conversation ON events ({_SCOPE});
CREATE INDEX IF NOT EXISTS idx_events_self_message ON events ({_SCOPE}, {_MESSAGE_ID}) WHERE {_SELF};
"""


class HistoryStore:
    """基于 SQLite（aiosqlite）的追加式事件历史存储。

    以 EventEnvelope 为存取单位，仅追加不覆盖；读写前须先调用 start()，
    未启动或已 close() 时执行读写会抛出 RuntimeError。
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._db: aiosqlite.Connection | None = None
        self._lifecycle_lock = asyncio.Lock()

    def _require_db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("HistoryStore is not started")

        return self._db

    async def start(self) -> None:
        """打开连接、启用 WAL 并初始化表结构；受锁保护且幂等，关闭后可重启。"""
        async with self._lifecycle_lock:
            if self._db is not None:
                return

            self._path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            # 开启自动提交，单条追加写入直接落盘，不维护跨语句事务。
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
        """关闭当前 SQLite 连接；受锁保护且幂等。"""
        async with self._lifecycle_lock:
            if self._db is None:
                return

            await self._db.close()
            self._db = None

    async def append(self, envelope: EventEnvelope) -> None:
        """追加写入单条事件信封。

        以 event_id 为主键，重复写入会抛出 sqlite3.IntegrityError 且不覆盖原记录。
        """
        db = self._require_db()

        # 存为 16 字节 UUIDv7 BLOB，缩小索引体积并保持按字节有序。
        event_id = parse_event_id(envelope.event_id).bytes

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

    async def has_self_message(self, key: ConversationKey, message_id: str) -> bool:
        # 单次提交查询和取行，超时取消时无需再异步等待游标关闭。
        rows = await self._require_db().execute_fetchall(
            f"SELECT 1 FROM events WHERE {_MATCH} AND {_SELF} AND {_MESSAGE_ID} = ? LIMIT 1",
            (
                key.adapter_id,
                key.account_id,
                key.conversation_type,
                key.conversation_id,
                message_id,
            ),
        )
        return bool(rows)

    async def conversation(
        self,
        key: ConversationKey,
        *,
        after: int | None = None,
        before: int | None = None,
    ) -> list[tuple[int, EventEnvelope]]:
        """首次按入库倒序分页，提供 after 时按入库正序返回全部增量。"""
        params = (
            key.adapter_id,
            key.account_id,
            key.conversation_type,
            key.conversation_id,
        )
        sql = f"SELECT rowid, data FROM events WHERE {_MATCH}"
        if after is not None:
            sql += " AND rowid > ? ORDER BY rowid"
            params += (after,)
        else:
            if before is not None:
                sql += " AND rowid < ?"
                params += (before,)
            sql += " ORDER BY rowid DESC LIMIT 100"
        async with self._require_db().execute(sql, params) as cursor:
            return [(seq, decode_event(data)) for seq, data in await cursor.fetchall()]

    async def get(self, event_id: str) -> EventEnvelope | None:
        """按 event_id 查询单条事件信封，不存在时返回 None；ID 非法时抛出 ValueError。"""
        db = self._require_db()

        uid = parse_event_id(event_id).bytes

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
        """查询最近至多 limit 条事件，按 (created_at, event_id) 从旧到新返回。

        指定 category 时先按 event.kind 一级前缀（如 "chat"）过滤再截断；
        limit 须为正整数，否则抛出 ValueError。
        """
        # 精确校验 int 类型以排除 bool。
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
