from lunia.core.events.models import ConversationType
from lunia.core.providers import GroupProvider
from lunia.logging import get_logger

from ..api import NapCatAPI

logger = get_logger(__name__)


class NapCatUserProvider:
    """通过 NapCat API 提供用户名称信息。"""

    def __init__(self, api: NapCatAPI, group: GroupProvider) -> None:
        self._group = group
        self._api = api

    async def get_user_name(
        self,
        conversation_type: ConversationType,
        conversation_id: str,
        user_id: str,
    ) -> tuple[str | None, str | None] | None:
        """获取用户昵称与会话别名"""
        if conversation_type == "group":
            member = await self._group.get_member(conversation_id, user_id)
            return (member.nickname, member.alias) if member else None
        if conversation_type != "private":
            return None

        try:
            response = await self._api.user.get_stranger_info(user_id=user_id)
            if response.get("status") != "ok":
                return None
            if response.get("retcode") != 0:
                return None

            data = response.get("data")

            if not isinstance(data, dict):
                return None

            nickname = data.get("nickname")
            alias = data.get("remark")

            if not isinstance(nickname, str):
                nickname = None

            if not isinstance(alias, str):
                alias = None

            return nickname, alias

        except Exception:
            logger.warning("NapCat 用户资料查询失败", exc_info=True)
            return None
