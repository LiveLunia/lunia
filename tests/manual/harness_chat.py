import asyncio
import os

from lunia.harness.conversation import ConversationHarness
from lunia.harness.engine import HarnessEngine
from lunia.harness.session import SessionKey, SessionStore
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager


async def main() -> None:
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
    )

    store = SessionStore()
    engine = HarnessEngine(llm)
    harness = ConversationHarness(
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

    try:
        while True:
            content = input("你：").strip()

            if content == "/exit":
                break

            if not content:
                continue

            response = await harness.chat(key, content)
            print(f"小鸽子：{response.content}")
            print(f"Token 用量：{response.usage}")
    finally:
        await llm.close()


if __name__ == "__main__":
    asyncio.run(main())
