from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import SendMessage
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import EventEnvelope, MessageEvent, TextSegment
from lunia.core.logging import get_logger
from lunia.harness.conversation import ConvService
from lunia.harness.session import SessionKey
from lunia.llm.models import Message, TextPart, to_text

logger = get_logger(__name__)


class ChatDemo:
    """临时 LLM 对话用例，用于验证完整的消息链路。"""

    def __init__(
        self,
        harness: ConvService,
        actions: ActionRouter,
        test_qq: str,
    ) -> None:
        self._harness = harness
        self._actions = actions
        self._test_qq = test_qq

    async def handle(self, envelope: EventEnvelope) -> None:
        """处理聊天事件并调用 LLM 回复。"""
        event = envelope.event

        if not isinstance(event, MessageEvent):
            return

        if event.actor_id == event.account_id:
            return

        if envelope.adapter_id is None:
            logger.warning("聊天事件缺少 Adapter 来源")
            return

        text = "".join(
            segment.text
            for segment in event.payload.segments
            if isinstance(segment, TextSegment)
        ).strip()

        if not text:
            return

        if event.conversation_type == "group" and "lunia" not in text.lower():
            return

        if (
            event.conversation_type == "private"
            and event.conversation_id != self._test_qq
        ):
            return

        key = SessionKey(
            adapter_id=envelope.adapter_id,
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
        )

        try:
            message = Message(role="user", content=(TextPart(text),))
            result = await self._harness.chat(key, message)
            content = to_text(result.response.message)
            if not content:
                return

            action = SendMessage(
                adapter_id=envelope.adapter_id,
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                content=content,
            )

            await self._actions.execute(action)

        except ActionRejectedError as exc:
            logger.error("消息发送失败: %s", exc)
        except Exception:
            logger.exception("LLM 对话处理失败")
