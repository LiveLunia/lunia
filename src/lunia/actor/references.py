from collections.abc import Hashable, Iterable, Mapping
from itertools import chain, count
from types import MappingProxyType


class ShortIndex[T: Hashable]:
    """保留可见编号，按出现顺序分配最小空号。"""

    def __init__(self) -> None:
        self._indices: dict[int, T] = {}
        self._stable: tuple[T, ...] = ()
        self._temporary: dict[str, tuple[T, ...]] = {}

    def sync(self, identities: Iterable[T]) -> dict[T, int]:
        self._stable = tuple(identities)
        return self._assign()

    @property
    def stable(self) -> tuple[T, ...]:
        return self._stable

    def temporary(
        self, identities: Iterable[T], *, owner: str = "quotes"
    ) -> dict[T, int]:
        self._temporary[owner] = tuple(identities)
        return self._assign()

    def _assign(self) -> dict[T, int]:
        visible = dict.fromkeys(
            chain(self._stable, chain.from_iterable(self._temporary.values()))
        )
        indices = {i: key for i, key in self._indices.items() if key in visible}
        numbers = {key: i for i, key in indices.items()}
        free = (i for i in count(1) if i not in indices)
        for key in visible:
            if key not in numbers:
                index = next(free)
                indices[index] = key
                numbers[key] = index
        self._indices = indices
        return numbers

    def resolve(self, index: int) -> T:
        return self._indices[index]

    def snapshot(self) -> Mapping[int, T]:
        # 同步和清空均替换字典，不修改旧请求的映射。
        return MappingProxyType(self._indices)

    def clear(self) -> None:
        self._indices = {}
        self._stable = ()
        self._temporary.clear()
