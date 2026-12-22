import asyncio
from collections.abc import Callable, Mapping
from traceback import format_tb

from lunia import xmlite
from lunia.actor.policy import DEFAULT_POLICY, ActorPolicy
from lunia.actor.settings import ContextSettings
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    PokeEvent,
    TextSegment,
)
from lunia.core.history.store import HISTORY_FAILURES, HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.harness.conversation import ConvService
from lunia.harness.injection import inject_messages
from lunia.harness.models import PromptInjection
from lunia.llm.config import ModelConfig
from lunia.llm.estimate import estimator
from lunia.llm.models import (
    ImageInputError,
    ImagePart,
    Message,
    TextPart,
)
from lunia.logging import (
    get_logger,
    opt_in_debug_enabled,
    trace,
)
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver
from lunia.resources.store import ResourceStore

from .forwards import DEFAULT_FORWARDS, ForwardConfig
from .generation import Generation
from .pacing import DEFAULT_PACING, Pacing, PacingConfig
from .perception import display_event, prepare_event
from .quotes import DEFAULT_QUOTES, QuoteConfig, RemoteQuotes
from .response import Feedback, ResponseLoop
from .state import ActorIdentity, ActorState, Focus
from .targets import RequestTargets
from .vision import ObservationSource

logger = get_logger(__name__)


