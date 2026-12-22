import asyncio
import time
from typing import Any

from lunia.core.events.bus import EventBus
from lunia.core.events.models import (
    ConversationType,
    EventEnvelope,
    MessageEvent,
    MessagePayload,
    MessageSegment,
    RecallEvent,
    UnknownSegment,
)
from lunia.core.history.store import HistoryStore
from lunia.core.providers import AdapterProviders
from lunia.logging import get_logger
from lunia.resources.store import ResourceStore

from .api import NapCatAPI
from .client import NapCatClient
from .filter import EventFilter
from .parser import parse_chat
from .providers import (
    NapCatConversationProvider,
    NapCatGroupProvider,
    NapCatMessageProvider,
    NapCatUserProvider,
)

logger = get_logger(__name__)
MEDIA_HOSTS = ("multimedia.nt.qq.com.cn", "gchat.qpic.cn", "c2cpicdw.qpic.cn")


class NapCatAdapter:
    """解析事件并上报至 Lunia 事件总线, 管理 Client 生命周期"""

    def __init__(
        self,
        adapter_id: str,
        bus: EventBus,
        url: str,
        token: str,
        account_id: str | None = None,
        event_filter: EventFilter | None = None,
    ) -> None:
        self.adapter_id = adapter_id
        self._expected = account_id
        self._filter = event_filter or EventFilter()
        self._account_id: str | None = None
        self._bus = bus
        self._client = NapCatClient(
            url,
            token,
            on_event=self.on_event,
        )
        self._client.on_disconnect = self._reset_account
        self._api = NapCatAPI(self._client)
        self._messages = NapCatMessageProvider(
            self._api,
            on_message_sent=self._on_message_sent,
            adapter_id=adapter_id,
            account=lambda: self._account_id,
            publish=bus.publish,
            allowed=lambda key: (
                key.platform == "qq"
                and self._account_id == key.account_id
                and self._filter.allows(key.conversation_type, key.conversation_id)
            ),
        )
        group = NapCatGroupProvider(self._api)
        self.providers = AdapterProviders(
            message=self._messages,
            user=NapCatUserProvider(self._api, group),
            group=group,
            conversation=NapCatConversationProvider(self._api),
        )
        self._accepting_events = True
        self._task: asyncio.Task[None] | None = None

    def _reset_account(self) -> None:
        self._account_id = None

    def bind_stores(
        self, history: HistoryStore, resources: ResourceStore | None = None
    ) -> None:
        self._messages.bind_stores(history, resources)

    def on_event(self, data: dict[str, Any]) -> bool | None:
        """返回聊天事件的总线入队结果，未生成信封时返回 None。"""
        if not self._accepting_events:
            return

        try:
            self_id = data.get("self_id")
            if data.get("notice_type") == "friend_recall" and str(
                data.get("user_id")
            ) == str(self_id):
                if self._account_id != str(self_id):
                    logger.warning("忽略登录账号未确认或不匹配的自身私聊撤回")
                    return
            if type(self_id) not in (int, str) or not str(self_id).strip():
                return
            if (self._expected and str(self_id) != self._expected) or (
                self._account_id
                and self._account_id != str(self_id)
                and data.get("post_type") != "meta_event"
            ):
                self._reset_account()
                logger.warning("NapCat 账号不匹配，拒收上报")
                return
            self._account_id = str(self_id)
            event = parse_chat(data)
        except Exception:
            # 隔离单条外部上报的解析失败，发布异常由调用方处理。
            logger.warning("NapCat 上报解析失败，已跳过")
            return

        if event is None:
            return
        # 无对端的自身私聊撤回由消息 Provider 根据原始回执确认实际会话。
        unresolved = (
            isinstance(event, RecallEvent)
            and event.conversation_type == "private"
            and not event.conversation_id
            and event.actor_id == event.account_id
        )
        if not unresolved and not self._filter.allows(
            event.conversation_type, event.conversation_id
        ):
            return

        if isinstance(event, MessageEvent):
            for segment in event.payload.segments:
                if isinstance(segment, UnknownSegment):
                    logger.debug("未知消息类型: %s", segment.original_type)
        envelope = EventEnvelope(
            adapter_id=self.adapter_id,
            event=event,
        )

        if isinstance(event, MessageEvent) and self._messages.defer_echo(envelope):
            return True
        return self._bus.publish(envelope)

    def _on_message_sent(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        segments: tuple[MessageSegment, ...],
        message_id: str,
    ) -> EventEnvelope | None:
        """将本 Adapter 成功发出的消息合成为自身 MessageEvent 回流至 EventBus。

        不依赖平台 message_sent 上报，确保上层统一感知自身发送的消息。
        """
        if not self._account_id:
            logger.warning("自身发送事件创建失败：账号 ID 尚未获取")
            return

        payload = MessagePayload(
            message_id=message_id,
            segments=segments,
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
            lunia_sent=True,
        )

        if not self._bus.publish(envelope):
            logger.error(
                "自身消息未进入 EventBus，发布被拒绝 event_id=%s", envelope.event_id
            )
        # 信封标识待核对的自身消息。即使拒收，也必须让 Actor 等待入库确认。
        return envelope

    @property
    def connected(self) -> bool:
        return self._client.ws is not None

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
        """停止外部上报，保留 API 回包和在途发送的自身反馈。"""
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
