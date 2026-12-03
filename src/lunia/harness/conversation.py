from lunia.llm.models import LLMRequest, LLMResponse, Message, TextPart

from .engine import HarnessEngine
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
    ) -> LLMResponse:
        session = self._store.get_or_create(key)
        max_messages = self._max_turns * 2

        async with session.lock:
            system = Message(role="system", content=(TextPart(self._system_prompt),))
            if message.role != "user":
                raise ValueError("Expected a user message")
            messages = [system, *session.messages, message]

            request = LLMRequest(
                model=model,
                messages=messages,
            )
            response = await self._engine.run(request)
            if not response.message.content and not response.message.tool_calls:
                return response
            session.messages.extend([message, response.message])

            if len(session.messages) > max_messages:
                session.messages = session.messages[-max_messages:]
        return response
