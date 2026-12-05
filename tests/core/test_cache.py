from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest

from lunia.core.cache import ConversationCache, UserNameCache, _TTLCache, _UserNameKey

USER = ("qq", "1", "group", "10", "2")
GROUP = ("qq", "1", "group", "10")
PRIVATE = ("qq", "1", "private", "10")


@pytest.fixture
def cache_clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    clock = Mock(return_value=0.0)
    monkeypatch.setattr("lunia.core.cache.time", SimpleNamespace(monotonic=clock))
    return clock


@pytest.mark.parametrize(
    "ttl",
    [0, -1, float("nan"), float("inf"), -float("inf"), True, "10"],
    ids=["zero", "negative", "nan", "infinite", "negative-infinite", "bool", "text"],
)
def test_ttl_must_be_positive_and_finite(ttl: object) -> None:
    with pytest.raises(ValueError, match="ttl must be positive and finite"):
        _ = _TTLCache[str, int](ttl=cast(float, ttl), max_entries=1)


@pytest.mark.parametrize("capacity", [0, -1, True, 1.5, "2"])
def test_capacity_must_be_a_positive_integer(capacity: object) -> None:
    with pytest.raises(ValueError, match="max_entries must be a positive integer"):
        _ = _TTLCache[str, int](ttl=10.0, max_entries=cast(int, capacity))


def test_get_does_not_extend_ttl_and_expires_at_the_deadline(cache_clock: Mock) -> None:
    cache = _TTLCache[str, int](ttl=10.0, max_entries=2)
    assert cache.get("missing") is None
    cache.set("key", 1)

    cache_clock.return_value = 9.999
    assert cache.get("key") == 1
    cache_clock.return_value = 10.0
    assert cache.get("key") is None
    assert cache.get("key") is None


@pytest.mark.parametrize("refresh", [True, False])
def test_update_refreshes_only_when_requested(cache_clock: Mock, refresh: bool) -> None:
    cache = _TTLCache[str, int](ttl=10.0, max_entries=2)
    cache.set("key", 1)
    cache_clock.return_value = 4.0
    cache.set("key", 2, refresh_ttl=refresh)

    deadline = 14.0 if refresh else 10.0
    cache_clock.return_value = deadline - 0.001
    assert cache.get("key") == 2
    cache_clock.return_value = deadline
    assert cache.get("key") is None


@pytest.mark.parametrize("refresh", [True, False])
def test_replacing_expired_entry_starts_a_new_ttl(
    cache_clock: Mock, refresh: bool
) -> None:
    cache = _TTLCache[str, int](ttl=10.0, max_entries=2)
    cache.set("key", 1)
    cache_clock.return_value = 10.0
    cache.set("key", 2, refresh_ttl=refresh)

    cache_clock.return_value = 19.999
    assert cache.get("key") == 2
    cache_clock.return_value = 20.0
    assert cache.get("key") is None


@pytest.mark.parametrize("touch", ["read", "update"])
def test_recently_read_or_updated_entry_survives_capacity_eviction(
    cache_clock: Mock, touch: str
) -> None:
    cache = _TTLCache[str, int](ttl=10.0, max_entries=2)
    cache.set("first", 1)
    cache.set("second", 2)
    cache_clock.return_value = 1.0

    if touch == "read":
        assert cache.get("first") == 1
    else:
        cache.set("first", 3, refresh_ttl=False)

    cache.set("third", 4)

    assert cache.get("second") is None
    assert cache.get("first") == (1 if touch == "read" else 3)
    assert cache.get("third") == 4


def test_capacity_evicts_expired_entry_before_live_lru_entry(cache_clock: Mock) -> None:
    cache = _TTLCache[str, int](ttl=10.0, max_entries=2)
    cache.set("expires-first", 1)
    cache_clock.return_value = 5.0
    cache.set("live-lru", 2)
    cache_clock.return_value = 9.0
    assert cache.get("expires-first") == 1

    cache_clock.return_value = 10.0
    cache.set("new", 3)

    assert cache.get("live-lru") == 2
    assert cache.get("expires-first") is None
    assert cache.get("new") == 3


