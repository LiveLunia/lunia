"""角色 History 同库的行动状态。只记录标识，不保存请求或自动重试。"""

import asyncio
import json
from dataclasses import astuple
from uuid import uuid7

import aiosqlite

from lunia.core.events.models import EventEnvelope, MessageEvent, RecallEvent
from lunia.core.identity import ConversationKey
from lunia.core.providers import AdapterProviders
from lunia.logging import get_logger

from .errors import ActionRejectedError, CapabilityError
from .executor import ActionExecutor
from .models import Poke, RecallAccepted, RecallMessage, SendMessage, SendMessageResult

logger = get_logger(__name__)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS actions(
 id TEXT PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL,
 target TEXT, receipt TEXT, phase TEXT NOT NULL,
 after_seq INTEGER NOT NULL, created INTEGER NOT NULL, updated INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS open_recall ON actions(scope,target)
 WHERE kind='recall' AND phase NOT IN ('confirmed','failed');
CREATE INDEX IF NOT EXISTS open_receipt ON actions(scope,target,phase);
CREATE TABLE IF NOT EXISTS fact_gaps(
 event_id TEXT PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL,
 reason TEXT NOT NULL, created INTEGER NOT NULL
);
"""


def _scope(key: ConversationKey) -> str:
    return json.dumps(astuple(key), ensure_ascii=False, separators=(",", ":"))


# 不靠时间戳比对。只有行动开始之后写入的同域事实可核销。
_MATCH = """
 e.rowid > actions.after_seq AND
 json_array(json_extract(e.data,'$.adapter_id'),json_extract(e.data,'$.event.account_id'),
 json_extract(e.data,'$.event.conversation_type'),json_extract(e.data,'$.event.conversation_id'),
 json_extract(e.data,'$.event.platform'))=actions.scope AND
 json_extract(e.data,'$.event.payload.message_id')=actions.target AND
 json_extract(e.data,'$.event.actor_id')=json_extract(e.data,'$.event.account_id') AND
 ((actions.kind='speech' AND json_extract(e.data,'$.event.kind')='chat.message'
 AND json_type(e.data,'$.lunia_sent')='true' AND json_extract(e.data,'$.event_id')=actions.receipt)
 OR (actions.kind='recall' AND json_extract(e.data,'$.event.kind')='chat.recall'
 AND json_extract(e.data,'$.event.payload.sender_id')=json_extract(e.data,'$.event.account_id')))
"""
_CONFIRM = f"""UPDATE actions SET phase='confirmed',updated=unixepoch(),
 receipt=(SELECT json_extract(e.data,'$.event_id') FROM events e WHERE {_MATCH} ORDER BY e.rowid LIMIT 1)
 WHERE (phase='awaiting_history' OR (kind='recall' AND phase='unknown'))
 AND EXISTS(SELECT 1 FROM events e WHERE {_MATCH})"""


class Ledger:
    def __init__(self, db: aiosqlite.Connection):
        self.db = db
        self.writes: set[asyncio.Task[None]] = set()

    async def start(self):
        await self.db.executescript(_SCHEMA)
        await self.db.execute("""UPDATE actions SET phase=CASE phase WHEN 'pending' THEN 'failed' ELSE 'unknown' END,
        updated=unixepoch() WHERE phase IN ('pending','executing')""")
        await self.db.execute(_CONFIRM)
        (row,) = await self.db.execute_fetchall(
            "SELECT count(*) FROM actions WHERE phase IN ('unknown','awaiting_history')"
        )
        if row[0]:
            logger.warning("存在未决行动 count=%d，不自动重发", row[0])

    def gap(self, envelope: EventEnvelope, reason: str):
        args = (
            envelope.event_id,
            _scope(ConversationKey.of(envelope)),
            envelope.event.kind,
            reason,
        )
        logger.error("关键事件事实缺口 event_id=%s reason=%s", args[0], reason)

        async def write():
            try:
                await self.db.execute(
                    "INSERT OR IGNORE INTO fact_gaps VALUES(?,?,?,?,unixepoch())", args
                )
            except Exception as exc:
                logger.error(
                    "事实缺口写入失败 event_id=%s error_type=%s",
                    args[0],
                    type(exc).__name__,
                )

        task = asyncio.create_task(write())
        self.writes.add(task)
        task.add_done_callback(self.writes.discard)

    async def acknowledge(self, envelope: EventEnvelope):
        event = envelope.event
        if isinstance(event, RecallEvent) or (
            isinstance(event, MessageEvent) and envelope.is_lunia_message
        ):
            await self.db.execute(
                _CONFIRM + " AND scope=? AND target=?",
                (_scope(ConversationKey.of(envelope)), event.payload.message_id),
            )

    async def execute(
        self, action: SendMessage | RecallMessage | Poke, providers: AdapterProviders
    ):
        op = uuid7().hex
        if isinstance(action, RecallMessage):
            key = action.target.conversation
            target = action.target.message_id
            kind = "recall"
        else:
            key = ConversationKey(
                action.adapter_id,
                action.account_id,
                action.conversation_type,
                action.conversation_id,
            )
            kind = "speech" if isinstance(action, SendMessage) else "poke"
            target = action.user_id if isinstance(action, Poke) else None
        async with self.db.execute(
            """INSERT INTO actions VALUES(?,?,?,?,NULL,'pending',
            (SELECT coalesce(max(rowid),0) FROM events),unixepoch(),unixepoch()) ON CONFLICT DO NOTHING""",
            (op, _scope(key), kind, target),
        ) as cursor:
            if not cursor.rowcount:
                raise ActionRejectedError("该消息撤回结果未决，禁止重复撤回")

        async def phase(value: str, receipt: str | None = None):
            await self.db.execute(
                "UPDATE actions SET phase=?,target=?,receipt=?,updated=unixepoch() WHERE id=?",
                (value, target, receipt, op),
            )

        await phase("executing")
        try:
            result = await ActionExecutor.execute(action, providers)
        except CapabilityError, ActionRejectedError:
            await phase("failed")
            raise
        except BaseException:
            await phase("unknown")
            await self.db.execute(_CONFIRM + " AND id=?", (op,))
            raise
        receipt = None
        state = "unknown"
        if isinstance(action, Poke):
            state = "confirmed"
        elif (
            isinstance(action, RecallMessage)
            and isinstance(result, RecallAccepted)
            and result.target == action.target
        ):
            state = "awaiting_history"
        elif isinstance(action, SendMessage) and isinstance(result, SendMessageResult):
            target = result.message_id
            feedback = result.feedback
            if (
                target
                and feedback
                and feedback.is_lunia_message
                and isinstance(feedback.event, MessageEvent)
                and ConversationKey.of(feedback) == key
                and feedback.event.payload.message_id == target
            ):
                receipt = feedback.event_id
                state = "awaiting_history"
        await phase(state, receipt)
        if state != "confirmed":
            await self.db.execute(_CONFIRM + " AND id=?", (op,))
        return result
