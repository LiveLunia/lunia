from collections.abc import Callable, Mapping

from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import SendMessageResult
from lunia.core.events.models import ConversationType, EventEnvelope
from lunia.logging import get_logger

from .api import NapCatAPI

type MessageSentHandler = Callable[
    [ConversationType, str, str, str],
    EventEnvelope | None,
]


logger = get_logger(__name__)


class NapCatMessageProvider:
    """将平台无关的消息与戳一戳操作映射到 NapCat 消息接口。"""

    def __init__(
        self, api: NapCatAPI, on_message_sent: MessageSentHandler | None = None
    ) -> None:
        self._api = api
        self._on_message_sent = on_message_sent

    async def send_message(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        content: str,
    ) -> SendMessageResult:
        if conversation_type == "group":
            response = await self._api.message.send_msg(
                message_type="group",
                group_id=conversation_id,
                message=content,
            )
        elif conversation_type == "private":
            response = await self._api.message.send_msg(
                message_type="private",
                user_id=conversation_id,
                message=content,
            )
        else:
            raise ValueError(f"不支持的会话类型: {conversation_type}")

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
                    content,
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
    ) -> None:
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


class NapCatUserProvider:
    """通过 NapCat API 提供用户名称信息。"""

    def __init__(self, api: NapCatAPI) -> None:
        self._api = api

    async def get_user_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
    ) -> tuple[str | None, str | None] | None:
        """获取用户昵称与会话别名"""
        try:
            if conversation_type == "group":
                response = await self._api.group.get_group_member_info(
                    group_id=conversation_id,
                    user_id=user_id,
                )
                alias_field = "card"

            elif conversation_type == "private":
                response = await self._api.user.get_stranger_info(
                    user_id=user_id,
                )
                alias_field = "remark"

            else:
                return None

            if response.get("status") != "ok":
                return None
            if response.get("retcode") != 0:
                return None

            data = response.get("data")

            if not isinstance(data, dict):
                return None

            nickname = data.get("nickname")
            alias = data.get(alias_field)

            if not isinstance(nickname, str):
                nickname = None

            if not isinstance(alias, str):
                alias = None

            return nickname, alias

        except Exception:
            logger.warning("NapCat 用户资料查询失败", exc_info=True)
            return None


class NapCatConversationProvider:
    """通过 NapCat API 查询群聊名称，私聊或查询失败返回 None。"""

    def __init__(self, api: NapCatAPI) -> None:
        self._api = api

    async def get_conversation_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
    ) -> str | None:
        try:
            if conversation_type == "group":
                response = await self._api.group.get_group_info(
                    group_id=conversation_id,
                )

            else:
                return None

            if response.get("status") != "ok":
                return None
            if response.get("retcode") != 0:
                return None

            data = response.get("data")

            if not isinstance(data, dict):
                return None

            conversation_name = data.get("group_name")

            if not isinstance(conversation_name, str):
                conversation_name = None

            return conversation_name

        except Exception:
            logger.warning("NapCat 群聊资料查询失败", exc_info=True)
            return None


def _require_success(operation: str, response: Mapping[str, object]) -> None:
    status = response.get("status")
    retcode = response.get("retcode")
    if status == "ok" and retcode == 0:
        return

    reason = response.get("wording") or response.get("message")
    raise ActionRejectedError(
        f"NapCat 拒绝 {operation}: status={status!r}, retcode={retcode!r}, "
        f"reason={reason!r}"
    )
