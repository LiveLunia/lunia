import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from lunia import xmlite
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import Poke, SendMessage, SendMessageResult
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    EventEnvelope,
    MessageEvent,
    ObservationEvent,
    ObservationPayload,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.harness.conversation import ConvService
from lunia.harness.models import PromptInjection
from lunia.llm.models import (
    ImageInputError,
    Message,
    StreamEnd,
    StreamEvent,
    TextDelta,
)
from lunia.logging import (
    RequestScope,
    get_logger,
    request_scope,
    trace,
)

from .pacing import Pacing
from .state import ActorIdentity, Focus
from .targets import RequestTargets
from .vision import ObservationSource

if TYPE_CHECKING:
    from .response import Feedback

logger = get_logger(__name__)


class _ObservationRejected(Exception):
    pass


class _PerceiveHandoff(Exception):
    def __init__(self, instruction: xmlite.Perceive) -> None:
        self.instruction = instruction


@dataclass(slots=True)
class Generation:
    """单步生成中的授权与顺序执行；跨步计时及反馈由调用方持有。"""

    envelope: EventEnvelope
    focus: Focus
    targets: RequestTargets
    pacing: Pacing
    feedback: Feedback
    identity: ActorIdentity
    history: HistoryStore
    actions: ActionRouter
    publish: Callable[[EventEnvelope], bool] | None
    can_poke: bool

    async def run(
        self,
        harness: ConvService,
        model: str,
        messages: list[Message],
        injections: tuple[PromptInjection, ...],
        source: ObservationSource | None = None,
    ) -> xmlite.Perceive | None:
        parser = xmlite.XMLiteParser()
        missing_feedback = False
        observed = False
        scope = RequestScope()
        active: str | None = None

        def diagnostic(message: str) -> None:
            preview = scope.preview(message)
            trace("Diagnostic: status=ignored %s", preview)
            logger.warning("XMLite 诊断：%s", preview)

        def finish() -> None:
            for issue in parser.finish():
                diagnostic(issue.message)
            scope.flush()

        async def on_event(delta: StreamEvent) -> None:
            nonlocal missing_feedback, active, observed
            if isinstance(delta, StreamEnd):
                if source is not None and not observed:
                    diagnostic("视觉请求缺少有效 Observation")
                finish()
            elif isinstance(delta, TextDelta):
                for item in parser.feed(delta.text):
                    if scope.enabled and not isinstance(item, xmlite.Diagnostic):
                        active = type(item).__name__
                        trace("%s: parsed", active)
                        if isinstance(
                            item, xmlite.Speech | xmlite.Observation | xmlite.Intent
                        ):
                            trace(
                                "  text: %s",
                                scope.preview(item.text).replace("\n", "\n    "),
                            )
                        elif isinstance(item, xmlite.Poke):
                            trace(
                                "  target: %s",
                                scope.preview(item.target or "(private)"),
                            )
                        elif isinstance(item, xmlite.Perceive):
                            trace(
                                "  index: %s%d",
                                "m" if item.kind == "message" else "#",
                                item.index,
                            )
                    if (
                        source is not None
                        and not observed
                        and isinstance(
                            item,
                            xmlite.Speech
                            | xmlite.Poke
                            | xmlite.PokeSelf
                            | xmlite.Recall
                            | xmlite.Perceive,
                        )
                    ):
                        trace("  status=rejected reason=observation_required")
                        logger.warning(
                            "XMLite 诊断：Observation 发布前拒绝 %s",
                            type(item).__name__,
                        )
                        active = None
                        continue
                    match item:
                        case xmlite.Speech():
                            if not await self._send_speech(item):
                                missing_feedback = True
                        case xmlite.Recall():
                            await self.targets.recall(
                                item.index, self.history, self.actions
                            )
                        case xmlite.Observation(text):
                            if observed:
                                diagnostic("忽略重复 Observation")
                            else:
                                observed = self._record_observation(source, text)
                        case xmlite.Perceive():
                            if missing_feedback:
                                raise RuntimeError("无法确认前置 Speech，停止感知续接")
                            trace("  status=handoff")
                            raise _PerceiveHandoff(item)
                        case xmlite.Intent():
                            trace("  status=ignored reason=intent")
                        case xmlite.Poke() | xmlite.PokeSelf():
                            await self._send_poke(item)
                        case xmlite.Diagnostic(message):
                            diagnostic(message)
                    active = None

        with request_scope.set(scope):
            try:
                await harness.generate(
                    messages,
                    model=model,
                    injections=injections,
                    stream=True,
                    on_event=on_event,
                )
            except _ObservationRejected:
                return
            except _PerceiveHandoff as handoff:
                return handoff.instruction
            except ImageInputError:
                if scope.label:
                    trace("Stream: status=rejected reason=image_input")
                raise
            except ActionRejectedError:
                trace("  status=rejected reason=action")
                raise
            except asyncio.CancelledError:
                trace("%s: status=cancelled", active or "Stream")
                raise
            except Exception as exc:
                trace(
                    "%s: status=failed error_type=%s",
                    active or "Stream",
                    type(exc).__name__,
                )
                raise
            finally:
                # 流中断时没有 StreamEnd；正常结束后再次清空不会重复产出诊断。
                finish()
        return None

    def _record_observation(
        self,
        source: ObservationSource | None,
        text: str,
    ) -> bool:
        envelope = self.envelope
        event = envelope.event
        if source is None or self.publish is None:
            trace("  permission=denied status=ignored reason=unauthorized")
            logger.warning("忽略未获授权的 Observation")
            return False
        trace("  permission=allowed")
        if ";base64," in text.lower() or "base64://" in text.lower():
            trace("  status=ignored reason=binary")
            logger.warning("忽略包含二进制数据的 Observation")
            return False
        record = EventEnvelope(
            ObservationEvent(
                platform=event.platform,
                account_id=event.account_id,
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                conversation_name=event.conversation_name,
                actor_id=event.account_id,
                actor_name=self.identity.name,
                actor_alias=None,
                timestamp=int(time.time()),
                payload=ObservationPayload(
                    source.resource_id, text, source.source_event_id
                ),
            ),
            envelope.adapter_id,
        )
        if not self.publish(record):
            trace("  status=failed reason=event_bus")
            logger.error("Observation 未进入 EventBus event_id=%s", record.event_id)
            raise _ObservationRejected
        self.feedback.add(("observation", record.event_id))
        trace("  status=published event_id=%s", record.event_id)
        return True

    async def _send_speech(
        self,
        speech: xmlite.Speech,
    ) -> bool:
        targets = self.targets
        focus = self.focus
        pacing = self.pacing
        segments = await targets.segments(speech, self.history)
        if segments is None:
            return True  # 未提交，无待确认反馈。
        trace("  permission=allowed")
        await pacing.wait(speech.text)
        sent = await self.actions.execute(
            SendMessage(
                adapter_id=focus.adapter_id,
                conversation_type=focus.conversation_type,
                conversation_id=focus.conversation_id,
                segments=segments,
                account_id=targets.key.account_id,
            )
        )
        if isinstance(sent, SendMessageResult):
            pacing.mark_sent()
            if (
                sent.feedback is not None
                and isinstance(sent.feedback.event, MessageEvent)
                and ConversationKey.of(sent.feedback) == targets.key
                and sent.feedback.event.actor_id == targets.key.account_id
                and sent.message_id
                and sent.message_id == sent.feedback.event.payload.message_id
            ):
                event = sent.feedback.event
                self.feedback.add(("speech", sent.feedback.event_id))
                trace(
                    "  status=sent event_id=%s message_id=%s",
                    sent.feedback.event_id,
                    event.payload.message_id,
                )
                return True
            self.feedback.add(("unknown", ""))
        trace("  status=unconfirmed reason=missing_feedback")
        logger.warning("Speech 缺少有效反馈信封，无法确认是否入库")
        return False

    async def _send_poke(self, item: xmlite.Poke | xmlite.PokeSelf) -> None:
        focus = self.focus
        key = self.targets.key
        if focus.conversation_type not in ("private", "group") or not self.can_poke:
            trace("  status=rejected reason=unsupported")
            logger.warning("XMLite 当前会话不支持戳一戳")
            return

        if isinstance(item, xmlite.PokeSelf):
            user_id = key.account_id
        elif item.target is None:
            if focus.conversation_type != "private":
                trace("  status=rejected reason=private_only")
                logger.warning("XMLite 无参数 poke 仅限私聊")
                return
            user_id = focus.conversation_id
        else:
            user_id = self.targets.user(item.target)
            if user_id is None:
                trace("  status=rejected reason=unknown_target")
                scope = request_scope.get()
                logger.warning(
                    "XMLite 未找到戳一戳目标 %r",
                    scope.preview(item.target) if scope else item.target,
                )
                return

        # send_poke 没有反馈信封，仅由平台的自身 PokeEvent 记录经历。
        await self.actions.execute(
            Poke(
                focus.adapter_id,
                focus.conversation_type,
                focus.conversation_id,
                user_id,
                account_id=key.account_id,
            )
        )
        trace("  status=executed user_id=%s", user_id)
