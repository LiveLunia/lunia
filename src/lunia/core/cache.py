import math
import time
from collections import OrderedDict
from collections.abc import Hashable
from dataclasses import dataclass
from typing import TypedDict

from lunia.core.events.models import ConversationType, Platform


@dataclass(slots=True)
class _CacheEntry[V]:
    value: V
    expires_at: float


class _TTLCache[K: Hashable, V]:
    """基于单调时钟的惰性过期 + LRU 有界内存缓存。

    超容时优先淘汰首个过期项，否则按 LRU 淘汰最久未访问项。
    """

    def __init__(
        self,
        ttl: float,
        max_entries: int,
    ) -> None:
        if (
            isinstance(ttl, bool)
            or not isinstance(ttl, (int, float))
            or ttl <= 0
            or not math.isfinite(ttl)
        ):
            raise ValueError("ttl must be positive and finite")

        if type(max_entries) is not int or max_entries <= 0:
            raise ValueError("max_entries must be a positive integer")
        self._ttl = ttl
        self._max_entries = max_entries
        self._entries: OrderedDict[K, _CacheEntry[V]] = OrderedDict()

    def get(self, key: K, *, now: float | None = None) -> V | None:
        entry = self._entries.get(key)

        if entry is None:
            return None

        now = time.monotonic() if now is None else now
        if now >= entry.expires_at:
            del self._entries[key]
            return None

        self._entries.move_to_end(key)
        return entry.value

    def set(
        self,
        key: K,
        value: V,
        *,
        refresh_ttl: bool = True,
        now: float | None = None,
    ) -> None:
        now = time.monotonic() if now is None else now
        entry = self._entries.get(key)

        if entry is not None and now < entry.expires_at and not refresh_ttl:
            expires_at = entry.expires_at
        else:
            expires_at = now + self._ttl

        self._entries[key] = _CacheEntry(value, expires_at)
        self._entries.move_to_end(key)

        if len(self._entries) > self._max_entries:
            for cached_key, cached in self._entries.items():
                if now >= cached.expires_at:
                    del self._entries[cached_key]
                    break
            else:
                self._entries.popitem(last=False)


type _UserNameKey = tuple[
    Platform,
    str,  # account_id
    ConversationType,
    str,  # conversation_id
    str,  # user_id
]


class _UserNameEntry(TypedDict):
    nickname: str | None
    alias: str | None


class UserNameCache:
    """带 TTL 与 LRU 上限的进程内用户名缓存。

    update() 不延长既有 TTL，避免高频局部更新阻止名称刷新；`""` 可作负缓存哨兵。
    """

    def __init__(
        self,
        ttl: float = 600,
        max_entries: int = 4096,
    ) -> None:
        self._names = _TTLCache[_UserNameKey, _UserNameEntry](
            ttl=ttl,
            max_entries=max_entries,
        )

    def get(self, key: _UserNameKey) -> _UserNameEntry | None:
        """读取未过期条目副本，避免调用方修改内部状态。"""
        entry = self._names.get(key)

        if entry is None:
            return None

        return entry.copy()

    def update(
        self,
        key: _UserNameKey,
        *,
        nickname: str | None = None,
        alias: str | None = None,
    ) -> None:
        """增量合并非 None 名称字段，不刷新已有条目的 TTL。"""
        if nickname is None and alias is None:
            return

        now = time.monotonic()
        entry = self._names.get(key, now=now)

        if entry is None:
            entry = _UserNameEntry(nickname=None, alias=None)

        if nickname is not None:
            entry["nickname"] = nickname

        if alias is not None:
            entry["alias"] = alias

        self._names.set(key, entry, refresh_ttl=False, now=now)


type _ConversationKey = tuple[
    Platform,
    str,  # account_id
    ConversationType,
    str,  # conversation_id
]


class ConversationCache:
    """带 TTL 与 LRU 上限的非私聊会话名缓存；私聊与空白名不写入。"""

    def __init__(
        self,
        ttl: float = 600,
        max_entries: int = 1024,
    ) -> None:
        self._names = _TTLCache[_ConversationKey, str](
            ttl=ttl,
            max_entries=max_entries,
        )

    def get(self, key: _ConversationKey) -> str | None:
        """读取未过期的会话名称。"""
        return self._names.get(key)

    def update(
        self,
        key: _ConversationKey,
        name: str | None,
    ) -> None:
        """写入或刷新非私聊会话的非空名称（会重置 TTL）。"""
        if not name or not name.strip() or key[2] == "private":
            return

        self._names.set(key, name)
