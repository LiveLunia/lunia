from dataclasses import replace

import pytest

from lunia.harness.session import SessionKey, SessionStore
from lunia.llm import Message
from lunia.llm.models import TextPart


def test_session_key_equality_and_hash() -> None:
    first = SessionKey("main", "group", "42")
    equal = SessionKey("main", "group", "42")

    assert first == equal
    assert hash(first) == hash(equal)
    assert {first: "history"}[equal] == "history"


def test_store_creates_and_reuses_session() -> None:
    store = SessionStore()
    key = SessionKey("main", "private", "42")
    session = store.get_or_create(key)

    assert session.messages == []
    assert not session.lock.locked()
    message = Message(role="user", content=(TextPart("hello"),))
    session.messages.append(message)

    reused = store.get_or_create(replace(key))
    assert reused is session
    assert reused.messages == [message]


@pytest.mark.parametrize(
    "other_key",
    [
        SessionKey("secondary", "group", "42"),
        SessionKey("main", "private", "42"),
        SessionKey("main", "group", "43"),
    ],
)
def test_sessions_are_isolated_by_each_key_field(other_key: SessionKey) -> None:
    store = SessionStore()
    key = SessionKey("main", "group", "42")
    first = store.get_or_create(key)
    second = store.get_or_create(other_key)

    assert key != other_key
    assert first is not second
    assert first.messages is not second.messages
    assert first.lock is not second.lock
    first.messages.append(
        Message(role="user", content=(TextPart("only in the first session"),))
    )
    assert second.messages == []
