from lunia.llm.models import LLMRequest, Message, TextPart, ToolDefinition

from .engine import HarnessEngine
from .models import HarnessResult, StreamHandler, Turn
from .session import SessionKey, SessionStore


class ConvService:
    def __init__(
        self,
        engine: HarnessEngine,
        store: SessionStore,
        system_prompt: str,
        max_turns: int = 20,
    ) -> None:
        if isinstance(max_turns, bool) or not isinstance(max_turns, int):
            raise TypeError("max_turns must be an integer")
        if max_turns <= 0:
            raise ValueError("max_turns must be positive")

        self._engine = engine
        self._store = store
        self._system_prompt = system_prompt
        self._max_turns = max_turns

    async def chat(
        self,
        key: SessionKey,
        message: Message,
        model: str = "chat",
        tools: tuple[ToolDefinition, ...] = (),
        *,
        stream: bool = False,
        on_event: StreamHandler | None = None,
    ) -> HarnessResult:
        session = self._store.get_or_create(key)

        async with session.lock:
            system = Message(role="system", content=(TextPart(self._system_prompt),))

            if message.role != "user":
                raise ValueError("Expected a user message")
            messages = [system, *session.get_messages(), message]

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

            turn = Turn(
                messages=(message, *result.messages),
            )
            session.turns.append(turn)

            if len(session.turns) > self._max_turns:
                session.turns = session.turns[-self._max_turns :]

        return result
