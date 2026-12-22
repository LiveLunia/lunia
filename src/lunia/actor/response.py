import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from itertools import chain
from typing import Literal

from lunia.core.events.models import EventEnvelope, ObservationEvent
from lunia.core.history.store import HISTORY_FAILURES, ConversationKey, HistoryStore
from lunia.llm.models import Message, TextPart
from lunia.logging import conversation, get_logger, trace, turn
from lunia.xmlite import Perceive

from .context import Context
from .forwards import DEFAULT_FORWARDS, ForwardConfig, TurnForwards
from .pacing import Pacing, PacingConfig
from .perception import display_projection
from .quotes import QuoteConfig, RemoteQuotes, TurnQuotes, walk_quotes
from .settings import ContextSettings
from .targets import RequestTargets
from .vision import ObservationSource, TurnImages

logger = get_logger(__name__)
FEEDBACK_TIMEOUT = 10.0
MAX_CONTEXTS = 128
MAX_PERCEPTIONS = 8

type Feedback = set[tuple[Literal["speech", "observation", "unknown"], str]]


class ResponseLoop:
    def __init__(
        self,
        history: HistoryStore,
        max_turns: int | None,
        run_turn: Callable[
            [
                EventEnvelope,
                list[Message],
                Feedback,
                Pacing,
                RequestTargets,
                bool,
                ObservationSource | None,
            ],
            Awaitable[Perceive | None],
        ],
        pacing: PacingConfig,
        quotes: QuoteConfig,
        remote: RemoteQuotes,
        forwards: ForwardConfig = DEFAULT_FORWARDS,
        *,
        settings: ContextSettings,
        measure: Callable[[list[Message], bool, bool], int],
        limit: int,
    ) -> None:
        self._pacing = pacing
        self._quotes = quotes
        self._remote = remote
        self._forwards = forwards
        self._run_turn = run_turn
        self._history = history
        self._max_turns = max_turns
        self._settings = settings
        self._measure = measure
        self._limit = limit
        self._contexts: OrderedDict[ConversationKey, Context] = OrderedDict()
        # Condition.wait 取消时会重新获取条件锁。慢速感知不能占住它，否则确认超时也会被阻塞。
        self.snapshot_lock = asyncio.Lock()
        self._condition = asyncio.Condition()
        self._pending: dict[ConversationKey, EventEnvelope] = {}
        self._confirming: dict[ConversationKey, Feedback] = {}
        self._worker: asyncio.Task[None] | None = None
        self._closing = False

    def start(self) -> asyncio.Task[None]:
        """启动唯一的响应任务，供 Runtime 观察异常退出。"""
        if self._worker is not None:
            raise RuntimeError("Actor 响应任务已启动")
        self._closing = False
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
            await self.cancel()

    async def cancel(self) -> None:
        """排空失败或被取消时也回收响应任务。"""
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    def clear_contexts(self) -> None:
        for context in self._contexts.values():
            context.close()
        self._contexts.clear()

    async def notify(
        self,
        resolved: EventEnvelope,
        should_respond: Callable[[EventEnvelope], bool],
    ) -> None:
        async with self._condition:
            key = ConversationKey.of(resolved)
            if pending := self._confirming.get(key):
                self._ack(key, pending, resolved)
            if should_respond(resolved):
                self._pending[key] = resolved
            self._condition.notify_all()

    async def _respond(self) -> None:
        while True:
            async with self._condition:
                await self._condition.wait_for(lambda: self._pending or self._closing)
                if not self._pending:
                    return
            # 只有此任务取走待响应会话；等待快照锁时感知仍可合并触发。
            async with self.snapshot_lock:
                key = next(iter(self._pending))
                envelope = self._pending.pop(key)
                through = await self._history.cursor()
            context = self._contexts.get(key)
            if context is None:
                context = Context(
                    self._max_turns, self._quotes, self._remote.policy, self._settings
                )
            try:
                messages = await context.sync(
                    self._history, key, trigger=envelope.event_id, through=through
                )
            except HISTORY_FAILURES:
                raise
            except Exception:
                logger.exception("Actor 同步上下文失败")
                continue
            # 快照成功后再淘汰，后续生成只持有消息列表。
            self._contexts[key] = context
            self._contexts.move_to_end(key)
            if len(self._contexts) > MAX_CONTEXTS:
                _, evicted = self._contexts.popitem(last=False)
                evicted.close()

            quotes = TurnQuotes(
                context.messages,
                context.resources,
                self._quotes.max_dereferences,
                self._remote,
            )
            providers = (
                self._remote.providers.get(key.adapter_id) if key.adapter_id else None
            )
            forwards = TurnForwards(
                context,
                providers.message if providers else None,
                self._remote.resources,
                self._forwards,
                self._remote.policy,
            )
            try:
                self._steps = 0
                await self._respond_to(
                    key, envelope, context, messages, quotes, forwards
                )
            finally:
                logger.info(
                    "轮次结束 turn_id=%s",
                    envelope.event_id,
                    extra={"turn_end": envelope.event_id, "steps": self._steps},
                )
                forwards.close()
                quotes.close()

    async def _respond_to(
        self,
        key: ConversationKey,
        envelope: EventEnvelope,
        context: Context,
        messages: list[Message],
        quotes: TurnQuotes,
        forwards: TurnForwards,
    ) -> None:
        turn_id = envelope.event_id
        vision = TurnImages(context, envelope)
        instruction: Perceive | None = None
        limit = MAX_PERCEPTIONS if vision.pending else MAX_PERCEPTIONS + 1
        pacing = Pacing(self._pacing)
        previous_read = ""
        for step in range(limit):
            reading = (
                instruction.index
                if instruction and instruction.kind == "message"
                else None
            )
            if reading is not None and not quotes.select(reading):
                logger.warning("本轮消息读取已达上限")
                return
            vision.select(instruction, forward=forwards.select(instruction))
            label = f"turn_id={turn_id} step={step} continuation={step > 0}"
            try:
                text = ""
                if step:
                    async with self.snapshot_lock:
                        through = await self._history.cursor()
                        trigger = self._pending.pop(key, None)
                    messages = await context.sync(self._history, key, through=through)
                    if trigger:
                        envelope = trigger
                        vision.pending.update(context.unseen_images(envelope))
                    # 补取可能等待平台，必须在快照锁外执行。
                    if quotes.active:
                        text = await quotes.project(context.quote_reader(self._history))
                        messages.append(Message("user", (TextPart(text),)))
                    block = await forwards.project(context, quotes.forwards)
                    if block:
                        messages.append(Message("user", (TextPart(block),)))
                        text = "\n\n".join(filter(None, (text, block)))
                        label += f" forwards={len(forwards.blocks)}"
                        if forwards.selected:
                            index, rid, _ = forwards.selected
                            label += f" forward=#{index} status={forwards.status}"
                    vision.refresh(context, quotes.images | forwards.images)
                display_projection(
                    envelope, context.updates, text if text != previous_read else ""
                )
                previous_read = text
                await vision.inject(
                    messages, context, self._history, label, self._remote.resources
                )
            except HISTORY_FAILURES:
                raise
            except Exception as exc:
                logger.error("感知续接失败 error_type=%s", type(exc).__name__)
                return
            # 续接的临时引用和感知输入已解析，不重复请求平台。
            extra = messages[len(context.entries) :]
            while True:
                available = bool(vision.images or forwards.sources)
                size = self._measure(messages, available, vision.source is not None)
                if size <= self._limit:
                    break
                remaining = await context.trim(self._history, turn_id)
                if remaining is None:
                    logger.error(
                        "当前触发轮、必要提示词及感知输入不可再裁剪，估算输入超过预算 estimated=%d limit=%d",
                        size,
                        self._limit,
                    )
                    return
                messages = remaining + extra
                vision.refresh(context, quotes.images | forwards.images)
                forwards.prune(context, quotes.forwards)
            if vision.source is not None:
                label += f" index=#{vision.index} stable_resource_id={vision.source.resource_id}"
            quotes.snapshot(context.replies)
            targets = RequestTargets.capture(
                key,
                context.messages.snapshot(),
                chain(
                    (e.event for entry in context.entries for e in entry.events),
                    (q.event for q in walk_quotes(context.replies) if q.event),
                    quotes.visible_senders(),
                ),
            )
            self._steps = step + 1
            instruction, published, confirmed = await self._generate_step(
                key,
                envelope,
                messages,
                pacing,
                targets,
                bool(vision.images or forwards.sources),
                vision.source,
                label,
            )
            if not confirmed:
                return
            if instruction is None and (
                not vision.pending or (not published and reading is None)
            ):
                return
            if step + 1 >= limit:
                logger.warning("连续感知达到上限，停止本次响应")
                return

    async def _generate_step(
        self,
        key: ConversationKey,
        envelope: EventEnvelope,
        messages: list[Message],
        pacing: Pacing,
        targets: RequestTargets,
        can_perceive: bool,
        source: ObservationSource | None,
        label: str,
    ) -> tuple[Perceive | None, bool, bool]:
        feedback: Feedback = set()
        try:
            with (
                turn.set(label),
                conversation.set(f"{key.conversation_type}:{key.conversation_id}"),
            ):
                instruction = await self._run_turn(
                    envelope, messages, feedback, pacing, targets, can_perceive, source
                )
        except BaseException:
            # 取消时仍核对已发送的消息，确认失败不能覆盖原始异常。
            if feedback:
                try:
                    await self._confirm_feedback(key, feedback)
                except Exception as error:
                    logger.error(
                        "响应中断后确认反馈失败 error_type=%s", type(error).__name__
                    )
            raise
        published = any(kind == "observation" for kind, _ in feedback)
        if feedback:
            await self._confirm_feedback(key, feedback)
            if not feedback:
                trace("HISTORY confirmed %s", label)
        return instruction, published, not feedback

    @staticmethod
    def _ack(key: ConversationKey, pending: Feedback, saved: EventEnvelope) -> None:
        if ConversationKey.of(saved) != key:
            return
        event = saved.event
        if isinstance(event, ObservationEvent):
            pending.discard(("observation", saved.event_id))
        elif saved.is_lunia_message:
            pending.discard(("speech", saved.event_id))

    async def _confirm_feedback(self, key: ConversationKey, pending: Feedback) -> None:
        """按回执信封确认。查库期间 notify 也可直接核销已提交的信封。"""
        self._confirming[key] = pending
        try:
            async with asyncio.timeout(FEEDBACK_TIMEOUT):
                for kind, eid in tuple(pending):
                    if kind != "unknown" and (saved := await self._history.get(eid)):
                        self._ack(key, pending, saved)
                if pending and ("unknown", "") not in pending:
                    async with self._condition:
                        await self._condition.wait_for(lambda: not pending)
        except TimeoutError:
            if pending:
                logger.error("响应反馈入库确认超时，未确认数量=%d", len(pending))
        finally:
            self._confirming.pop(key, None)
            if pending:
                logger.warning(
                    "反馈未确认，停止本轮续接，后续交互仍可用 count=%d", len(pending)
                )
