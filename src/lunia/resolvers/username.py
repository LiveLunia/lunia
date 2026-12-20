from dataclasses import replace

from lunia.core.cache import UserNameCache
from lunia.core.events.models import (
    AtSegment,
    ChatEvent,
    ConversationType,
    MessageEvent,
    Platform,
    PokeEvent,
    RecallEvent,
)
from lunia.core.providers import UserProvider
from lunia.logging import get_logger

logger = get_logger(__name__)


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
    """结合事件字段、TTL 缓存与 UserProvider 补全用户显示名称，不原地修改原始事件。"""

    def __init__(
        self,
        cache: UserNameCache,
    ) -> None:
        self._cache = cache

    async def fetch_missing(self, event: ChatEvent, provider: UserProvider) -> None:
        """先学习事件字段并检查缓存，仅在昵称或别名缺失时向 Provider 补查。

        空字段写入 `""` 作负缓存；回写前复检缓存，避免覆盖并发期间学到的新名称。
        """
        if event.actor_id:
            await self._fetch(event, provider, event.actor_id)
        if isinstance(event, MessageEvent) and event.conversation_type == "group":
            targets = dict.fromkeys(
                s.target_id
                for s in event.payload.segments
                if isinstance(s, AtSegment) and s.target_id and s.target_id != "all"
            )
            for target in list(targets)[:10]:
                if target != event.actor_id:
                    await self._fetch(event, provider, target)

    async def _fetch(
        self, event: ChatEvent, provider: UserProvider, user_id: str
    ) -> None:

        key = make_user_name_key(event, user_id)
        if key is None:
            return

        if user_id == event.actor_id:
            self._cache.update(
                key, nickname=event.actor_name or None, alias=event.actor_alias
            )
        names = self._cache.get(key)
        if (
            names is not None
            and names["nickname"] is not None
            and names["alias"] is not None
        ):
            return

        try:
            result = await provider.get_user_name(
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                user_id=user_id,
            )
        except Exception:
            logger.warning("查询用户名称失败: user_id=%s", user_id, exc_info=True)
            return

        if result is None:
            return

        current = self._cache.get(key)

        nickname, alias = result
        self._cache.update(
            key,
            nickname=(
                (nickname or "")
                if current is None or current["nickname"] is None
                else None
            ),
            alias=(
                (alias or "") if current is None or current["alias"] is None else None
            ),
        )

    def _get_names(
        self,
        event: ChatEvent,
        user_id: str | None,
    ) -> tuple[str | None, str | None] | None:
        """根据事件上下文查询指定用户的名称缓存。"""
        key = make_user_name_key(event, user_id)
        entry = self._cache.get(key) if key is not None else None
        return (
            (entry["nickname"] or None, entry["alias"] or None)
            if entry is not None
            else None
        )

    def resolve(self, event: ChatEvent) -> ChatEvent:
        """学习当前事件提供的名称，补全事件涉及用户的名称。"""
        actor_key = make_user_name_key(event, event.actor_id)
        if actor_key is not None:
            self._cache.update(
                actor_key,
                nickname=event.actor_name or None,
                alias=event.actor_alias,
            )

            actor_names = self._cache.get(actor_key)
            if actor_names is not None:
                event = replace(
                    event,
                    actor_name=actor_names["nickname"] or None,
                    actor_alias=actor_names["alias"] or None,
                )

        if isinstance(event, MessageEvent):
            segments = list(event.payload.segments)
            for i, segment in enumerate(segments):
                if isinstance(segment, AtSegment) and segment.target_id != "all":
                    nickname, card = self._get_names(event, segment.target_id) or (
                        None,
                        None,
                    )
                    if card or nickname:
                        segments[i] = replace(segment, display_name=card or nickname)
            if tuple(segments) == event.payload.segments:
                return event
            return replace(
                event, payload=replace(event.payload, segments=tuple(segments))
            )

        if isinstance(event, PokeEvent):
            payload = event.payload
            names = self._get_names(event, payload.target_id)
            if names is not None:
                target_name, target_alias = names
                return replace(
                    event,
                    payload=replace(
                        payload,
                        target_name=payload.target_name or target_name,
                        target_alias=(
                            target_alias
                            if payload.target_alias is None
                            else payload.target_alias or None
                        ),
                    ),
                )
        elif isinstance(event, RecallEvent):
            payload = event.payload
            names = self._get_names(event, payload.sender_id)
            if names is not None:
                sender_name, sender_alias = names
                return replace(
                    event,
                    payload=replace(
                        payload,
                        sender_name=payload.sender_name or sender_name,
                        sender_alias=(
                            sender_alias
                            if payload.sender_alias is None
                            else payload.sender_alias or None
                        ),
                    ),
                )

        return event
