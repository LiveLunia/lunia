"""角色输出的 XMLite 子集。正文保留原始空白，< 始终表示标签开始。"""

import re
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Intent:
    text: str


@dataclass(frozen=True, slots=True)
class At:
    name: str


@dataclass(frozen=True, slots=True)
class Reply:
    index: int


@dataclass(frozen=True, slots=True)
class Recall:
    index: int


type SpeechPart = str | At | Reply


@dataclass(frozen=True, slots=True, init=False)
class Speech:
    parts: tuple[SpeechPart, ...]

    def __init__(self, *parts: SpeechPart) -> None:
        object.__setattr__(self, "parts", parts)

    @property
    def text(self) -> str:
        return "".join(part for part in self.parts if isinstance(part, str))


@dataclass(frozen=True, slots=True)
class Observation:
    text: str


@dataclass(frozen=True, slots=True)
class Poke:
    """省略显示名称时指向当前私聊对象。"""

    target: str | None = None


@dataclass(frozen=True, slots=True)
class PokeSelf:
    """戳当前平台账号。"""


@dataclass(frozen=True, slots=True)
class Perceive:
    index: int
    kind: Literal["resource", "message"] = "resource"


type Instruction = Intent | Speech | Poke | PokeSelf | Perceive | Observation | Recall


@dataclass(frozen=True, slots=True)
class Diagnostic:
    message: str


class XMLiteParser:
    """按生成顺序返回完整指令和诊断。每条流结束时调用 finish。"""

    def __init__(self) -> None:
        self._token: list[str] = []
        self._text: list[str] = []
        self._parts: list[SpeechPart] = []
        self._stack: list[str] = []
        self._invalid = False
        self._terminated = False

    def feed(self, delta: str) -> list[Instruction | Diagnostic]:
        items: list[Instruction | Diagnostic] = []
        if self._terminated:
            return items
        for char in delta:
            if self._token:
                self._token.append(char)
                if char == ">":
                    token = "".join(self._token)
                    self._token.clear()
                    if item := self._tag(token):
                        items.append(item)
                        if isinstance(item, Perceive):
                            self._terminated = True
                            break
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

        if (
            not self._invalid
            and self._stack == ["speech"]
            and token in ("<at>", "<reply>")
        ):
            prefix = "".join(self._text)
            self._text.clear()
            self._stack.append(token[1:-1])
            if token == "<reply>":
                if self._parts or prefix.strip():
                    self._invalid = True
                    return Diagnostic("Reply 只能在开头出现一次")
            elif prefix:
                self._parts.append(prefix)
            return None

        # 非法块仍跟踪边界，防止内部标签被当作独立指令。
        nested = bool(self._stack)
        if not token.endswith("/>"):
            name = token[1:-1].split(maxsplit=1)
            self._stack.append(name[0] if name else "")
        if nested:
            self._invalid = True
            return Diagnostic(f"不支持嵌套 {token!r}，丢弃外层指令")
        if token not in (
            "<intent>",
            "<recall>",
            "<speech>",
            "<poke>",
            "<perceive>",
            "<observation>",
        ):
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
        text = "".join(self._text)
        self._text.clear()
        if self._invalid:
            if not self._stack:
                self._invalid = False
                self._parts.clear()
            return None
        if expected in ("reply", "recall"):
            if not re.fullmatch(r"m[1-9][0-9]*", text) or len(text) > 20:
                self._invalid = bool(self._stack)
                return Diagnostic("非法消息索引")
            index = int(text[1:])
            if expected == "recall":
                return Recall(index)
            self._parts.append(Reply(index))
            return None
        if expected == "at":
            if not text.strip():
                self._invalid = True
                return Diagnostic("空 At 目标")
            self._parts.append(At(text))
            return None
        if expected == "speech":
            if text:
                self._parts.append(text)
            speech = Speech(*self._parts)
            self._parts.clear()
            if speech.text.strip() or any(isinstance(p, At) for p in speech.parts):
                return speech
            return Diagnostic("空指令 <speech>")
        if not text.strip():
            return Diagnostic(f"空指令 <{expected}>")
        if expected == "observation":
            return Observation(text)
        if expected == "poke":
            return Poke(text)
        if expected == "perceive":
            if not re.fullmatch(r"[#m][1-9][0-9]*", text):
                return Diagnostic("非法感知索引，预期 #正整数 或 m正整数")
            try:
                return Perceive(
                    int(text[1:]), "message" if text[0] == "m" else "resource"
                )
            except ValueError:
                return Diagnostic("感知索引过长")
        return Intent(text)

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
        self._parts.clear()
        self._text.clear()
        self._invalid = False
        self._terminated = False
        return issues
