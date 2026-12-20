from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from lunia.core.actions.models import RecallAccepted, SendMessageResult
from lunia.core.actions.segments import OutboundSegment
from lunia.core.events.models import (
    ConversationType,
    MessageEvent,
    MessageSegment,
    RecallEvent,
)
from lunia.core.history.store import ConversationKey
from lunia.core.identity import MessageKey

type ForwardReader = Callable[[], tuple[ForwardNode, ...] | None]


@dataclass(frozen=True, slots=True)
class ForwardNode:
    sender: str
    segments: tuple[MessageSegment, ...]
    # 仅保留本次查询携带的子转发，按消息段位置延迟解析。
    embedded: Mapping[int, ForwardReader] = field(default_factory=dict, repr=False)


class MessageProvider(Protocol):
    """提供会话内的消息查询、发送和戳一戳能力。"""

    async def read_forward(
        self, key: ConversationKey, forward_id: str, *, max_nodes: int, max_chars: int
    ) -> tuple[ForwardNode, ...] | None: ...

    async def read_message(
        self, key: ConversationKey, message_id: str
    ) -> MessageEvent | None: ...

    async def send_message(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        segments: tuple[OutboundSegment, ...],
        *,
        account_id: str,
    ) -> SendMessageResult: ...

    async def resolve_private_recall(
        self, adapter_id: str, event: RecallEvent
    ) -> ConversationKey | None:
        """从已确认的发送记录定位自身私聊撤回通知。"""
        ...

    async def recall_message(self, target: MessageKey) -> RecallAccepted: ...

    async def send_poke(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
        *,
        account_id: str,
    ) -> None: ...
