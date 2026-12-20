from typing import Protocol

from lunia.core.events.models import ConversationType


class ConversationProvider(Protocol):
    """查询非私聊会话（如群聊）的展示名称。"""

    async def get_conversation_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
    ) -> str | None: ...
