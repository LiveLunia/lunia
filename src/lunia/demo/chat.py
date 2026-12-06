from urllib.parse import urlsplit

from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import SendMessage
from lunia.core.actions.router import ActionRouter
from lunia.core.events.models import (
    EventEnvelope,
    ImageSegment,
    MessageEvent,
    MessageSegment,
    TextSegment,
)
from lunia.core.logging import get_logger
from lunia.harness.conversation import ConvService
from lunia.harness.session import SessionKey
from lunia.llm.models import (
    ContentPart,
    ImagePart,
    Message,
    TextPart,
    to_text,
)
from lunia.resources.store import ResourceStore, URLSource

logger = get_logger(__name__)


class ChatDemo:
    """早期 LLM 对话演示处理器，不再由 Runtime 装配（已由 Actor 接管）。

    仅保留用于回归测试及 ImageSegment 接入 ResourceStore 的参考。
    """

    def __init__(
        self,
        harness: ConvService,
        actions: ActionRouter,
        resources: ResourceStore,
        *,
        chat_model: str,
        private_allowlist: tuple[str, ...],
        group_trigger: str,
    ) -> None:
        self._harness = harness
        self._actions = actions
        self._resources = resources
        self._chat_model = chat_model
        self._private_allowlist = frozenset(private_allowlist)
        self._group_trigger = group_trigger.casefold()

    def _to_content(
        self,
        segments: tuple[MessageSegment, ...],
    ) -> tuple[ContentPart, ...]:
        """将事件消息段转换为模型输入内容。"""
        content: list[ContentPart] = []
        for segment in segments:
            match segment:
                case TextSegment(text=text):
                    content.append(TextPart(text=text))

                case ImageSegment(url=url):
                    try:
                        parsed = urlsplit(url or "")
                    except ValueError:
                        parsed = None
                    if (
                        url
                        and parsed is not None
                        and parsed.scheme in ("http", "https")
                        and (hostname := parsed.hostname)
                        and not any(char.isspace() for char in hostname)
                    ):
                        source = URLSource(url)
                        resource = self._resources.register(source=source)
                        content.append(ImagePart(resource.id))
                    else:
                        logger.warning("图片缺少有效 URL，跳过该消息段")

                case _:
                    pass

        return tuple(content)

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

        if (
            event.conversation_type == "group"
            and self._group_trigger not in text.casefold()
        ):
            return

        if (
            event.conversation_type == "private"
            and event.conversation_id not in self._private_allowlist
        ):
            return

        key = SessionKey(
            adapter_id=envelope.adapter_id,
            conversation_type=event.conversation_type,
            conversation_id=event.conversation_id,
        )

        try:
            content = self._to_content(event.payload.segments)

            if not any(
                isinstance(part, ImagePart)
                or (isinstance(part, TextPart) and part.text.strip())
                for part in content
            ):
                logger.debug("未获取到有效内容，跳过本轮")
                return

            message = Message(role="user", content=content)
            result = await self._harness.chat(key, message, model=self._chat_model)
            response = to_text(result.response.message)

            if not response.strip():
                return

            action = SendMessage(
                adapter_id=envelope.adapter_id,
                conversation_type=event.conversation_type,
                conversation_id=event.conversation_id,
                content=response,
            )

            await self._actions.execute(action)

        except ActionRejectedError as exc:
            logger.error("消息发送失败: %s", exc)
        except Exception:
            logger.exception("LLM 对话处理失败")
