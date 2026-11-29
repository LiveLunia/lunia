"""终端读图联调，使用 VISION_BASE_URL、VISION_API_KEY 和 VISION_MODEL。"""

import asyncio
import os
from contextlib import AsyncExitStack
from mimetypes import guess_file_type
from pathlib import Path

from lunia.core.logging import setup_logging
from lunia.harness.conversation import ConvService
from lunia.harness.engine import HarnessEngine
from lunia.harness.session import SessionKey, SessionStore
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager
from lunia.llm.models import ImagePart, Message, TextPart, to_text
from lunia.resources.models import FileSource, ResourceSource, URLSource
from lunia.resources.store import ResourceStore


async def main() -> None:
    image = input("本地图片路径或可信的 HTTP(S) 图片 URL（/exit 退出）：").strip()
    if not image or image == "/exit":
        return

    source: ResourceSource
    mime_type = None
    if image.lower().startswith(("http://", "https://")):
        source = URLSource(image)
    else:
        path = Path(image.strip('"')).expanduser()
        if not path.is_file():
            print(f"找不到图片文件：{path}")
            return
        mime_type, _ = guess_file_type(path)
        if mime_type is None or not mime_type.startswith("image/"):
            print(f"无法根据文件扩展名识别图片 MIME 类型：{path}")
            return
        source = FileSource(path)

    provider = ProviderConfig(
        base_url=os.environ["VISION_BASE_URL"],
        api_key=os.environ["VISION_API_KEY"],
    )
    model = ModelConfig(provider="vision", model_id=os.environ["VISION_MODEL"])
    setup_logging()

    async with AsyncExitStack() as cleanup:
        resources = ResourceStore()
        cleanup.push_async_callback(resources.close)
        llm = LLMManager(
            providers={"vision": provider},
            models={"vision": model},
            resources=resources,
        )
        cleanup.push_async_callback(llm.close)
        harness = ConvService(
            engine=HarnessEngine(llm),
            store=SessionStore(),
            system_prompt="请根据用户提供的图片回答问题。",
        )
        key = SessionKey("terminal", "private", "vision")
        resource = resources.register(source, mime_type=mime_type)
        first_turn = True

        while True:
            question = input("你（/exit 退出）：").strip()
            if question == "/exit":
                return
            if not question:
                continue

            text = TextPart(question)
            content = (ImagePart(resource.id), text) if first_turn else (text,)
            message = Message(role="user", content=content)
            response = await harness.chat(key, message, model="vision")
            first_turn = False
            print(f"模型：{to_text(response.message)}")
            print(f"Token 用量：{response.usage}")
            print(f"完成原因：{response.finish_reason}")


if __name__ == "__main__":
    asyncio.run(main())
