from dataclasses import dataclass

from .conversation import ConversationProvider
from .group import GroupMember, GroupMemberList, GroupProvider
from .message import MessageProvider
from .user import UserProvider

__all__ = [
    "MessageProvider",
    "UserProvider",
    "GroupMember",
    "GroupMemberList",
    "GroupProvider",
    "ConversationProvider",
    "AdapterProviders",
]


@dataclass(frozen=True, slots=True)
class AdapterProviders:
    """单个 Adapter 实例对外提供的能力集合，由 ActionRouter 与事件补全共享。"""

    message: MessageProvider | None = None
    user: UserProvider | None = None
    conversation: ConversationProvider | None = None
    group: GroupProvider | None = None
