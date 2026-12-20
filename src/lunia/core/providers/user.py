from typing import Protocol

from lunia.core.events.models import ConversationType


class UserProvider(Protocol):
    """查询用户昵称和当前会话中的别名。"""

    async def get_user_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
    ) -> tuple[str | None, str | None] | None: ...
