from collections.abc import Mapping

from lunia.core.providers.group import MAX_MEMBERS, GroupMember, GroupMemberList
from lunia.logging import get_logger

from ..api import NapCatAPI

logger = get_logger(__name__)


def _data(response: Mapping[str, object]) -> object:
    code = response.get("retcode")
    if response.get("status") == "ok" and type(code) is int and code == 0:
        return response.get("data")
    return None


def _member(
    data: object, group_id: str, user_id: str | None = None
) -> GroupMember | None:
    if not isinstance(data, dict) or str(data.get("group_id", group_id)) != group_id:
        return None
    uid = str(data.get("user_id", user_id))
    if (
        not uid.isascii()
        or not uid.isdecimal()
        or uid.startswith("0")
        or (user_id is not None and uid != user_id)
    ):
        return None
    nickname = data.get("nickname")
    card = data.get("card")
    return GroupMember(
        group_id,
        uid,
        nickname if isinstance(nickname, str) else None,
        card if isinstance(card, str) else None,
    )


class NapCatGroupProvider:
    def __init__(self, api: NapCatAPI) -> None:
        self._api = api

    async def get_member(self, group_id: str, user_id: str) -> GroupMember | None:
        try:
            response = await self._api.group.get_group_member_info(
                group_id=group_id, user_id=user_id
            )
        except Exception:
            logger.warning("NapCat 群成员资料查询失败", exc_info=True)
            return None
        return _member(_data(response), group_id, user_id)

    async def list_members(
        self, group_id: str, *, limit: int = MAX_MEMBERS
    ) -> GroupMemberList | None:
        if type(limit) is not int or not 1 <= limit <= MAX_MEMBERS:
            raise ValueError(f"成员数量限制应为 1 到 {MAX_MEMBERS} 的整数")
        try:
            response = await self._api.group.get_group_member_list(group_id=group_id)
        except Exception:
            logger.warning("NapCat 群成员列表查询失败", exc_info=True)
            return None
        rows = _data(response)
        if not isinstance(rows, list):
            return None
        members: list[GroupMember] = []
        for row in rows[:limit]:
            member = _member(row, group_id)
            if member is None:
                return None
            members.append(member)
        return GroupMemberList(tuple(members), truncated=len(rows) > limit)
