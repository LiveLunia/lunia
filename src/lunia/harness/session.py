import asyncio
from dataclasses import dataclass, field

from lunia.core.events.models import ConversationType
from lunia.llm.models import Message

from .models import Turn


@dataclass(frozen=True, slots=True)
class SessionKey:
    """隔离会话历史与并发锁的三元组键，按 Adapter 实例与会话维度划分边界。"""

    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str


@dataclass(slots=True)
class Session:
    """单个会话的进程内状态，由完整 Turn 列表与串行保护锁组成。"""

    turns: list[Turn] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def get_messages(self) -> list[Message]:
        """按时间顺序展开全部已提交 Turn 中的消息，用于拼装模型上下文。"""
        messages: list[Message] = []
        for turn in self.turns:
            messages.extend(turn.messages)
        return messages


class SessionStore:
    """进程内会话仓库，按 SessionKey 管理 Session 实例（当前无持久化与过期淘汰）。"""

    def __init__(self) -> None:
        self._sessions: dict[SessionKey, Session] = {}

    def get_or_create(self, key: SessionKey) -> Session:
        """获取指定会话，不存在时延迟创建并缓存。"""
        if key not in self._sessions:
            self._sessions[key] = Session()

        return self._sessions[key]
