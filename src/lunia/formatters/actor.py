from lunia.core.events.models import (
    ChatEvent,
    MessageEvent,
    PokeEvent,
    RecallEvent,
)

from .ui import (
    format_display_name,
    format_location,
    format_segments,
)


def format_actor_event(event: ChatEvent) -> str:
    """将已补全的聊天事件格式化为角色视角的纯字符串。

    自身账号呈现为「你」或「自己」；纯字符串转换，不执行 I/O 或引用展开。
    """
    actor = (
        "你"
        if event.account_id == event.actor_id
        else format_display_name(
            event.actor_id,
            event.actor_name,
            event.actor_alias,
        )
    )

    location = format_location(event)

    if isinstance(event, MessageEvent):
        content = format_segments(event.payload.segments)
        return f"{location} {actor}: {content}"
    elif isinstance(event, PokeEvent):
        payload = event.payload
        target_id = payload.target_id
        target = (
            "自己"
            if target_id == event.actor_id
            else "你"
            if target_id == event.account_id
            else format_display_name(
                target_id,
                payload.target_name,
                payload.target_alias,
            )
        )
        return f"{location} {actor}{payload.action_text}{target}{payload.suffix_text}"
    elif isinstance(event, RecallEvent):
        payload = event.payload
        sender = format_display_name(
            payload.sender_id,
            payload.sender_name,
            payload.sender_alias,
        )
        if event.actor_id == payload.sender_id:
            return f"{location} {actor}撤回了一条消息"
        return f"{location} {actor}撤回了{sender}的消息"
    else:
        return ""
