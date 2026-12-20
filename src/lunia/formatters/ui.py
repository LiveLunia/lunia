from lunia.core.events.models import (
    ChatEvent,
    LuniaEvent,
    MessageEvent,
    Platform,
    PokeEvent,
    RecallEvent,
)

from .segments import format_display_name as format_display_name
from .segments import format_segments as format_segments

PLATFORM_NAMES: dict[Platform, str] = {
    "qq": "QQ",
    "wechat": "WeChat",
    "telegram": "Telegram",
    "discord": "Discord",
    "web": "Web",
    "cli": "CLI",
}


def format_conversation_name(
    conversation_id: str | None,
    conversation_name: str | None,
) -> str:
    """返回会话展示名称，缺失时回退为未知会话占位。"""
    return conversation_name or f"({conversation_id})未知会话"


def format_location(event: LuniaEvent) -> str:
    """生成带平台与会话类型的位置前缀（私聊省略会话名）。"""
    platform = PLATFORM_NAMES[event.platform]

    match event.conversation_type:
        case "group":
            name = format_conversation_name(
                event.conversation_id,
                event.conversation_name,
            )
            location = f"[{platform}][群聊 | {name}]"

        case "channel":
            name = format_conversation_name(
                event.conversation_id,
                event.conversation_name,
            )
            location = f"[{platform}][频道 | {name}]"

        case "private":
            location = f"[{platform}][私聊]"

    return location


def format_chat_event(event: ChatEvent) -> str:
    """将聊天事件格式化为带 `<-` 标记的终端观测文本（纯字符串，无 I/O）。"""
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
        return f"{location} <- {actor}: {content}"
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
        return (
            f"{location} <- {actor}{payload.action_text}{target}{payload.suffix_text}"
        )
    elif isinstance(event, RecallEvent):
        payload = event.payload
        sender = format_display_name(
            payload.sender_id,
            payload.sender_name,
            payload.sender_alias,
        )
        if event.actor_id == payload.sender_id:
            return f"{location} <- {actor}撤回了一条消息"
        return f"{location} <- {actor}撤回了{sender}的消息"
    else:
        return ""
