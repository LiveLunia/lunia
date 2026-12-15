from lunia.llm.models import LLMRequest, Message, ToolDefinition

from .engine import HarnessEngine
from .injection import inject_messages
from .models import HarnessResult, PromptInjection, StreamHandler, Turn
from .session import SessionKey, SessionStore


class ConvService:
    """面向会话的多轮对话服务，负责并发锁、上下文组装、Turn 原子提交与裁剪。

    不持有角色提示词内容，由调用方通过 injections 动态传入。
    """

    def __init__(
        self,
        engine: HarnessEngine,
        store: SessionStore,
        max_turns: int = 20,
    ) -> None:
        if isinstance(max_turns, bool) or not isinstance(max_turns, int):
            raise TypeError("max_turns must be an integer")
        if max_turns <= 0:
            raise ValueError("max_turns must be positive")

        self._engine = engine
        self._store = store
        self._max_turns = max_turns

    async def generate(
        self,
        messages: list[Message],
        model: str = "chat",
        tools: tuple[ToolDefinition, ...] = (),
        *,
        injections: tuple[PromptInjection, ...] = (),
        stream: bool = False,
        on_event: StreamHandler | None = None,
    ) -> HarnessResult:
        request = LLMRequest(
            model=model,
            messages=inject_messages(messages, injections),
            tools=tools,
        )

        return await self._engine.run(
            request,
            stream=stream,
            on_event=on_event,
        )

    async def chat(
        self,
        key: SessionKey,
        message: Message,
        model: str = "chat",
        tools: tuple[ToolDefinition, ...] = (),
        *,
        injections: tuple[PromptInjection, ...] = (),
        stream: bool = False,
        on_event: StreamHandler | None = None,
    ) -> HarnessResult:
        """在指定会话下执行一轮完整对话，支持动态提示词注入、工具循环与流式输出。"""
        session = self._store.get_or_create(key)

        async with session.lock:
            if message.role != "user":
                raise ValueError("Expected a user message")

            messages = session.get_messages()
            messages.append(message)

            result = await self.generate(
                messages,
                model=model,
                tools=tools,
                injections=injections,
                stream=stream,
                on_event=on_event,
            )

            turn = Turn(
                messages=(message, *result.messages),
            )

            session.turns.append(turn)

            if len(session.turns) > self._max_turns:
                session.turns = session.turns[-self._max_turns :]

        return result
