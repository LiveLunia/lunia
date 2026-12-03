from dataclasses import replace

import pytest

from lunia.harness import SessionKey, SessionStore, Turn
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

    assert session.turns == []
    assert session.get_messages() == []
    assert not session.lock.locked()
    message = Message(role="user", content=(TextPart("hello"),))
    answer = Message("assistant", (TextPart("reply"),))
    turn = Turn((message, answer))
    session.turns.append(turn)

    reused = store.get_or_create(replace(key))
    assert reused is session
    assert reused.turns == [turn]
    messages = reused.get_messages()
    assert messages == [message, answer]
    messages.clear()
    assert reused.get_messages() == [message, answer]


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
    assert first.turns is not second.turns
    assert first.lock is not second.lock
    first.turns.append(
        Turn(
            (
                Message("user", (TextPart("only in the first session"),)),
                Message("assistant", (TextPart("reply"),)),
            )
        )
    )
    assert second.turns == []
