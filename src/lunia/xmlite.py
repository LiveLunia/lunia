"""角色输出的 XMLite 子集。正文保留原始空白，< 始终表示标签开始。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Intent:
    text: str


@dataclass(frozen=True, slots=True)
class Speech:
    text: str


@dataclass(frozen=True, slots=True)
class Poke:
    """省略显示名称时指向当前私聊对象。"""

    target: str | None = None


@dataclass(frozen=True, slots=True)
class PokeSelf:
    """戳当前平台账号。"""


type Instruction = Intent | Speech | Poke | PokeSelf


@dataclass(frozen=True, slots=True)
class Diagnostic:
    message: str


class XMLiteParser:
    """按生成顺序返回完整指令和诊断。每条流结束时调用 finish。"""

    def __init__(self) -> None:
        self._token: list[str] = []
        self._text: list[str] = []
        self._stack: list[str] = []
        self._invalid = False

    def feed(self, delta: str) -> list[Instruction | Diagnostic]:
        items: list[Instruction | Diagnostic] = []
        for char in delta:
            if self._token:
                self._token.append(char)
                if char == ">":
                    token = "".join(self._token)
                    self._token.clear()
                    if item := self._tag(token):
                        items.append(item)
            elif char == "<":
                if not self._stack and (issue := self._stray()):
                    items.append(issue)
                self._token.append(char)
            elif not self._invalid:
                self._text.append(char)
        return items

    def _stray(self) -> Diagnostic | None:
        text = "".join(self._text)
        self._text.clear()
        return Diagnostic(f"游离文本 {text!r}") if text.strip() else None

    def _tag(self, token: str) -> Instruction | Diagnostic | None:
        if token.startswith("</"):
            return self._close(token)
        if not self._stack and token == "<poke/>":
            return Poke()
        if not self._stack and token == "<pokeself/>":
            return PokeSelf()

        # 非法块仍跟踪边界，防止内部标签被当作独立指令。
        nested = bool(self._stack)
        if not token.endswith("/>"):
            name = token[1:-1].split(maxsplit=1)
            self._stack.append(name[0] if name else "")
        if nested:
            self._invalid = True
            return Diagnostic(f"不支持嵌套 {token!r}，丢弃外层指令")
        if token not in ("<intent>", "<speech>", "<poke>"):
            self._invalid = bool(self._stack)
            return Diagnostic(f"未知或非法标签 {token!r}")
        return None

    def _close(self, token: str) -> Instruction | Diagnostic | None:
        if not self._stack:
            return Diagnostic(f"多余闭合 {token!r}")
        expected = self._stack[-1]
        if token != f"</{expected}>":
            self._invalid = True
            return Diagnostic(f"错误闭合 {token!r}，预期 </{expected}>")
        self._stack.pop()
        if self._stack:
            return None
        text = "".join(self._text)
        self._text.clear()
        if self._invalid:
            self._invalid = False
            return None
        if not text.strip():
            return Diagnostic(f"空指令 <{expected}>")
        if expected == "poke":
            return Poke(text)
        return Intent(text) if expected == "intent" else Speech(text)

    def finish(self) -> list[Diagnostic]:
        """报告流末尾的残片并清空状态，不补全或执行指令。"""
        issues = []
        if self._token:
            issues.append(Diagnostic(f"未完成标签 {''.join(self._token)!r}"))
        if self._stack:
            issues.append(Diagnostic(f"未闭合标签 {self._stack!r}"))
        elif issue := self._stray():
            issues.append(issue)
        self._token.clear()
        self._stack.clear()
        self._text.clear()
        self._invalid = False
        return issues
