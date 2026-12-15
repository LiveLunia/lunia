from copy import deepcopy

import pytest

from lunia.harness.injection import inject_messages, resolve_injections
from lunia.harness.models import PromptInjection
from lunia.llm.models import Message, TextPart, ToolCall


def system(text: str) -> Message:
    return Message("system", (TextPart(text),))


def test_depths_use_original_messages_and_pack_by_actual_index_and_role() -> None:
    first = Message("user", (TextPart("first"),))
    reply = Message("assistant", (TextPart("reply"),))
    last = Message("user", (TextPart("last"),))
    messages = [first, reply, last]
    injections = (
        PromptInjection("tail", position=0),
        PromptInjection("head"),
        PromptInjection("hint", role="user", position=3),
        PromptInjection("near", position=1),
        PromptInjection("middle", position=2),
        PromptInjection("overflow", position=99),
        PromptInjection("another", role="user"),
        PromptInjection("last hint", role="assistant", position=0),
    )
    original = deepcopy((messages, injections))

    assert inject_messages(messages, injections) == [
        system("head\n\noverflow"),
        Message("user", (TextPart("hint\n\nanother"),)),
        first,
        system("middle"),
        reply,
        system("near"),
        last,
        system("tail"),
        Message("assistant", (TextPart("last hint"),)),
    ]
    assert (messages, injections) == original


@pytest.mark.parametrize("key", ["target", "all"])
def test_replace_at_first_match_before_packing_empty_context(key: str) -> None:
    head = PromptInjection("head", key="target")
    user = PromptInjection("user", key="target", role="user", position=1)
    tail = PromptInjection("tail", key="target", position=0)
    first = PromptInjection("first", key="target", position=1)
    other = PromptInjection("other", position=1)
    second = PromptInjection("second", key="target", position=1)
    replacement = PromptInjection("new", key=key, position=1, mode="replace")
    entries = (head, first, user, other, second, tail)
    assert resolve_injections(entries) == entries

    injections = (*entries, replacement)
    kept = (other,) if key == "target" else ()
    assert resolve_injections(injections) == (head, replacement, user, *kept, tail)
    packed = "head\n\nnew\n\nother\n\ntail" if kept else "head\n\nnew\n\ntail"
    assert inject_messages([], injections) == [
        system(packed),
        Message("user", (TextPart("user"),)),
    ]


@pytest.mark.parametrize("key", ["missing", "all"])
def test_unmatched_replace_appends(key: str) -> None:
    first = PromptInjection("first", key="existing")
    new = PromptInjection(
        "new", key=key, position=0 if key == "all" else "start", mode="replace"
    )
    assert resolve_injections((first, new)) == (first, new)


@pytest.mark.parametrize(
    "entry",
    [
        PromptInjection("bad", role="tool"),
        PromptInjection("bad", mode="prepend"),
        PromptInjection("bad", position="system"),
        PromptInjection("bad", position=-1),
        PromptInjection("bad", position=False),
        PromptInjection("bad", position=1.0),
        PromptInjection("bad", key="all"),
        PromptInjection("bad", key=1),
        PromptInjection("bad", mode="replace"),
        PromptInjection("bad", mode="replace", key=1),
    ],
)
def test_invalid_injection(entry: PromptInjection) -> None:
    with pytest.raises(ValueError):
        inject_messages([], (entry,))


def test_replace_cannot_hide_invalid_position() -> None:
    invalid = PromptInjection("bad", position=True)
    replacement = PromptInjection("new", position=1, key="all", mode="replace")
    with pytest.raises(ValueError, match="position"):
        inject_messages([], (invalid, replacement))


@pytest.mark.parametrize("count", [1, 2])
def test_injection_allowed_only_outside_tool_block(count: int) -> None:
    calls = tuple(ToolCall(str(i), "lookup", "{}") for i in range(count))
    block = [
        Message("assistant", tool_calls=calls),
        *(Message("tool", (TextPart("ok"),), tool_call_id=c.id) for c in calls),
    ]
    reply = Message("assistant", (TextPart("done"),))
    messages = [*block, reply]
    before = PromptInjection("before", position=len(messages))
    after = PromptInjection("after", position=1)
    assert inject_messages(messages, (before, after)) == [
        system("before"),
        *block,
        system("after"),
        reply,
    ]
    for depth in range(2, len(messages)):
        with pytest.raises(ValueError, match="splits a tool call block"):
            inject_messages(messages, (before, PromptInjection("bad", position=depth)))
