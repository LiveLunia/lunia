from dataclasses import replace

from lunia.core.cache import ConversationCache
from lunia.core.events.models import ChatEvent


class ConversationResolver:
    """补全聊天事件中的会话名称"""

    def __init__(self, cache: ConversationCache) -> None:
        self._cache = cache

    def resolve(self, event: ChatEvent) -> ChatEvent:
        """记录已知会话名称，或返回补全会话名称后的事件。"""
        key = (
            event.platform,
            event.account_id,
            event.conversation_type,
            event.conversation_id,
        )
        if event.conversation_name is not None:
            self._cache.update(key, event.conversation_name)
            return event

        name = self._cache.get(key)
        return replace(event, conversation_name=name) if name is not None else event
