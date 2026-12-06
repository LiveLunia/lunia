from lunia.llm.models import LLMRequest, Message, TextPart, ToolDefinition

from .engine import HarnessEngine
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
        """在指定会话下执行一轮完整对话，支持动态提示词注入、工具循环与流式输出。

        仅接受 user 消息，按 SessionKey 串行加锁；injections 不写入 Session
        （深度位置暂抛 NotImplementedError）。异常或取消不污染历史，但已执行工具的
        外部副作用不回滚。
        """
        session = self._store.get_or_create(key)

        async with session.lock:
            if message.role != "user":
                raise ValueError("Expected a user message")

            system_prompts: list[str] = []

            for injection in injections:
                if injection.position != "system":
                    raise NotImplementedError("暂不支持深度注入")

                system_prompts.append(injection.content)

            messages: list[Message] = []

            if system_prompts:
                messages.append(
                    Message(
                        role="system",
                        content=(TextPart("\n\n".join(system_prompts)),),
                    )
                )

            messages.extend(session.get_messages())
            messages.append(message)

            request = LLMRequest(
                model=model,
                messages=messages,
                tools=tools,
            )
            result = await self._engine.run(
                request,
                stream=stream,
                on_event=on_event,
            )

            # 仅在整轮正常结束后原子提交完整 Turn，确保失败或取消不会留下残缺工具对。
            turn = Turn(
                messages=(message, *result.messages),
            )
            session.turns.append(turn)

            if len(session.turns) > self._max_turns:
                session.turns = session.turns[-self._max_turns :]

        return result
