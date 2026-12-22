from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from functools import partial

from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import RecallAccepted, SendMessageResult
from lunia.core.actions.segments import OutboundSegment, SendReply
from lunia.core.events.models import (
    ConversationType,
    EventEnvelope,
    MessageEvent,
    MessageSegment,
    RecallEvent,
)
from lunia.core.history.store import ConversationKey, HistoryStore
from lunia.core.identity import MessageKey
from lunia.core.providers.message import ForwardNode, ForwardReader
from lunia.logging import get_logger
from lunia.resources.store import ResourceStore

from ..api import NapCatAPI
from ..encoder import encode_message
from ..parser import parse_message, parse_segments

type MessageSentHandler = Callable[
    [ConversationType, str, tuple[MessageSegment, ...], str],
    EventEnvelope | None,
]


logger = get_logger(__name__)
MAX_SENT = 1024


class NapCatMessageProvider:
    """将平台无关的消息与戳一戳操作映射到 NapCat 消息接口。"""

    def __init__(
        self,
        api: NapCatAPI,
        on_message_sent: MessageSentHandler | None = None,
        *,
        adapter_id: str | None = None,
        account: Callable[[], str | None] = lambda: None,
        allowed: Callable[[ConversationKey], bool] = lambda _: True,
        publish: Callable[[EventEnvelope], bool] | None = None,
    ) -> None:
        self._api = api
        self._allowed = allowed
        self._on_message_sent = on_message_sent
        self._adapter_id = adapter_id
        self._account = account
        self._history: HistoryStore | None = None
        self._resources: ResourceStore | None = None
        self._sent: OrderedDict[MessageKey, str] = OrderedDict()
        self._private_sent: OrderedDict[MessageKey, str] = OrderedDict()
        self._publish = publish
        self._sending: dict[tuple[str, str], int] = {}
        self._early: dict[tuple[str, str], list[EventEnvelope]] = {}

    def bind_stores(
        self, history: HistoryStore, resources: ResourceStore | None = None
    ) -> None:
        self._history = history
        self._resources = resources
        self._sent.clear()
        self._private_sent.clear()

    def _scope(self, kind: str, cid: str) -> ConversationKey:
        return ConversationKey(self._adapter_id, self._account() or "", kind, cid)

    async def _confirmed(
        self, target: MessageKey, scope: ConversationKey
    ) -> EventEnvelope:
        mid = target.message_id
        if (
            not self._history
            or not scope.adapter_id
            or not scope.account_id
            or scope != target.conversation
            or target.event_id is not None
            or not isinstance(mid, str)
            or not mid.isascii()
            or not mid.isdecimal()
        ):
            raise ActionRejectedError("消息目标缺少可验证的会话或平台身份")
        result = await self._history.lookup_message(scope, mid)
        envelope = result.envelope
        if (
            not envelope
            or not isinstance(envelope.event, MessageEvent)
            or envelope.event.platform != "qq"
            or MessageKey.of(envelope) != target
            or self._account() != scope.account_id
        ):
            raise ActionRejectedError("目标消息不可用、冲突或已撤回")
        return envelope

    async def _private_original(
        self, adapter_id: str | None, account: str, mid: str
    ) -> EventEnvelope | None:
        if (
            not self._history
            or not adapter_id
            or adapter_id != self._adapter_id
            or not account
            or self._account() != account
            or not mid.isascii()
            or not mid.isdecimal()
            or mid.startswith("0")
        ):
            return None
        original = await self._history.unique_sent_private_message(
            adapter_id, account, mid
        )
        if (
            not original
            or original.event.platform != "qq"
            or self._account() != account
        ):
            return None
        key = MessageKey.of(original)
        if (
            not key.conversation.conversation_id.isascii()
            or not key.conversation.conversation_id.isdecimal()
            or key.conversation.conversation_id.startswith("0")
        ):
            return None
        # 还在排队入库的同号回执也属于冲突证据。
        for receipts in (self._private_sent, self._sent):
            for known, eid in receipts.items():
                if (
                    known.conversation.account_id == account
                    and known.message_id == mid
                    and (known != key or eid != original.event_id)
                ):
                    return None
        return original

    async def resolve_private_recall(
        self, adapter_id: str, event: RecallEvent
    ) -> ConversationKey | None:
        if (
            event.platform != "qq"
            or event.conversation_type != "private"
            or event.actor_id != event.account_id
            or event.payload.sender_id != event.account_id
        ):
            return None
        original = await self._private_original(
            adapter_id, event.account_id, event.payload.message_id
        )
        if original is None:
            return None
        scope = ConversationKey.of(original)
        if not self._allowed(scope) or (
            event.conversation_id and event.conversation_id != scope.conversation_id
        ):
            return None
        self._private_sent.pop(MessageKey.of(original), None)
        return scope

    async def recall_message(self, target: MessageKey) -> RecallAccepted:
        scope = target.conversation
        private = scope.conversation_type == "private"
        receipts = self._private_sent if private else self._sent
        if (
            scope.conversation_type not in ("private", "group")
            or target not in receipts
        ):
            raise ActionRejectedError("缺少本次运行的消息发送凭据")
        if private:
            envelope = await self._private_original(
                scope.adapter_id, scope.account_id, target.message_id or ""
            )
            if not envelope or MessageKey.of(envelope) != target:
                raise ActionRejectedError("自身私聊消息无法唯一确认")
        else:
            envelope = await self._confirmed(
                target, self._scope("group", scope.conversation_id)
            )
        if (
            envelope.event.actor_id != scope.account_id
            or receipts.get(target) != envelope.event_id
            or target.message_id is None
        ):
            raise ActionRejectedError("目标与发送凭据不一致")
        # 在下一次让出执行权前消耗凭据，拒绝并发重复撤回及结果未知时的重试。
        del receipts[target]
        response = await self._api.message.delete_msg(target.message_id)
        _require_success("delete_msg", response)
        return RecallAccepted(target)

    def defer_echo(self, envelope: EventEnvelope) -> bool:
        event = envelope.event
        scope = (event.conversation_type, event.conversation_id)
        if (
            self._publish is None
            or scope not in self._sending
            or event.actor_id != event.account_id
        ):
            return False
        self._early.setdefault(scope, []).append(envelope)
        return True

    @contextmanager
    def _sending_to(self, scope: tuple[str, str]) -> Iterator[None]:
        # 平台可能先上报自身消息。先发布携带稳定身份的回执，再由感知层按消息 ID 去重。
        self._sending[scope] = self._sending.get(scope, 0) + 1
        try:
            yield
        finally:
            self._sending[scope] -= 1
            if not self._sending[scope]:
                del self._sending[scope]
                for envelope in self._early.pop(scope, []):
                    if self._publish and not self._publish(envelope):
                        logger.error(
                            "自身上报未进入 EventBus event_id=%s", envelope.event_id
                        )

    async def read_forward(
        self, key: ConversationKey, forward_id: str, *, max_nodes: int, max_chars: int
    ) -> tuple[ForwardNode, ...] | None:
        if (
            not self._adapter_id
            or key.adapter_id != self._adapter_id
            or not self._allowed(key)
            or self._account() != key.account_id
            or not forward_id
            or len(forward_id) > 512
            or not forward_id.isascii()
            or not forward_id.isprintable()
            or ":" in forward_id
        ):
            return None
        response = await self._api.message.get_forward_msg(id=forward_id, timeout=3.0)
        if (
            self._account() != key.account_id
            or response.get("status") != "ok"
            or type(response.get("retcode")) is not int
            or response["retcode"] != 0
        ):
            return None
        data = response.get("data")
        items = data.get("messages") if isinstance(data, dict) else data
        return self._parse_forward(key, items, max_nodes, max_chars)

    def _parse_forward(
        self, key: ConversationKey, items: object, max_nodes: int, max_chars: int
    ) -> tuple[ForwardNode, ...] | None:
        if self._account() != key.account_id or key.adapter_id != self._adapter_id:
            return None
        if not isinstance(items, list) or not 0 < len(items) <= max_nodes:
            return None
        nodes = []
        remaining = 256
        char_limit = max_chars
        for item in items:
            if not isinstance(item, dict):
                return None
            if item.get("type") == "node":
                item = item.get("data")
                if not isinstance(item, dict):
                    return None
            sender = item.get("sender") or {}
            body = item.get("message", item.get("content"))
            if (
                not isinstance(sender, dict)
                or not isinstance(body, list)
                or not 0 < len(body) <= remaining
            ):
                return None
            name = (
                sender.get("card")
                or sender.get("nickname")
                or item.get("nickname")
                or item.get("name")
                or "未知发送者"
            )
            if not isinstance(name, str) or len(name) > 128:
                return None
            remaining -= len(body)
            max_chars -= len(name)
            embedded: dict[int, ForwardReader] = {}
            for index, raw in enumerate(body):
                if (
                    not isinstance(raw, dict)
                    or not isinstance(raw.get("data"), dict)
                    or not isinstance(raw.get("type"), str)
                ):
                    return None
                fields = raw["data"]
                # NapCat 的内层 ID 不能独立查询，content 已包含真实节点。
                if raw["type"] == "forward" and "content" in fields:
                    embedded[index] = partial(
                        self._parse_forward,
                        key,
                        fields["content"],
                        max_nodes,
                        char_limit,
                    )
                if len(raw["type"]) > 64:
                    return None
                for field in ("qq", "id", "file_id", "file", "url", "path"):
                    value = fields.get(field)
                    if value is not None and (
                        type(value) not in (int, str) or len(str(value)) > 8192
                    ):
                        return None
                if raw["type"] == "text":
                    value = fields.get("text")
                    if not isinstance(value, str):
                        return None
                    max_chars -= len(value)
                if max_chars < 0:
                    return None
            nodes.append(
                ForwardNode(" ".join(name.splitlines()), parse_segments(body), embedded)
            )
        return tuple(nodes)

    async def read_message(
        self, key: ConversationKey, message_id: str
    ) -> MessageEvent | None:
        if (
            not self._adapter_id
            or key.adapter_id != self._adapter_id
            or key.conversation_type not in ("private", "group")
            or not self._allowed(key)
            or not message_id.isascii()
            or not message_id.isdecimal()
            or not key.account_id.isdecimal()
            or not key.conversation_id.isdecimal()
        ):
            return None
        response = await self._api.message.get_msg(message_id, timeout=3.0)
        if (
            not self._allowed(key)
            or response.get("status") != "ok"
            or type(response.get("retcode")) is not int
            or response["retcode"] != 0
        ):
            return None
        data = response.get("data")
        if not isinstance(data, dict):
            return None
        sender = data.get("sender")
        segments = data.get("message")
        user = data.get("user_id")
        if (
            str(data.get("message_id")) != message_id
            or str(data.get("self_id")) != key.account_id
            or data.get("message_type") != key.conversation_type
            or not isinstance(sender, dict)
            or not str(user).isdecimal()
            or str(sender.get("user_id")) != str(user)
            or not isinstance(segments, list)
            or not segments
            or len(segments) > 256
            or not all(
                isinstance(s, dict)
                and isinstance(s.get("type"), str)
                and isinstance(s.get("data"), dict)
                for s in segments
            )
            or type(data.get("time")) is not int
            or data.get("post_type") not in (None, "message", "message_sent")
            or (data.get("post_type") == "message_sent" and str(user) != key.account_id)
        ):
            return None
        if key.conversation_type == "group":
            if str(data.get("group_id")) != key.conversation_id:
                return None
        # 只接受能由发送者独立确认对端的入站私聊。自发消息需另行验证。
        elif (
            data.get("group_id") is not None
            or str(user) == key.account_id
            or str(user) != key.conversation_id
            or data.get("sub_type") != "friend"
            # NapCat 的入站好友消息可省略 target_id，发送者与账号已分别核实。
            or ("target_id" in data and str(data["target_id"]) != key.conversation_id)
            or ("target_id" not in data and data.get("post_type") != "message")
        ):
            return None
        return parse_message(data)

    async def send_message(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        segments: tuple[OutboundSegment, ...],
        *,
        account_id: str,
    ) -> SendMessageResult:
        if conversation_type not in ("group", "private"):
            raise ValueError(f"不支持的会话类型: {conversation_type}")
        scope = self._scope(conversation_type, conversation_id)
        if not self._allowed(scope) or not account_id or scope.account_id != account_id:
            raise ActionRejectedError("发送账号已变更或未确认")
        wire, submitted = await encode_message(scope, segments, self._resources)
        if self._account() != (scope.account_id or None):
            raise ActionRejectedError("发送准备期间账号变更")
        if isinstance(segments[0], SendReply):
            await self._confirmed(segments[0].target, scope)
        with self._sending_to((conversation_type, conversation_id)):
            response = await self._api.message.send_msg(
                message_type=conversation_type,
                group_id=conversation_id if conversation_type == "group" else None,
                user_id=conversation_id if conversation_type == "private" else None,
                message=wire,
            )
            if self._account() != (scope.account_id or None):
                _require_success("send_msg", response)
                logger.warning("发送期间账号变更，跳过自身反馈")
                return SendMessageResult()
            result = self._receipt(
                response, conversation_type, conversation_id, submitted
            )
            if (
                result.message_id
                and isinstance(result.feedback, EventEnvelope)
                and scope.account_id
                and scope.adapter_id
            ):
                key = MessageKey(scope, result.message_id)
                receipts = (
                    self._private_sent if conversation_type == "private" else self._sent
                )
                receipts[key] = result.feedback.event_id
                receipts.move_to_end(key)
                if len(receipts) > MAX_SENT:
                    receipts.popitem(last=False)
            return result

    def _receipt(
        self,
        response: Mapping[str, object],
        conversation_type: ConversationType,
        conversation_id: str,
        segments: tuple[MessageSegment, ...],
    ) -> SendMessageResult:
        _require_success("send_msg", response)

        data = response.get("data")
        message_id: object = data.get("message_id") if isinstance(data, dict) else None

        if type(message_id) is int:
            message_id = str(message_id)

        if not isinstance(message_id, str) or not message_id.strip():
            return SendMessageResult()

        feedback = None
        if self._on_message_sent is not None:
            try:
                feedback = self._on_message_sent(
                    conversation_type,
                    conversation_id,
                    segments,
                    message_id,
                )
            except Exception:
                logger.warning("自身消息事件回流失败", exc_info=True)

        return SendMessageResult(message_id, feedback)

    async def send_poke(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
        *,
        account_id: str,
    ) -> None:
        if (
            not self._allowed(self._scope(conversation_type, conversation_id))
            or not account_id
            or self._account() != account_id
        ):
            raise ActionRejectedError("戳一戳账号已变更或未确认")
        if conversation_type == "group":
            response = await self._api.message.send_poke(
                group_id=conversation_id,
                user_id=user_id,
            )
        elif conversation_type == "private":
            response = await self._api.message.send_poke(user_id=user_id)
        else:
            raise ValueError(f"不支持的会话类型: {conversation_type}")

        _require_success("send_poke", response)


def _require_success(operation: str, response: Mapping[str, object]) -> None:
    status = response.get("status")
    retcode = response.get("retcode")
    if status == "ok" and type(retcode) is int and retcode == 0:
        return

    reason = response.get("wording") or response.get("message")
    raise ActionRejectedError(
        f"NapCat 拒绝 {operation}: status={status!r}, retcode={retcode!r}, "
        f"reason={reason!r}"
    )
