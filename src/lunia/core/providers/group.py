from dataclasses import dataclass
from typing import Protocol

MAX_MEMBERS = 100


@dataclass(frozen=True, slots=True)
class GroupMember:
    group_id: str
    user_id: str
    nickname: str | None
    alias: str | None


@dataclass(frozen=True, slots=True)
class GroupMemberList:
    members: tuple[GroupMember, ...]
    truncated: bool


class GroupProvider(Protocol):
    async def get_member(self, group_id: str, user_id: str) -> GroupMember | None: ...

    async def list_members(
        self, group_id: str, *, limit: int = MAX_MEMBERS
    ) -> GroupMemberList | None: ...