def test_user_name_cache_distinguishes_missing_and_empty_fields(
    cache_clock: Mock,
) -> None:
    cache = UserNameCache(ttl=10.0, max_entries=1)
    cache.update(USER)
    assert cache.get(USER) is None

    cache.update(USER, alias="群名片")
    assert cache.get(USER) == {"nickname": None, "alias": "群名片"}
    cache.update(USER, nickname="", alias=None)
    assert cache.get(USER) == {"nickname": "", "alias": "群名片"}
    cache.update(USER, nickname=None, alias="")
    names = cache.get(USER)
    assert names is not None
    assert names == {"nickname": "", "alias": ""}

    names["alias"] = "外部修改"
    assert cache.get(USER) == {"nickname": "", "alias": ""}


def test_partial_user_name_update_keeps_original_deadline(cache_clock: Mock) -> None:
    cache = UserNameCache(ttl=10.0, max_entries=1)
    cache.update(USER, nickname="昵称", alias="旧名片")
    cache_clock.return_value = 9.0
    cache.update(USER, alias="新名片")
    assert cache.get(USER) == {"nickname": "昵称", "alias": "新名片"}

    cache_clock.return_value = 10.0
    assert cache.get(USER) is None


def test_user_name_update_after_expiry_does_not_reuse_old_fields(
    cache_clock: Mock,
) -> None:
    cache = UserNameCache(ttl=10.0, max_entries=1)
    cache.update(USER, nickname="旧昵称", alias="旧名片")

    cache_clock.return_value = 10.0
    cache.update(USER, alias="新名片")
    cache_clock.return_value = 19.999
    assert cache.get(USER) == {"nickname": None, "alias": "新名片"}
    cache_clock.return_value = 20.0
    assert cache.get(USER) is None


def test_user_name_update_at_deadline_cannot_revive_old_fields(
    cache_clock: Mock,
) -> None:
    cache = UserNameCache(ttl=10.0, max_entries=1)
    cache.update(USER, nickname="旧昵称", alias="旧名片")
    cache_clock.side_effect = [9.999, 10.0, 10.0]

    cache.update(USER, alias="新名片")

    assert cache.get(USER) is None


def test_user_name_cache_scopes_names_to_account_and_conversation(
    cache_clock: Mock,
) -> None:
    cache = UserNameCache(ttl=10.0, max_entries=8)
    cache.update(USER, nickname="原昵称", alias="原名片")

    other_user_keys: tuple[_UserNameKey, ...] = (
        ("wechat", "1", "group", "10", "2"),
        ("qq", "3", "group", "10", "2"),
        ("qq", "1", "private", "10", "2"),
        ("qq", "1", "group", "11", "2"),
        ("qq", "1", "group", "10", "3"),
    )
    for key in other_user_keys:
        assert cache.get(key) is None
        cache.update(key, alias="另一名片")
        assert cache.get(key) == {"nickname": None, "alias": "另一名片"}

    assert cache.get(USER) == {"nickname": "原昵称", "alias": "原名片"}


def test_valid_conversation_name_update_refreshes_ttl(cache_clock: Mock) -> None:
    cache = ConversationCache(ttl=10.0, max_entries=1)
    cache.update(GROUP, "旧群名")

    cache_clock.return_value = 4.0
    cache.update(GROUP, "新群名")
    cache_clock.return_value = 10.0
    assert cache.get(GROUP) == "新群名"
    cache_clock.return_value = 14.0
    assert cache.get(GROUP) is None


def test_conversation_cache_skips_blank_and_private_names(cache_clock: Mock) -> None:
    cache = ConversationCache(ttl=10.0, max_entries=1)
    cache.update(GROUP, "已有群名")
    other_group = ("qq", "1", "group", "11")
    cache_clock.return_value = 9.0

    for blank in (None, "", " \t\n"):
        cache.update(GROUP, blank)
        cache.update(other_group, blank)
    cache.update(PRIVATE, "私聊名称")

    assert cache.get(other_group) is None
    assert cache.get(PRIVATE) is None
    assert cache.get(GROUP) == "已有群名"
    cache_clock.return_value = 10.0
    assert cache.get(GROUP) is None
