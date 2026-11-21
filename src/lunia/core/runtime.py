import asyncio
import os
from functools import partial

from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.core.actions.router import ActionRouter
from lunia.core.cache import ConversationCache, UserNameCache
from lunia.core.events.bus import EventBus
from lunia.core.events.consumer import AsyncConsumer
from lunia.core.events.dispatcher import EventDispatcher
from lunia.core.events.models import EventKind
from lunia.core.logging import setup_logging
from lunia.core.providers import AdapterProviders
from lunia.demo.chat import ChatDemo
from lunia.demo.chat_events import log_chat_event, reply_to_poke
from lunia.llm.config import ModelConfig, ProviderConfig
from lunia.llm.manager import LLMManager
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver


class Runtime:
    def __init__(
        self, *, napcat_token: str, deepseek_api_key: str, test_qq: str
    ) -> None:
        # 创建事件分发
        self.dispatcher = EventDispatcher()
        self.bus = EventBus(self.dispatcher)

        # 创建 NapCat 事件适配器与连接
        self.adapter = NapCatAdapter(
            adapter_id="main",
            bus=self.bus,
            url="ws://127.0.0.1:3799",
            token=napcat_token,
        )

        # 创建缓存
        self.user_cache = UserNameCache()
        self.conver_cache = ConversationCache()

        # 创建 Resolver
        self.user_resolver = UserNameResolver(self.user_cache)
        self.conver_resolver = ConversationResolver(
            self.conver_cache,
        )

        # 实例能力由行动路由和聊天日志共用。
        providers_by_adapter: dict[str, AdapterProviders] = {}
        self.action_router = ActionRouter(providers_by_adapter)
        self.register_adapter(self.adapter)

        # 注册 LLMManager
        self.llm = LLMManager(
            providers={
                "deepseek": ProviderConfig(
                    base_url="https://api.deepseek.com",
                    api_key=deepseek_api_key,
                ),
            },
            models={
                "chat": ModelConfig(
                    provider="deepseek",
                    model_id="deepseek-flash",
                ),
            },
        )

        # 创建事件消费者
        self.chat_consumer = AsyncConsumer(
            partial(
                log_chat_event,
                providers_by_adapter=providers_by_adapter,
                user_resolver=self.user_resolver,
                conversation_resolver=self.conver_resolver,
            )
        )
        self.poke_consumer = AsyncConsumer(
            partial(reply_to_poke, actions=self.action_router)
        )
        self.chat_demo = ChatDemo(
            llm=self.llm,
            actions=self.action_router,
            test_qq=test_qq,
        )
        self.message_consumer = AsyncConsumer(self.chat_demo.handle)

        # 订阅事件
        chat_kinds: tuple[EventKind, ...] = ("chat.message", "chat.poke", "chat.recall")
        for kind in chat_kinds:
            self.dispatcher.subscribe(kind, self.chat_consumer.receive)

        self.dispatcher.subscribe("chat.poke", self.poke_consumer.receive)

        self.dispatcher.subscribe("chat.message", self.message_consumer.receive)

    def register_adapter(self, adapter: NapCatAdapter) -> None:
        """注册实例提供的能力。"""
        self.action_router.register(adapter.adapter_id, adapter.providers)

    async def run(self) -> None:
        try:
            await self.bus.start()

            self.chat_consumer.start()
            self.poke_consumer.start()
            self.message_consumer.start()

            await self.adapter.start()
            await self.adapter.run()
        finally:
            await self.bus.stop()
            await asyncio.gather(
                self.chat_consumer.stop(),
                self.poke_consumer.stop(),
                self.message_consumer.stop(),
            )


async def main() -> None:
    setup_logging()
    runtime = Runtime(
        napcat_token=os.environ["NAPCAT_TOKEN"],
        deepseek_api_key=os.environ["DEEPSEEK_API_KEY"],
        test_qq=os.environ["TEST_QQ"],
    )
    await runtime.run()


if __name__ == "__main__":
    asyncio.run(main())
