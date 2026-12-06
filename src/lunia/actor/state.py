from dataclasses import dataclass
from typing import Literal

from lunia.core.events.models import ConversationType

type Presence = Literal["online", "offline"]
type Activity = Literal["idle", "chatting"]


@dataclass(frozen=True, slots=True)
class ActorIdentity:
    """角色的跨平台身份标识，独立于平台账号 ID。"""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Focus:
    """角色当前关注的会话坐标。

    表达角色注意力落点，可在多轮交互间保持或切换，不与单次 LLM 请求绑定。
    """

    adapter_id: str
    conversation_type: ConversationType
    conversation_id: str


@dataclass(slots=True)
class ActorState:
    """Actor 独占的可变运行状态，当前仅驻留内存。"""

    presence: Presence = "offline"
    activity: Activity = "idle"
    focus: Focus | None = None
