import asyncio
import time
from typing import Any

from lunia.core.events.bus import EventBus
from lunia.core.events.models import (
    ConversationType,
    EventEnvelope,
    MessageEvent,
    MessagePayload,
    TextSegment,
    UnknownSegment,
)
from lunia.core.logging import get_logger
from lunia.core.providers import AdapterProviders

from .api import NapCatAPI
from .client import NapCatClient
from .parser import parse_chat
from .provider import (
    NapCatConversationProvider,
    NapCatMessageProvider,
    NapCatUserProvider,
)

logger = get_logger(__name__)


class NapCatAdapter:
    """解析事件并上报至 Lunia 事件总线, 管理 Client 生命周期"""

    def __init__(
        self,
        adapter_id: str,
        bus: EventBus,
        url: str,
        token: str,
    ) -> None:
        self.adapter_id = adapter_id
        self._account_id: str | None = None
        self._bus = bus
        self._client = NapCatClient(
            url,
            token,
            on_event=self.on_event,
        )
        self._api = NapCatAPI(self._client)
        self.providers = AdapterProviders(
            message=NapCatMessageProvider(
                self._api,
                on_message_sent=self._on_message_sent,
            ),
            user=NapCatUserProvider(self._api),
            conversation=NapCatConversationProvider(self._api),
        )
        self._accepting_events = True
        self._task: asyncio.Task[None] | None = None

    def on_event(self, data: dict[str, Any]) -> None:
        """同步解析上报并将聊天事件入队。"""
        if not self._accepting_events:
            return

        try:
            self_id = data.get("self_id")
            if type(self_id) is int or isinstance(self_id, str):
                self._account_id = str(self_id)
            event = parse_chat(data)
        except Exception:
            # 隔离单条外部上报的解析失败，发布异常由调用方处理。
            logger.exception(
                "NapCat 上报解析失败，已跳过: post_type=%s, notice_type=%s",
                data.get("post_type"),
                data.get("notice_type"),
            )
            return

        if event is None:
            return

        if isinstance(event, MessageEvent):
            for segment in event.payload.segments:
                if isinstance(segment, UnknownSegment):
                    logger.debug("未知消息类型: %s", segment.original_type)
        # logger.debug("NapCat 事件解析: %r", data)
        # logger.debug("Lunia 解析结果: %r", event)

        envelope = EventEnvelope(
            adapter_id=self.adapter_id,
            event=event,
        )

        accepted = self._bus.publish(envelope)
        if not accepted:
            logger.debug(
                "NapCat 事件未被 EventBus 接收: %s",
                event.kind,
            )

    def _on_message_sent(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        content: str,
        message_id: str,
    ) -> None:
        """将本 Adapter 成功发出的消息合成为自身 MessageEvent 回流至 EventBus。

        不依赖平台 message_sent 上报，确保上层统一感知自身发送的消息。
        """
        if not self._accepting_events:
            return

        if not self._account_id:
            logger.warning("自身发送事件创建失败：账号 ID 尚未获取")
            return

        text = TextSegment(text=content)
        payload = MessagePayload(
            message_id=message_id,
            segments=(text,),
        )
        event = MessageEvent(
            platform="qq",
            account_id=self._account_id,
            actor_id=self._account_id,
            actor_name=None,
            actor_alias=None,
            conversation_type=conversation_type,
            conversation_id=conversation_id,
            conversation_name=None,
            timestamp=int(time.time()),
            payload=payload,
        )

        envelope = EventEnvelope(
            adapter_id=self.adapter_id,
            event=event,
        )

        accepted = self._bus.publish(envelope)
        if not accepted:
            logger.warning(
                "NapCat 事件未被 EventBus 接收: %s",
                event.kind,
            )

    async def start(self) -> None:
        if self._task is not None:
            raise RuntimeError("NapCatAdapter 已启动")

        self._accepting_events = True
        self._task = asyncio.create_task(
            self._client.run(),
            name=f"napcat-{self.adapter_id}",
        )

    async def run(self) -> None:
        if self._task is None:
            raise RuntimeError("NapCatAdapter 尚未启动")

        # 等待方取消时保留连接，已接收的事件仍可能需要发送回复。
        await asyncio.shield(self._task)

    def stop_accepting_events(self) -> None:
        """停止发布上报，连接继续接收待完成的 API 响应。"""
        self._accepting_events = False

    async def stop(self) -> None:
        self.stop_accepting_events()
        task = self._task
        if task is None:
            return

        if not task.done() and not task.cancelling():
            task.cancel()
        stopped = asyncio.gather(task, return_exceptions=True)

        try:
            (result,) = await asyncio.shield(stopped)
        except asyncio.CancelledError:
            # 连接正在执行关闭流程，调用方的取消仍须向上传递。
            await stopped
            raise
        finally:
            if self._task is task:
                self._task = None

        if isinstance(result, BaseException) and not isinstance(
            result, asyncio.CancelledError
        ):
            raise result
