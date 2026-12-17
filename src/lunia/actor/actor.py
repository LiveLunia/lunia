import asyncio
from collections.abc import Mapping
from traceback import format_tb

from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    PokeEvent,
    TextSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.formatters.actor import format_actor_event
from lunia.harness.conversation import ConvService
from lunia.harness.models import PromptInjection
from lunia.llm.models import to_text
from lunia.logging import PERCEPTION_LOGGER_NAME, get_logger, opt_in_debug_enabled
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.event import resolve_event
from lunia.resolvers.username import UserNameResolver

from .context import Context
from .state import ActorIdentity, ActorState, Focus

logger = get_logger(__name__)
perception_logger = get_logger(PERCEPTION_LOGGER_NAME)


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
        max_turns: int = 20,
        perception_prompt: str = "",
        harness: ConvService,
        actions: ActionRouter,
        chat_model: str,
        system_prompt: str,
        private_allowlist: tuple[str, ...],
        group_trigger: str,
        providers_by_adapter: Mapping[str, AdapterProviders],
        user_resolver: UserNameResolver,
        conversation_resolver: ConversationResolver,
    ) -> None:
        self._identity = identity
        self._state = ActorState()
        self._system_prompt = system_prompt
        self._chat_model = chat_model
        self._private_allowlist = frozenset(private_allowlist)
        self._group_trigger = group_trigger.casefold()
        self._providers_by_adapter = providers_by_adapter
        self._user_resolver = user_resolver
        self._conversation_resolver = conversation_resolver
        self._harness = harness
        self._actions = actions
        self._history = history
        self._max_turns = max_turns
        self._contexts: dict[ConversationKey, Context] = {}
        self._perception_prompt = perception_prompt
        self._lock = asyncio.Lock()

    def _build_injections(self) -> tuple[PromptInjection, ...]:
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
        return tuple(injections)

    async def _chat(
        self,
        envelope: EventEnvelope,
    ) -> None:
        """围绕当前消息事件执行一轮对话，并将非空回复经 ActionRouter 发出。"""
        event = envelope.event
        adapter_id = envelope.adapter_id

        if adapter_id is None:
            return

        key = ConversationKey.of(envelope)

        # focus 跨轮保持，不在单次 LLM 请求结束后重置。
        self._state.activity = "chatting"
        self._state.focus = Focus(
            adapter_id=adapter_id,
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
        )

        if key not in self._contexts:
            self._contexts[key] = Context(self._max_turns)
        messages = await self._contexts[key].sync(self._history, key)
        result = await self._harness.generate(
            messages,
            model=self._chat_model,
            injections=self._build_injections(),
        )

        response = to_text(result.response.message)

        if not response.strip():
            logger.debug("模型返回空白回复，跳过发送")
            return

        sent = await self._actions.execute(
            SendMessage(
                adapter_id=adapter_id,
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                content=response,
            )
        )

        # 同一信封也可能在邮箱后方排队，下一次生成前先确认这次经历。
        if isinstance(sent, SendMessageResult) and sent.feedback is not None:
            await self._perceive(sent.feedback)

    async def _reply_to_poke(self, envelope: EventEnvelope) -> None:
        """处理戳一戳事件并执行回戳"""

        event = envelope.event

        if not isinstance(event, PokeEvent):
            return

        if envelope.adapter_id is None:
            return

        if event.payload.target_id != event.account_id:
            return

        user_id = event.actor_id

        if user_id is None or user_id == event.account_id:
            return

        if event.conversation_type in ("group", "private"):
            await self._actions.execute(
                Poke(
                    adapter_id=envelope.adapter_id,
                    conversation_type=event.conversation_type,
                    conversation_id=event.conversation_id,
                    user_id=user_id,
                )
            )

    def _should_respond(self, envelope: EventEnvelope) -> bool:
        """判断事件是否应触发回复。

        排除自身行为以防回流自激；私聊允许非文本段，群聊需纯文本命中触发词。
        """
        event = envelope.event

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

        if isinstance(event, MessageEvent):
            segments = event.payload.segments
            if event.conversation_type == "group":
                text = "".join(
                    segment.text
                    for segment in segments
                    if isinstance(segment, TextSegment)
                ).strip()
                return self._group_trigger in text.casefold()
            if not any(
                not isinstance(segment, TextSegment) or segment.text.strip()
                for segment in segments
            ):
                return False

        return True

    @property
    def identity(self) -> ActorIdentity:
        return self._identity

    def start(self) -> None:
        """启动角色并置为在线状态。"""
        self._state.presence = "online"

    def stop(self) -> None:
        """停止角色，置为离线并重置活动与焦点。"""
        self._state.presence = "offline"
        self._state.activity = "idle"
        self._state.focus = None

    def _should_perceive(self, envelope: EventEnvelope) -> bool:
        # 当前所有订阅的聊天事件都可感知，触发词和白名单只约束回应。
        return True

    async def _perceive(self, envelope: EventEnvelope) -> EventEnvelope | None:
        if not self._should_perceive(envelope):
            return None
        event = envelope.event
        if isinstance(event, MessageEvent) and event.actor_id == event.account_id:
            if await self._history.has_self_message(
                ConversationKey.of(envelope), event.payload.message_id
            ):
                return None

        resolved = await resolve_event(
            envelope,
            providers_by_adapter=self._providers_by_adapter,
            user_resolver=self._user_resolver,
            conversation_resolver=self._conversation_resolver,
        )

        await self._history.append(resolved)

        perception = format_actor_event(resolved.event)

        perception_logger.info("%s", perception)

        return resolved

    async def handle(self, envelope: EventEnvelope) -> None:
        # 与 Runtime 单邮箱一致，直接并发调用也不能交错更新角色状态和行为反馈。
        async with self._lock:
            resolved = await self._perceive(envelope)
            if resolved is not None:
                await self._respond(resolved)

    async def _respond(self, resolved: EventEnvelope) -> None:
        should_respond = self._should_respond(resolved)
        logger.debug(
            "Actor 响应判断 event_type=%s should_respond=%s",
            resolved.event.kind,
            should_respond,
        )
        if not should_respond:
            return

        try:
            match resolved.event:
                case MessageEvent():
                    await self._chat(resolved)

                case PokeEvent():
                    await self._reply_to_poke(resolved)

                case _:
                    pass

        except ActionRejectedError:
            logger.error(
                "Actor 行动被拒绝 event_type=%s",
                resolved.event.kind,
                exc_info=opt_in_debug_enabled(),
            )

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
