import asyncio
from collections.abc import Mapping
from traceback import format_tb

from lunia import xmlite
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    PokeEvent,
    RecallEvent,
    TextSegment,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.formatters.ui import format_display_name
from lunia.harness.conversation import ConvService
from lunia.harness.models import PromptInjection
from lunia.llm.models import Message, StreamEnd, StreamEvent, TextDelta
from lunia.logging import get_logger, opt_in_debug_enabled
from lunia.resolvers.conversation import ConversationResolver
from lunia.resolvers.username import UserNameResolver

from .context import Context
from .perception import perceive
from .state import ActorIdentity, ActorState, Focus

logger = get_logger(__name__)
FEEDBACK_TIMEOUT = 10.0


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
        xmlite_prompt: str,
        private_allowlist: tuple[str, ...],
        group_trigger: str,
        providers_by_adapter: Mapping[str, AdapterProviders],
        user_resolver: UserNameResolver,
        conversation_resolver: ConversationResolver,
    ) -> None:
        self._identity = identity
        self._state = ActorState()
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
        self._max_turns = max_turns
        self._contexts: dict[ConversationKey, Context] = {}
        self._perception_prompt = perception_prompt
        # Condition.wait 取消时会重新获取条件锁。慢速感知不能占住它，否则确认超时也会被阻塞。
        self._snapshot_lock = asyncio.Lock()
        self._condition = asyncio.Condition()
        self._pending: dict[ConversationKey, EventEnvelope] = {}
        self._worker: asyncio.Task[None] | None = None
        self._closing = False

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
        injections.append(PromptInjection(self._xmlite_prompt, key="xmlite"))
        return tuple(injections)

    async def _chat(
        self,
        envelope: EventEnvelope,
        messages: list[Message],
        feedback: set[str],
    ) -> None:
        """按生成顺序处理完整的 XMLite 指令。"""
        event = envelope.event
        adapter_id = envelope.adapter_id

        if adapter_id is None:
            return

        key = ConversationKey.of(envelope)

        # focus 跨轮保持，不在单次 LLM 请求结束后重置。
        self._state.activity = "chatting"
        focus = Focus(
            adapter_id=adapter_id,
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
        )
        self._state.focus = focus

        parser = xmlite.XMLiteParser()

        def finish() -> None:
            for issue in parser.finish():
                logger.warning("XMLite 诊断：%s", issue.message)

        async def on_event(delta: StreamEvent) -> None:
            if isinstance(delta, StreamEnd):
                finish()
            elif isinstance(delta, TextDelta):
                for item in parser.feed(delta.text):
                    match item:
                        case xmlite.Speech(text):
                            await self._send_speech(focus, text, feedback)
                        case xmlite.Intent(text):
                            logger.debug("XMLite 意图：%r", text)
                        case xmlite.Poke() | xmlite.PokeSelf():
                            await self._send_poke(focus, key, item)
                        case xmlite.Diagnostic(message):
                            logger.warning("XMLite 诊断：%s", message)

        try:
            await self._harness.generate(
                messages,
                model=self._chat_model,
                injections=self._build_injections(),
                stream=True,
                on_event=on_event,
            )
        finally:
            # 流中断时没有 StreamEnd；正常结束后再次清空不会重复产出诊断。
            finish()

    async def _send_speech(self, focus: Focus, text: str, feedback: set[str]) -> None:
        sent = await self._actions.execute(
            SendMessage(
                adapter_id=focus.adapter_id,
                conversation_type=focus.conversation_type,
                conversation_id=focus.conversation_id,
                content=text,
            )
        )
        if isinstance(sent, SendMessageResult) and sent.feedback is not None:
            event = sent.feedback.event
            if isinstance(event, MessageEvent):
                feedback.add(event.payload.message_id)
                return
        logger.warning("Speech 缺少有效反馈信封，无法确认是否入库")

    async def _find_poke_target(self, key: ConversationKey, name: str) -> str | None:
        """按入库顺序倒查当前会话已感知的显示名称。"""
        before = None
        while page := await self._history.conversation(key, before=before):
            for _, envelope in page:
                event = envelope.event
                users = [(event.actor_id, event.actor_name, event.actor_alias)]
                if isinstance(event, PokeEvent):
                    poke = event.payload
                    users.append((poke.target_id, poke.target_name, poke.target_alias))
                elif isinstance(event, RecallEvent):
                    recall = event.payload
                    users.append(
                        (recall.sender_id, recall.sender_name, recall.sender_alias)
                    )
                for user_id, nickname, alias in users:
                    if not user_id or user_id == key.account_id:
                        continue
                    if format_display_name(user_id, nickname, alias) == name:
                        return user_id
            before = page[-1][0]
        return None

    async def _send_poke(
        self, focus: Focus, key: ConversationKey, item: xmlite.Poke | xmlite.PokeSelf
    ) -> None:
        providers = self._providers_by_adapter.get(focus.adapter_id)
        if (
            focus.conversation_type not in ("private", "group")
            or providers is None
            or providers.message is None
        ):
            logger.warning("XMLite 当前会话不支持戳一戳")
            return

        if isinstance(item, xmlite.PokeSelf):
            user_id = key.account_id
        elif item.target is None:
            if focus.conversation_type != "private":
                logger.warning("XMLite 无参数 poke 仅限私聊")
                return
            user_id = focus.conversation_id
        else:
            user_id = await self._find_poke_target(key, item.target)
            if user_id is None:
                logger.warning("XMLite 未找到戳一戳目标 %r", item.target)
                return

        # send_poke 没有反馈信封，仅由平台的自身 PokeEvent 记录经历。
        await self._actions.execute(
            Poke(
                focus.adapter_id,
                focus.conversation_type,
                focus.conversation_id,
                user_id,
            )
        )

    def _should_respond(self, envelope: EventEnvelope) -> bool:
        """判断事件是否应触发回复。

        排除自身回流；群消息需命中触发词，戳一戳仅在目标为自身时触发。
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

        if isinstance(event, PokeEvent):
            return (
                event.conversation_type in ("private", "group")
                and event.actor_id is not None
                and event.payload.target_id == event.account_id
            )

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

    def start(self) -> asyncio.Task[None]:
        """启动唯一的响应任务，供 Runtime 观察异常退出。"""
        if self._worker is not None:
            raise RuntimeError("Actor 响应任务已启动")
        self._closing = False
        self._state.presence = "online"
        self._worker = asyncio.create_task(self._respond(), name="actor-response")
        return self._worker

    async def drain(self) -> None:
        """外部触发已停止，完成在途生成和已登记的响应。"""
        worker = self._worker
        if worker is None:
            return
        try:
            async with self._condition:
                self._closing = True
                self._condition.notify_all()
            await worker
        finally:
            await self.cancel_responses()

    async def cancel_responses(self) -> None:
        """排空失败或被取消时也回收响应任务。"""
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    def stop(self) -> None:
        """停止角色，置为离线并重置活动与焦点。"""
        self._state.presence = "offline"
        self._state.activity = "idle"
        self._state.focus = None

    def _should_perceive(self, envelope: EventEnvelope) -> bool:
        # 当前所有订阅的聊天事件都可感知，触发词和白名单只约束回应。
        return True

    async def handle(self, envelope: EventEnvelope) -> None:
        """只完成感知和登记，不等待响应。"""
        if not self._should_perceive(envelope):
            return
        async with self._snapshot_lock:
            resolved = await perceive(
                envelope,
                history=self._history,
                providers_by_adapter=self._providers_by_adapter,
                user_resolver=self._user_resolver,
                conversation_resolver=self._conversation_resolver,
            )
            if resolved is None:
                return
            async with self._condition:
                if isinstance(
                    resolved.event, (MessageEvent, PokeEvent)
                ) and self._should_respond(resolved):
                    # 更新同一会话的触发信封，保留首次登记位置。
                    self._pending[ConversationKey.of(resolved)] = resolved
                self._condition.notify_all()

    async def _respond(self) -> None:
        while True:
            async with self._condition:
                await self._condition.wait_for(lambda: self._pending or self._closing)
                if not self._pending:
                    return
            # 只有此任务取走待响应会话；等待快照锁时感知仍可合并触发。
            async with self._snapshot_lock:
                key = next(iter(self._pending))
                envelope = self._pending.pop(key)
                # 取走触发到建立快照之间，不能插入新的感知提交。
                if key not in self._contexts:
                    self._contexts[key] = Context(self._max_turns)
                try:
                    messages = await self._contexts[key].sync(self._history, key)
                except Exception:
                    logger.exception("Actor 同步上下文失败")
                    continue

            feedback: set[str] = set()
            try:
                await self._run_turn(envelope, messages, feedback)
            except BaseException:
                # 取消时仍核对已发送的消息，确认失败不能覆盖原始异常。
                if feedback:
                    try:
                        await self._confirm_speech(key, feedback)
                    except Exception as error:
                        logger.error(
                            "响应中断后确认反馈失败 error_type=%s", type(error).__name__
                        )
                raise
            if feedback:
                await self._confirm_speech(key, feedback)

    async def _confirm_speech(self, key: ConversationKey, pending: set[str]) -> None:
        """整轮共享一个等待期限。确认失败必须阻止下一次快照。"""
        try:
            async with asyncio.timeout(FEEDBACK_TIMEOUT):
                async with self._condition:
                    while pending:
                        for message_id in tuple(pending):
                            if await self._history.has_self_message(key, message_id):
                                pending.remove(message_id)
                        if pending:
                            await self._condition.wait()
        except TimeoutError:
            logger.error("Speech 入库确认超时，停止响应，未确认数量=%d", len(pending))
            raise

    async def _run_turn(
        self, resolved: EventEnvelope, messages: list[Message], feedback: set[str]
    ) -> None:
        try:
            await self._chat(resolved, messages, feedback)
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
