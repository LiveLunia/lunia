from dataclasses import dataclass
from typing import Protocol

from lunia.core.actions.models import SendMessageResult
from lunia.core.events.models import ConversationType


class MessageProvider(Protocol):
    """提供会话中的消息发送和戳一戳能力。"""

    async def send_message(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        content: str,
    ) -> SendMessageResult: ...

    async def send_poke(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
    ) -> None: ...


class UserProvider(Protocol):
    """查询用户昵称和当前会话中的别名。"""

    async def get_user_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
    ) -> tuple[str | None, str | None] | None: ...


class ConversationProvider(Protocol):
    """查询群聊昵称和当前会话中的别名"""

    async def get_conversation_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
    ) -> str | None: ...


@dataclass(frozen=True, slots=True)
class AdapterProviders:
    """一个 Adapter 实例对上层提供的能力。"""

    message: MessageProvider | None = None
    user: UserProvider | None = None
    conversation: ConversationProvider | None = None
