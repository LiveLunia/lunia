from lunia.core.events.models import (
    AtSegment,
    ChatEvent,
    ForwardSegment,
    ImageSegment,
    JsonSegment,
    MessageEvent,
    MessageSegment,
    Platform,
    PokeEvent,
    RecallEvent,
    RecordSegment,
    ReplySegment,
    TextSegment,
    UnknownSegment,
    VideoSegment,
)

PLATFORM_NAMES: dict[Platform, str] = {
    "qq": "QQ",
    "wechat": "WeChat",
    "telegram": "Telegram",
    "discord": "Discord",
    "web": "Web",
    "cli": "CLI",
}


def format_segments(segments: tuple[MessageSegment, ...]) -> str:
    """转换消息段"""

    parts: list[str] = []
    previous_at = False

    for segment in segments:
        match segment:
            case TextSegment(text=text):
                if previous_at and text.startswith(" "):
                    text = text[1:]
                parts.append(text)
            case AtSegment(target_id=target):
                name = "全体成员" if target == "all" else target
                parts.append(f"@{name} ")
            case ReplySegment():
                parts.append("\n↳ [引用消息, 尚未展开]\n")
            case ImageSegment():
                parts.append("[图片]")
            case RecordSegment():
                parts.append("[语音]")
            case VideoSegment():
                parts.append("[视频]")
            case ForwardSegment():
                parts.append("[合并转发]")
            case JsonSegment():
                parts.append("[JSON卡片]")
            case UnknownSegment(original_type=original_type):
                parts.append(f"[{original_type}]")

        previous_at = isinstance(segment, AtSegment)

    return "".join(parts)


def format_display_name(
    user_id: str | None,
    nickname: str | None,
    alias: str | None,
) -> str:
    """处理显示昵称"""
    if alias:
        if nickname and nickname != alias:
            return f"({nickname}){alias}"
        return alias

    return nickname or f"({user_id})未知用户"


def format_conversation_name(
    conversation_id: str | None,
    conversation_name: str | None,
) -> str:
    """处理会话名称"""
    return conversation_name or f"({conversation_id})未知会话"


def format_location(event: ChatEvent) -> str:
    """处理会话位置"""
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
    """转换聊天字段为可读UI文本"""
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
