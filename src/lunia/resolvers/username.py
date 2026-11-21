from dataclasses import replace

from lunia.core.cache import UserNameCache
from lunia.core.events.models import (
    ChatEvent,
    ConversationType,
    Platform,
    PokeEvent,
    RecallEvent,
)
from lunia.core.providers import UserProvider


def make_user_name_key(
    event: ChatEvent,
    user_id: str | None,
) -> tuple[Platform, str, ConversationType, str, str] | None:
    """从聊天事件中提取用户名称缓存键。"""

    if user_id is None:
        return None

    return (
        event.platform,
        event.account_id,
        event.conversation_type,
        event.conversation_id,
        user_id,
    )


class UserNameResolver:
    """补全聊天事件中的显示名称"""

    def __init__(
        self,
        cache: UserNameCache,
    ) -> None:
        self._cache = cache

    async def fetch_missing(self, event: ChatEvent, provider: UserProvider) -> None:
        """使用 Provider 查询缺失的用户昵称并更新缓存."""
        user_id = event.actor_id
        if user_id is None:
            return

        key = make_user_name_key(event, user_id)
        if key is None:
            return

        names = self._cache.get(key)
        if (
            names is not None
            and names["nickname"] is not None
            and names["alias"] is not None
        ):
            return

        result = await provider.get_user_name(
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
            user_id=user_id,
        )
        if result is None:
            return

        current = self._cache.get(key)

        nickname, alias = result
        nickname = nickname or None
        alias = alias or None

        self._cache.update(
            key,
            nickname=(
                nickname if current is None or current["nickname"] is None else None
            ),
            alias=(alias if current is None or current["alias"] is None else None),
        )

    def _get_names(
        self,
        event: ChatEvent,
        user_id: str | None,
    ) -> tuple[str | None, str | None] | None:
        """根据事件上下文查询指定用户的名称缓存。"""
        key = make_user_name_key(event, user_id)
        entry = self._cache.get(key) if key is not None else None
        return (entry["nickname"], entry["alias"]) if entry is not None else None

    def resolve(self, event: ChatEvent) -> ChatEvent:
        """学习当前事件提供的名称，补全事件涉及用户的名称。"""
        actor_key = make_user_name_key(event, event.actor_id)
        if actor_key is not None:
            self._cache.update(
                actor_key,
                nickname=event.actor_name,
                alias=event.actor_alias,
            )

            actor_names = self._cache.get(actor_key)
            if actor_names is not None:
                event = replace(
                    event,
                    actor_name=actor_names["nickname"],
                    actor_alias=actor_names["alias"],
                )

        if isinstance(event, PokeEvent):
            names = self._get_names(event, event.payload.target_id)
            if names is not None:
                target_name, target_alias = names
                return replace(
                    event,
                    payload=replace(
                        event.payload,
                        target_name=target_name,
                        target_alias=target_alias,
                    ),
                )
        elif isinstance(event, RecallEvent):
            names = self._get_names(event, event.payload.sender_id)
            if names is not None:
                sender_name, sender_alias = names
                return replace(
                    event,
                    payload=replace(
                        event.payload,
                        sender_name=sender_name,
                        sender_alias=sender_alias,
                    ),
                )

        return event
