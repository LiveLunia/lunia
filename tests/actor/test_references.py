import pytest

from lunia.actor.references import ShortIndex


def test_snapshots_survive_index_reuse_and_eviction():
    session = ShortIndex[str]()
    assert session.sync(["a", "b", "a"]) == {"a": 1, "b": 2}
    first = session.snapshot()
    assert session.sync(["b", "c"]) == {"b": 2, "c": 1}
    assert session.resolve(1) == "c"
    assert session.sync(["b", "c", "a"]) == {"b": 2, "c": 1, "a": 3}
    session.clear()
    assert session.snapshot() == {}
    assert first == {1: "a", 2: "b"}
    with pytest.raises(KeyError):
        session.resolve(1)
    # 故意违反只读类型，验证运行时也拒绝写入。
    with pytest.raises(TypeError):
        first[1] = "replacement"  # pyright: ignore[reportIndexIssue]
