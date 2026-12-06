from dataclasses import replace

from lunia.core.cache import ConversationCache
from lunia.core.events.models import ChatEvent, ConversationType, Platform
from lunia.core.providers import ConversationProvider
from lunia.logging import get_logger

logger = get_logger(__name__)


def make_conversation_key(
    event: ChatEvent,
) -> tuple[
    Platform,
    str,  # account_id
    ConversationType,
    str,  # conversation_id
]:
    """从聊天事件中提取会话昵称缓存键"""

    return (
        event.platform,
        event.account_id,
        event.conversation_type,
        event.conversation_id,
    )


class ConversationResolver:
    """结合事件字段、TTL 缓存与 ConversationProvider 补全非私聊会话名称。"""

    def __init__(self, cache: ConversationCache) -> None:
        self._cache = cache

    async def fetch_missing(
        self,
        event: ChatEvent,
        provider: ConversationProvider,
    ) -> None:
        """仅在非私聊会话名称缺失时向 Provider 补查并回填缓存。

        失败或空白不写负缓存；回写前复检缓存，避免覆盖并发期间学到的新名称。
        """
        if event.conversation_type == "private":
            return

        conversation_id = event.conversation_id
        if conversation_id is None:
            return

        key = make_conversation_key(event)
        if key is None:
            return

        self._cache.update(key, name=event.conversation_name)

        name = self._cache.get(key)
        if name is not None:
            return

        try:
            result = await provider.get_conversation_name(
                conversation_type=event.conversation_type,
                conversation_id=conversation_id,
            )
        except Exception:
            logger.warning(
                "查询会话名称失败: conversation_id=%s", conversation_id, exc_info=True
            )
            return

        if self._cache.get(key) is None:
            self._cache.update(key, name=result)

    def resolve(self, event: ChatEvent) -> ChatEvent:
        """记录已知会话名称，或返回补全会话名称后的事件。"""
        key = make_conversation_key(event)
        event_name = event.conversation_name
        if event_name and event_name.strip():
            self._cache.update(key, event_name)
            return event

        name = self._cache.get(key)
        return replace(event, conversation_name=name) if name != event_name else event
