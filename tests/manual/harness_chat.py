import asyncio
import os
from contextlib import AsyncExitStack

from lunia.harness.conversation import ConvService
from lunia.harness.engine import HarnessEngine
from lunia.harness.session import SessionKey, SessionStore
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager
from lunia.llm.models import Message, TextPart, to_text
from lunia.resources.store import ResourceStore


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
        engine = HarnessEngine(llm)
        harness = ConvService(
            engine=engine,
            store=store,
            system_prompt="你是小鸽子，一个自然可爱的虚拟角色。",
            max_turns=10,
        )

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
            response = await harness.chat(key, message)
            print(f"小鸽子：{to_text(response.message)}")
            print(f"Token 用量：{response.usage}")


if __name__ == "__main__":
    asyncio.run(main())
