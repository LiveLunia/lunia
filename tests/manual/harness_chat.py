import asyncio
import os
from contextlib import AsyncExitStack

from lunia.harness import ConvService, HarnessEngine, SessionKey, SessionStore
from lunia.harness.models import PromptInjection
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager
from lunia.llm.models import Message, TextPart, to_text
from lunia.resources.store import ResourceStore
from lunia.tools.executor import ToolExecutor
from lunia.tools.registry import ToolRegistry


async def main() -> None:
    async with AsyncExitStack() as cleanup:
        resources = ResourceStore()
        cleanup.push_async_callback(resources.close)
        llm = LLMManager(
            providers={
                "deepseek": ProviderConfig(
                    base_url="https://api.deepseek.com",
                    api_key=os.environ["DEEPSEEK_API_KEY"],
                ),
            },
            models={
                "chat": ModelConfig(
                    provider="deepseek",
                    model_id="deepseek-flash",
                ),
            },
            resources=resources,
        )
        cleanup.push_async_callback(llm.close)

        store = SessionStore()
        engine = HarnessEngine(llm, ToolExecutor(ToolRegistry()))
        harness = ConvService(
            engine=engine,
            store=store,
            max_turns=10,
        )
        injections = (PromptInjection("你是小鸽子，一个自然可爱的虚拟角色。"),)

        key = SessionKey(
            adapter_id="terminal",
            conversation_type="private",
            conversation_id="test",
        )

        while True:
            content = input("你：").strip()

            if content == "/exit":
                break

            if not content:
                continue

            message = Message(role="user", content=(TextPart(content),))
            result = await harness.chat(key, message, injections=injections)
            print(f"小鸽子：{to_text(result.response.message)}")
            print(f"Token 用量：{result.usage}")


if __name__ == "__main__":
    asyncio.run(main())
