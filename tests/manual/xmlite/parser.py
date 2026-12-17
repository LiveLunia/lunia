"""XMLite 的正文保留换行，字符 < 始终表示标签开始。"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

REF = re.compile(r'await\s+ref\s*=\s*"([\w.-]+)"\s*/')
ATTR = re.compile(r'\s+(id|await)\s*=\s*"([\w.-]+)"')


@dataclass(frozen=True)
class Behavior:
    kind: str
    text: str
    task_id: str = ""
    wait: bool = True

    def xml(self) -> str:
        if self.kind == "await":
            return f'<await ref="{self.task_id}"/>'
        attrs = f' id="{self.task_id}"' if self.task_id else ""
        if not self.wait:
            attrs += ' await="false"'
        return f"<{self.kind}{attrs}>{self.text}</{self.kind}>"


def opening(name: str) -> Behavior | None:
    if name in {"intent", "speech", "action"}:
        return Behavior(name, "")
    if match := REF.fullmatch(name):
        return Behavior("await", "", match[1])
    if not name.startswith("capability"):
        return None
    attrs = {}
    pos = len("capability")
    while match := ATTR.match(name, pos):
        key, value = match.groups()
        if key in attrs:
            return None
        attrs[key] = value
        pos = match.end()
    if name[pos:].strip() or attrs.get("await", "true") not in {"true", "false"}:
        return None
    return Behavior(
        "capability", "", attrs.get("id", ""), attrs.get("await") != "false"
    )


class Parser:
    """逐字符扫描。非法块只跟踪深度，避免把内部标签当成独立行为。"""

    def __init__(self) -> None:
        self.token = ""
        self.body: list[str] = []
        self.stack: list[str] = []
        self.current: Behavior | None = None

    def feed(self, delta: str) -> Iterator[Behavior | str]:
        for char in delta:
            if self.token:
                self.token += char
                if char == ">":
                    token, self.token = self.token, ""
                    yield from self._tag(token)
            elif char == "<":
                if not self.stack:
                    yield from self._stray()
                self.token = "<"
            else:
                self.body.append(char)

    def _stray(self) -> Iterator[str]:
        text = "".join(self.body)
        self.body.clear()
        if text.strip():
            yield f"游离文本 {text!r}"

    def _tag(self, token: str) -> Iterator[Behavior | str]:
        name = token[1:-1]
        if not name.startswith("/"):
            self.current = opening(name)
            if self.stack:
                self.current = None
                yield f"不支持嵌套 {token!r}，丢弃外层行为"
            elif self.current is None:
                yield f"未知或非法标签 {token!r}"
            elif self.current.kind == "await":
                yield self.current
                return
            if not name.endswith("/"):
                self.stack.append(name.split()[0] if name.strip() else "")
            return

        if not self.stack:
            yield f"多余闭合 {token!r}"
            return
        expected = self.stack.pop()
        if name[1:] != expected:
            self.current = None
            yield f"错误闭合 {token!r}，预期 {'</' + expected + '>'!r}"
        if not self.stack:
            text = "".join(self.body)
            self.body.clear()
            if self.current:
                if text.strip():
                    yield Behavior(
                        expected, text, self.current.task_id, self.current.wait
                    )
                else:
                    yield f"空行为 <{expected}>"

    def finish(self) -> Iterator[str]:
        if self.token:
            yield f"未完成标签 {self.token!r}"
        if self.stack:
            yield f"未闭合标签 {self.stack!r}"
        else:
            yield from self._stray()
