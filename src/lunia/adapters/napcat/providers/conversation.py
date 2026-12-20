from lunia.core.events.models import ConversationType
from lunia.logging import get_logger

from ..api import NapCatAPI

logger = get_logger(__name__)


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