class Actor:
    """角色主体与行为协调入口。

    独占角色身份、运行状态与系统提示词；接收原始事件，经感知补全和格式化后，
    将对话组装与执行委托给 Harness。
    """

    def __init__(
        self,
        identity: ActorIdentity,
        *,
        history: HistoryStore,
        publish: Callable[[EventEnvelope], bool] | None = None,
        resources: ResourceStore | None = None,
        max_turns: int | None = None,
        context: ContextSettings | None = None,
        model_config: ModelConfig | None = None,
        pacing: PacingConfig = DEFAULT_PACING,
        quotes: QuoteConfig = DEFAULT_QUOTES,
        forwards: ForwardConfig = DEFAULT_FORWARDS,
        perception_prompt: str = "",
        injections: tuple[PromptInjection, ...] = (),
        harness: ConvService,
        actions: ActionRouter,
        chat_model: str,
        system_prompt: str,
        xmlite_prompt: str,
        private_allowlist: tuple[str, ...],
        group_trigger: str,
        providers_by_adapter: Mapping[str, AdapterProviders],
        user_resolver: UserNameResolver,
        conversation_resolver: ConversationResolver,
        policy: ActorPolicy = DEFAULT_POLICY,
    ) -> None:
        self._identity = identity
        self._policy = policy
        self._state = ActorState()
        self._perception_lock = asyncio.Lock()
        self._system_prompt = system_prompt
        self._xmlite_prompt = xmlite_prompt
        self._chat_model = chat_model
        self._private_allowlist = frozenset(private_allowlist)
        self._group_trigger = group_trigger.casefold()
        self._providers_by_adapter = providers_by_adapter
        self._user_resolver = user_resolver
        self._conversation_resolver = conversation_resolver
        self._harness = harness
        self._actions = actions
        self._history = history
        self._publish = publish
        self._resources = resources
        self._perception_prompt = perception_prompt
        self._injections = injections
        settings = context or ContextSettings()
        model = model_config or ModelConfig("", chat_model)
        limit = settings.token_budget
        if model.context_window:
            limit = min(
                limit,
                model.context_window
                - (model.max_tokens or min(4096, max(1, model.context_window // 4))),
            )

        def measure(
            messages: list[Message], can_perceive: bool, observing: bool
        ) -> int:
            assembled = inject_messages(
                messages,
                self._build_injections(
                    can_perceive, observing and self._publish is not None
                ),
            )
            return estimator.input((model.provider, model.model_id), assembled)

        self._responses = ResponseLoop(
            history,
            max_turns,
            self._run_turn,
            pacing,
            quotes,
            RemoteQuotes(providers_by_adapter, resources, user_resolver, policy),
            forwards,
            settings=settings,
            measure=measure,
            limit=limit,
        )

    def _build_injections(
        self, can_perceive: bool, observing: bool
    ) -> tuple[PromptInjection, ...]:
        """构建当前角色的提示词注入条目"""
        injections = [
            PromptInjection(
                content=self._system_prompt,
                key="personality",
                role="system",
                position="start",
            ),
        ]
        if self._perception_prompt:
            injections.append(
                PromptInjection(self._perception_prompt, key="perception")
            )
        injections.append(PromptInjection(self._xmlite_prompt, key="xmlite"))
        for instruction, available in (
            ("perceive", can_perceive),
            ("observation", observing),
        ):
            if available:
                injections.append(
                    PromptInjection(f"[本次可用：{instruction}]", key=instruction)
                )
        return (*injections, *self._injections)

    def _should_respond(self, envelope: EventEnvelope) -> bool:
        """判断事件是否应触发回复。

        排除自身回流；群消息需命中触发词，戳一戳仅在目标为自身时触发。
        """
        event = envelope.event

        if not isinstance(event, (MessageEvent, PokeEvent)):
            return False
        if (
            self._policy.mode(event.conversation_type, event.conversation_id)
            != "interact"
        ):
            return False
        if event.actor_id == event.account_id:
            return False

        if envelope.adapter_id is None:
            logger.warning("聊天事件缺少 Adapter 来源")
            return False

        if (
            event.conversation_type == "private"
            and event.conversation_id not in self._private_allowlist
        ):
            return False

        if isinstance(event, PokeEvent):
            return (
                event.conversation_type in ("private", "group")
                and event.actor_id is not None
                and event.payload.target_id == event.account_id
            )

        segments = event.payload.segments
        if event.conversation_type == "group":
            text = "".join(
                segment.text for segment in segments if isinstance(segment, TextSegment)
            ).strip()
            return self._group_trigger in text.casefold()
        return any(
            not isinstance(segment, TextSegment) or segment.text.strip()
            for segment in segments
        )

    @property
    def identity(self) -> ActorIdentity:
        return self._identity

    def start(self) -> asyncio.Task[None]:
        """启动唯一的响应任务，供 Runtime 观察异常退出。"""
        worker = self._responses.start()
        self._state.presence = "online"
        return worker

    async def drain(self) -> None:
        await self._responses.drain()

    async def cancel_responses(self) -> None:
        await self._responses.cancel()

    def stop(self) -> None:
        """停止角色，置为离线并重置活动与焦点。"""
        self._responses.clear_contexts()
        self._state.presence = "offline"
        self._state.activity = "idle"
        self._state.focus = None

    def _should_perceive(self, envelope: EventEnvelope) -> bool:
        return self._policy.accepts(envelope)

    async def handle(self, envelope: EventEnvelope) -> bool:
        """只完成感知和登记，不等待响应。"""
        if not self._should_perceive(envelope):
            return False
        async with self._perception_lock:
            resolved = await prepare_event(
                envelope,
                history=self._history,
                resources=self._resources,
                providers_by_adapter=self._providers_by_adapter,
                user_resolver=self._user_resolver,
                conversation_resolver=self._conversation_resolver,
            )
            if resolved is None:
                return False
            async with self._responses.snapshot_lock:
                await self._history.append(resolved)
                await self._responses.notify(resolved, self._should_respond)
            display_event(resolved)
            return True

    async def _run_turn(
        self,
        resolved: EventEnvelope,
        messages: list[Message],
        feedback: Feedback,
        pacing: Pacing,
        targets: RequestTargets,
        can_perceive: bool,
        source: ObservationSource | None,
    ) -> xmlite.Perceive | None:
        if resolved.adapter_id is None:
            return None
        event = resolved.event
        focus = Focus(
            resolved.adapter_id, event.conversation_type, event.conversation_id
        )
        self._state.activity = "chatting"
        self._state.focus = focus
        providers = self._providers_by_adapter.get(resolved.adapter_id)
        generation = Generation(
            resolved,
            focus,
            targets,
            pacing,
            feedback,
            self._identity,
            self._history,
            self._actions,
            self._publish,
            providers is not None and providers.message is not None,
        )
        try:
            try:
                return await generation.run(
                    self._harness,
                    self._chat_model,
                    messages,
                    self._build_injections(
                        can_perceive, source is not None and self._publish is not None
                    ),
                    source,
                )
            except ImageInputError as exc:
                trace("PERCEPTION status=rejected fallback=text")
                if not messages or not any(
                    isinstance(part, ImagePart) for part in messages[-1].content
                ):
                    raise
                failure = Message(
                    "user",
                    (TextPart(f"[感知失败：{exc}。未提供图片。]"),),
                )
                return await generation.run(
                    self._harness,
                    self._chat_model,
                    [*messages[:-1], failure],
                    self._build_injections(False, False),
                )
        except ActionRejectedError:
            logger.error(
                "Actor 行动被拒绝 event_type=%s",
                resolved.event.kind,
                exc_info=opt_in_debug_enabled(),
            )

        except HISTORY_FAILURES:
            raise
        except Exception as exc:
            # 上游异常正文可能携带完整的 API 响应。
            debug = opt_in_debug_enabled()
            logger.error(
                "Actor 行为执行失败 event_type=%s error_type=%s%s",
                resolved.event.kind,
                type(exc).__name__,
                "" if debug else "\n" + "".join(format_tb(exc.__traceback__)).rstrip(),
                exc_info=debug,
            )
        return None
