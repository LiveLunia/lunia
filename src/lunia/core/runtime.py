import asyncio
from contextlib import AsyncExitStack

from lunia.actor.actor import Actor, ActorIdentity
from lunia.adapters.napcat.adapter import MEDIA_HOSTS, NapCatAdapter
from lunia.config import ConfigError, RuntimeConfig, load_config, pin_actor_id
from lunia.config import history_path as actor_history_path
from lunia.core.actions.router import ActionRouter
from lunia.core.cache import ConversationCache, UserNameCache
from lunia.core.events.bus import EventBus
from lunia.core.events.consumer import AsyncConsumer
from lunia.core.events.dispatcher import EventDispatcher
from lunia.core.events.models import EventKind
from lunia.core.history.store import HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.harness import ConvService, HarnessEngine, SessionStore
from lunia.llm.manager import LLMManager
from lunia.logging import get_logger, protect_credentials, setup_logging
from lunia.paths import Home
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver
from lunia.resources.repository import ResourceRepository
from lunia.resources.storage import LocalBlobStorage
from lunia.resources.store import ResourceStore
from lunia.tools.executor import ToolExecutor
from lunia.tools.registry import ToolRegistry

logger = get_logger(__name__)
DRAIN_TIMEOUT = 60.0


class Runtime:
    """进程内核心模块装配与运行生命周期编排器。"""

    def __init__(self, config: RuntimeConfig, *, home: Home | None = None) -> None:
        home = home or Home.resolve()
        history_path = actor_history_path(config.actor.id, home)
        if home.config.exists():
            pin_actor_id(home, config.actor.id)
        self.started = asyncio.Event()
        self._forced = False
        self._draining: asyncio.Task[None] | None = None

        # 创建事件分发
        self.dispatcher = EventDispatcher()
        self.bus = EventBus(self.dispatcher)

        # 创建 NapCat 事件适配器与连接
        self.adapter = NapCatAdapter(
            account_id=config.napcat.account_id,
            event_filter=config.napcat.event_filter,
            adapter_id=config.napcat.adapter_id,
            bus=self.bus,
            url=config.napcat.url,
            token=config.napcat.token,
        )

        # 创建缓存
        self.user_cache = UserNameCache()
        self.conver_cache = ConversationCache()

        # 创建 Resolver
        self.user_resolver = UserNameResolver(self.user_cache)
        self.conver_resolver = ConversationResolver(
            self.conver_cache,
        )

        # 创建资源管理器
        resource_root = history_path.parent / "resources"
        self.resources = ResourceStore(
            repository=ResourceRepository(resource_root / "resources.db"),
            storage=LocalBlobStorage(resource_root / "blobs"),
            allowed_hosts=MEDIA_HOSTS,
        )

        self.history = HistoryStore(history_path)

        # 实例能力由 ActionRouter 与 resolve_event 共用。
        providers_by_adapter: dict[str, AdapterProviders] = {}
        self.action_router = ActionRouter(providers_by_adapter)
        self._adapters: list[NapCatAdapter] = []
        self.register_adapter(self.adapter)

        # 注册 LLMManager
        self.llm = LLMManager(
            providers=config.providers,
            models=config.models,
            resources=self.resources,
        )

        # 创建 Harness
        self.session_store = SessionStore()
        self.tool_registry = ToolRegistry()
        self.tool_executor = ToolExecutor(self.tool_registry)
        self.harness_engine = HarnessEngine(self.llm, self.tool_executor)

        self.harness = ConvService(
            engine=self.harness_engine,
            store=self.session_store,
            max_turns=config.max_turns,
        )

        # 创建 Actor
        self.actor = Actor(
            policy=config.actor.policy,
            identity=ActorIdentity(
                id=config.actor.id,
                name=config.actor.name,
            ),
            history=self.history,
            publish=self.bus.publish,
            resources=self.resources,
            context=config.actor.context,
            model_config=config.models[config.actor.chat_model],
            perception_prompt=config.actor.perception_prompt,
            injections=config.actor.injections,
            pacing=config.actor.pacing,
            quotes=config.actor.quotes,
            forwards=config.actor.forwards,
            chat_model=config.actor.chat_model,
            system_prompt=config.actor.system_prompt,
            xmlite_prompt=config.actor.xmlite_prompt,
            private_allowlist=config.actor.private_allowlist,
            group_trigger=config.actor.group_trigger,
            providers_by_adapter=providers_by_adapter,
            user_resolver=self.user_resolver,
            conversation_resolver=self.conver_resolver,
            harness=self.harness,
            actions=self.action_router,
        )

        # 创建事件消费者
        self.actor_consumer = AsyncConsumer(
            self.actor.handle,
            delivery=self.bus.delivery,
        )
        # 订阅事件
        actor_kinds: tuple[EventKind, ...] = (
            "chat.message",
            "chat.poke",
            "chat.recall",
            "actor.observation",
        )
        for kind in actor_kinds:
            self.dispatcher.subscribe(kind, self.actor_consumer.receive)

    def register_adapter(self, adapter: NapCatAdapter) -> None:
        """按 adapter_id 注册实例提供的能力。"""
        adapter.bind_stores(self.history, self.resources)
        self.action_router.register(adapter.adapter_id, adapter.providers)
        self._adapters.append(adapter)

    async def run(self) -> None:
        """启动运行时各组件，退出或异常时保证执行逆序清理。"""
        queue_workers: tuple[asyncio.Task[None], ...] = ()
        try:
            await self.history.start()
            self.action_router.ledger = self.history.ledger
            if self.history.ledger:
                self.bus.delivery.on_gap = self.history.ledger.gap
            await self.resources.start()
            delivery = await self.bus.start()
            perception = self.actor_consumer.start()
            queue_workers = (delivery, perception, *self.resources.workers)
            response = self.actor.start()

            await self.adapter.start()
            self.started.set()
            logger.info("Lunia 运行时已启动，正在连接平台。")
            connection = asyncio.create_task(self.adapter.run())
            try:
                workers = {delivery: "EventBus", perception: "感知", response: "响应"}
                workers.update(
                    {task: task.get_name() for task in self.resources.workers}
                )
                done, _ = await asyncio.wait(
                    [connection, *workers], return_when=asyncio.FIRST_COMPLETED
                )
                for worker, name in workers.items():
                    if worker in done:
                        if not worker.cancelled():
                            worker.result()
                        raise RuntimeError(f"{name}任务意外退出")
                await connection
            finally:
                # 仅回收等待者，Adapter.run 用 shield 保留实际连接供排空使用。
                connection.cancel()
                await asyncio.gather(connection, return_exceptions=True)
        except BaseException as run_error:
            try:
                await self._shutdown(queue_workers)
            except Exception as shutdown_error:
                if shutdown_error is not run_error:
                    logger.exception("Runtime 退出清理失败")
            raise
        else:
            await self._shutdown(queue_workers)

    def stop_accepting_events(self) -> None:
        """停止外部上报，保留连接用于处理在途回包。"""
        for adapter in self._adapters:
            adapter.stop_accepting_events()

    def interrupt_drain(self) -> None:
        """升级正在进行的停止，不取消外层退出栈。可早于排空任务创建。"""
        self._forced = True
        if self._draining is not None:
            self._draining.cancel()

    async def _drain(self) -> None:
        async with asyncio.timeout(DRAIN_TIMEOUT):
            await self.bus.queue.join()
            await self.actor_consumer.mailbox.join()
            await self.actor.drain()

    async def _shutdown(self, queue_workers: tuple[asyncio.Task[None], ...]) -> None:
        """经 AsyncExitStack 按依赖逆序排空并释放资源。

        先停收新事件并保留连接处理在途回包，最后关闭 LLM 与 ResourceStore。
        """
        # 按注册的逆序清理，任一阶段失败时仍会执行剩余步骤。
        async with AsyncExitStack() as cleanup:
            cleanup.push_async_callback(self.resources.close)
            cleanup.push_async_callback(self.llm.close)
            cleanup.push_async_callback(self.adapter.stop)
            cleanup.push_async_callback(self.history.close)
            cleanup.callback(self.actor.stop)
            cleanup.push_async_callback(self._stop_perception)
            cleanup.push_async_callback(self.bus.stop)
            self.stop_accepting_events()

            # 先登记所有已接收的外部触发。排空响应期间总线和感知仍处理自身回流。
            try:
                if not self._forced and not any(w.done() for w in queue_workers):
                    self._draining = asyncio.create_task(
                        self._drain(), name="runtime-drain"
                    )
                    # 消费链退出后 join 可能永远无法完成。各自的 stop 负责回收队列并报告故障。
                    try:
                        done, _ = await asyncio.wait(
                            (self._draining, *queue_workers),
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if self._draining in done:
                            await self._draining
                    finally:
                        if not self._draining.done():
                            self._draining.cancel()
                            await asyncio.gather(self._draining, return_exceptions=True)
            finally:
                self._draining = None
                await self.actor.cancel_responses()

    async def _stop_perception(self) -> None:
        async with asyncio.timeout(5):
            await self.actor_consumer.stop()


def configured_runtime(home: Home | None = None) -> Runtime:
    """按 CLI 默认配置构建单次运行的实例。"""
    try:
        home = home or Home.resolve()
        config = load_config(home.config)
        protect_credentials(
            config.napcat.token, *(p.api_key for p in config.providers.values())
        )
        setup_logging(home)
        return Runtime(config, home=home)
    except ConfigError as exc:
        raise SystemExit(f"启动配置错误：{exc}") from None


async def main() -> None:
    await configured_runtime().run()


if __name__ == "__main__":
    asyncio.run(main())
