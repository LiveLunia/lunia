from lunia.llm import LLMManager, LLMRequest, LLMResponse


class HarnessEngine:
    def __init__(self, llm: LLMManager) -> None:
        self._llm = llm

    async def run(self, request: LLMRequest) -> LLMResponse:
        return await self._llm.complete(request)
