"""基于 SQLite 的持久化事件历史存储。"""

import asyncio
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import aiosqlite

from lunia.core.actions.ledger import Ledger
from lunia.core.events.codec import decode_event, encode_event
from lunia.core.events.models import EventEnvelope, parse_event_id
from lunia.core.identity import ConversationKey as ConversationKey


@dataclass(frozen=True, slots=True)
class MessageLookup:
    status: Literal["found", "missing", "recalled", "ambiguous"]
    envelope: EventEnvelope | None = None


# 表只追加，索引末尾隐含的 rowid 即进程内同步游标。旧库直接建立表达式索引。
_SCOPE = """
json_extract(data, '$.adapter_id'),
json_extract(data, '$.event.account_id'),
json_extract(data, '$.event.conversation_type'),
json_extract(data, '$.event.conversation_id')
"""
_MATCH = f"({_SCOPE}) IS (?, ?, ?, ?) AND json_extract(data,'$.event.platform') = ?"
_MESSAGE_ID = "json_extract(data, '$.event.payload.message_id')"
_RESOURCE_ID = "json_extract(data, '$.event.payload.resource_id')"
_OBSERVATION = "json_extract(data, '$.event.kind') = 'actor.observation'"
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
CREATE INDEX IF NOT EXISTS idx_events_message ON events ({_SCOPE}, {_MESSAGE_ID});
CREATE INDEX IF NOT EXISTS idx_events_account_message ON events (
    json_extract(data, '$.adapter_id'), json_extract(data, '$.event.account_id'), {_MESSAGE_ID}
);
CREATE INDEX IF NOT EXISTS idx_events_self_message ON events ({_SCOPE}, {_MESSAGE_ID}) WHERE {_SELF};
CREATE INDEX IF NOT EXISTS idx_events_observation ON events ({_SCOPE}, {_RESOURCE_ID}) WHERE {_OBSERVATION};
"""


class HistoryUnavailable(RuntimeError):
    """运行时无法使用共享历史存储。"""


HISTORY_FAILURES = (HistoryUnavailable, sqlite3.Error)


class HistoryStore:
    """基于 SQLite（aiosqlite）的追加式事件历史存储。

    以 EventEnvelope 为存取单位，仅追加不覆盖；读写前须先调用 start()，
    未启动或已 close() 时执行读写会抛出 RuntimeError。
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self.ledger: Ledger | None = None
        self._db: aiosqlite.Connection | None = None
        self._lifecycle_lock = asyncio.Lock()

    def _require_db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise HistoryUnavailable("HistoryStore is not started")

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
                ledger = Ledger(db)
                await ledger.start()
                self.ledger = ledger
            except BaseException:
                await db.close()
                raise

            self._db = db

    async def close(self) -> None:
        """关闭当前 SQLite 连接；受锁保护且幂等。"""
        async with self._lifecycle_lock:
            if self._db is None:
                return

            if self.ledger:
                await asyncio.gather(*self.ledger.writes)
                self.ledger = None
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

        if self.ledger:
            await self.ledger.acknowledge(envelope)

    async def lookup_message(
        self,
        key: ConversationKey,
        message_id: str,
        *,
        through: int | None = None,
        body: bool = True,
    ) -> MessageLookup:
        """同会话撤回优先。仅检查状态时不取回正文。"""
        db = self._require_db()
        params = (
            key.adapter_id,
            key.account_id,
            key.conversation_type,
            key.conversation_id,
            key.platform,
            message_id,
            through,
            through,
        )
        where = f"{_MATCH} AND {_MESSAGE_ID} = ? AND (? IS NULL OR rowid <= ?)"
        if await db.execute_fetchall(
            f"SELECT 1 FROM events WHERE {where} AND json_extract(data, '$.event.kind') = 'chat.recall' LIMIT 1",
            params,
        ):
            return MessageLookup("recalled")
        column = "data" if body else "1"
        rows = list(
            await db.execute_fetchall(
                f"SELECT {column} FROM events WHERE {where} AND json_extract(data, '$.event.kind') = 'chat.message' ORDER BY rowid LIMIT 2",
                params,
            )
        )
        if not rows:
            return MessageLookup("missing")
        if len(rows) > 1:
            return MessageLookup("ambiguous")
        return MessageLookup("found", decode_event(rows[0][0]) if body else None)

    async def recall_positions(
        self, key: ConversationKey, ids: set[str], *, through: int
    ) -> dict[str, int]:
        """指定消息首次撤回的入库位置，与当前 History 快照一致。"""
        if not ids:
            return {}
        rows = await self._require_db().execute_fetchall(
            f"""SELECT {_MESSAGE_ID}, MIN(rowid) FROM events
            WHERE {_MATCH} AND {_MESSAGE_ID} IN (SELECT value FROM json_each(?))
            AND json_extract(data,'$.event.kind')='chat.recall' AND rowid<=?
            GROUP BY {_MESSAGE_ID}""",
            (
                key.adapter_id,
                key.account_id,
                key.conversation_type,
                key.conversation_id,
                key.platform,
                json.dumps(sorted(ids)),
                through,
            ),
        )
        return {mid: pos for mid, pos in rows}

    async def message_positions(
        self, key: ConversationKey, mid: str, *, through: int, before: int
    ) -> tuple[int | None, int | None]:
        """返回唯一原消息和指定位置前最后一条已确认角色发言的入库位置。"""
        scope = (
            key.adapter_id,
            key.account_id,
            key.conversation_type,
            key.conversation_id,
            key.platform,
        )
        rows = await self._require_db().execute_fetchall(
            f"""SELECT
            (SELECT min(rowid) FROM events WHERE {_MATCH} AND {_MESSAGE_ID}=? AND rowid<=?
             AND json_extract(data,'$.event.kind')='chat.message' HAVING count(*)=1),
            (SELECT max(rowid) FROM events WHERE {_MATCH} AND {_SELF} AND rowid<?
             AND json_type(data,'$.lunia_sent')='true' AND trim({_MESSAGE_ID})!='')""",
            (*scope, mid, through, *scope, before),
        )
        ((original, last),) = rows
        return original, last

    async def unique_sent_private_message(
        self, adapter_id: str, account_id: str, message_id: str
    ) -> EventEnvelope | None:
        """没有对端字段时，先排除账号范围内全部冲突和已有撤回，再核对来源。"""
        if not adapter_id or not account_id or not message_id.strip():
            return None
        rows = list(
            await self._require_db().execute_fetchall(
                f"""SELECT data FROM events WHERE json_extract(data, '$.adapter_id') = ?
            AND json_extract(data, '$.event.platform') = 'qq' AND json_extract(data, '$.event.account_id') = ? AND {_MESSAGE_ID} = ?
            AND json_extract(data, '$.event.kind') IN ('chat.message', 'chat.recall')
            LIMIT 2""",
                (adapter_id, account_id, message_id),
            )
        )
        if len(rows) != 1:
            return None
        envelope = decode_event(rows[0][0])
        event = envelope.event
        if (
            not envelope.is_lunia_message
            or event.conversation_type != "private"
            or not event.conversation_id
            or event.conversation_id == account_id
        ):
            return None
        return envelope

    async def has_self_message(self, key: ConversationKey, message_id: str) -> bool:
        # 单次提交查询和取行，超时取消时无需再异步等待游标关闭。
        rows = await self._require_db().execute_fetchall(
            f"SELECT 1 FROM events WHERE {_MATCH} AND {_SELF} AND {_MESSAGE_ID} = ? LIMIT 1",
            (
                key.adapter_id,
                key.account_id,
                key.conversation_type,
                key.conversation_id,
                key.platform,
                message_id,
            ),
        )
        return bool(rows)

    async def latest_observations(
        self, key: ConversationKey, resource_ids: set[str], *, through: int
    ) -> dict[str, str]:
        rows = await self._require_db().execute_fetchall(
            f"""
            SELECT ids.value, (
                SELECT json_extract(data, '$.event.payload.description')
                FROM events
                WHERE {_MATCH} AND {_OBSERVATION} AND {_RESOURCE_ID} = ids.value
                  AND rowid <= ?
                ORDER BY rowid DESC LIMIT 1
            )
            FROM json_each(?) AS ids
            """,
            (
                key.adapter_id,
                key.account_id,
                key.conversation_type,
                key.conversation_id,
                key.platform,
                through,
                json.dumps(sorted(resource_ids)),
            ),
        )
        return {
            rid: description for rid, description in rows if description is not None
        }

    async def cursor(self) -> int:
        """仅追加的事件表当前已提交上界，供锁外组装快照。"""
        rows = await self._require_db().execute_fetchall(
            "SELECT coalesce(max(rowid),0) FROM events"
        )
        return next(iter(rows))[0]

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
            key.platform,
        )
        sql = f"SELECT rowid, data FROM events WHERE {_MATCH}"
        if before is not None:
            sql += " AND rowid < ?"
            params += (before,)
        if after is not None:
            sql += " AND rowid > ? ORDER BY rowid"
            params += (after,)
        else:
            sql += " ORDER BY rowid DESC LIMIT 100"
        async with self._require_db().execute(sql, params) as cursor:
            return [(seq, decode_event(data)) for seq, data in await cursor.fetchall()]

    async def get(
        self, event_id: str, *, through: int | None = None
    ) -> EventEnvelope | None:
        """按 event_id 查询单条事件信封，不存在时返回 None；ID 非法时抛出 ValueError。"""
        db = self._require_db()

        uid = parse_event_id(event_id).bytes

        async with db.execute(
            """
            SELECT data FROM events
            WHERE event_id = ? AND (? IS NULL OR rowid <= ?)
            """,
            (uid, through, through),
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
