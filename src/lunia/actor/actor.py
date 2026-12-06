from collections.abc import Mapping

from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import SendMessage
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    TextSegment,
)
from lunia.core.logging import get_logger
from lunia.core.providers import AdapterProviders
from lunia.formatters.actor import format_actor_event
from lunia.harness.conversation import ConvService
from lunia.harness.models import PromptInjection
from lunia.harness.session import SessionKey
from lunia.llm.models import Message, TextPart, to_text
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.event import resolve_event
from lunia.resolvers.username import UserNameResolver

from .state import ActorIdentity, ActorState, Focus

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

    def _build_injections(self) -> tuple[PromptInjection, ...]:
        """构造本次对话的提示词注入条目。"""
        return (
            PromptInjection(
                content=self._system_prompt,
                position="system",
            ),
        )

    async def _chat(
        self,
        envelope: EventEnvelope,
        perception: str,
    ) -> None:
        """围绕当前消息事件执行一轮对话，并将非空回复经 ActionRouter 发出。"""
        event = envelope.event
        adapter_id = envelope.adapter_id

        if adapter_id is None:
            return

        key = SessionKey(
            adapter_id=adapter_id,
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
        )

        # focus 跨轮保持，不在单次 LLM 请求结束后重置。
        self._state.activity = "chatting"
        self._state.focus = Focus(
            adapter_id=adapter_id,
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
        )

        message = Message(
            role="user",
            content=(TextPart(perception),),
        )

        result = await self._harness.chat(
            key,
            message,
            model=self._chat_model,
            injections=self._build_injections(),
        )

        response = to_text(result.response.message)

        if not response.strip():
            return

        await self._actions.execute(
            SendMessage(
                adapter_id=adapter_id,
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                content=response,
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

    async def handle(self, envelope: EventEnvelope) -> None:
        """处理单条原始事件：完成感知补全、角色视角格式化与行为分发。

        未触发回复的事件仅记入调试日志；内部捕获执行异常，避免中断消费循环。
        """
        resolved = await resolve_event(
            envelope,
            providers_by_adapter=self._providers_by_adapter,
            user_resolver=self._user_resolver,
            conversation_resolver=self._conversation_resolver,
        )

        perception = format_actor_event(resolved.event)

        logger.debug("Actor perception:\n%s", perception)

        if not self._should_respond(resolved):
            return

        try:
            match resolved.event:
                case MessageEvent():
                    await self._chat(resolved, perception)

                case _:
                    pass

        except ActionRejectedError as exc:
            logger.error("Actor 行动被拒绝: %s", exc)

        except Exception:
            logger.exception("Actor 行为执行失败")
