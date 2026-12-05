from lunia.llm.models import LLMRequest, Message, TextPart, ToolDefinition

from .engine import HarnessEngine
from .models import HarnessResult, PromptInjection, StreamHandler, Turn
from .session import SessionKey, SessionStore


class ConvService:
    """面向会话的多轮对话服务，协调会话锁、上下文组装、完整 Turn 提交与窗口裁剪。"""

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
        """在指定会话下执行一轮完整对话，支持非流式与流式输出及工具循环。

        - 通过 session.lock 保证同会话全程串行，不同 SessionKey 之间可并发执行。
        - system_prompt 仅动态注入当前请求，不写入 Session.turns。
        - 仅在引擎正常完成时一次性提交完整 Turn 并按 max_turns 整轮裁剪；异常或
          外部取消会自动释放锁并保持既有历史完整，但已执行的工具外部副作用不会回滚。
        """
        session = self._store.get_or_create(key)

        async with session.lock:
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
