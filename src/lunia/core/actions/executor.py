from lunia.core.providers import AdapterProviders

from .errors import CapabilityError
from .models import Action, ActionResult, Poke, RecallMessage, SendMessage


class ActionExecutor:
    """用目标 Adapter 的通用能力执行行动。"""

    @staticmethod
    async def execute(action: Action, providers: AdapterProviders) -> ActionResult:
        match action:
            case SendMessage():
                if providers.message is None:
                    raise CapabilityError(f"Adapter {action.adapter_id} 不支持消息发送")
                return await providers.message.send_message(
                    account_id=action.account_id,
                    conversation_type=action.conversation_type,
                    conversation_id=action.conversation_id,
                    segments=action.segments,
                )
            case RecallMessage():
                if providers.message is None:
                    raise CapabilityError(f"Adapter {action.adapter_id} 不支持撤回")
                if action.target.conversation.adapter_id != action.adapter_id:
                    raise ValueError("撤回目标不属于当前 Adapter")
                return await providers.message.recall_message(action.target)
            case Poke():
                if providers.message is None:
                    raise CapabilityError(f"Adapter {action.adapter_id} 不支持戳一戳")
                await providers.message.send_poke(
                    account_id=action.account_id,
                    conversation_type=action.conversation_type,
                    conversation_id=action.conversation_id,
                    user_id=action.user_id,
                )
                return None
            case _:
                raise CapabilityError(
                    f"Adapter {action.adapter_id} 不支持行动: {type(action).__name__}"
                )
