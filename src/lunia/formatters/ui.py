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
    """将有序消息段展开为纯文本；媒体与引用仅输出占位，不触发 I/O。

    AtSegment 后紧跟空格开头文本时折叠单个前导空格，避免双空格。
    """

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
    """格式化用户显示名，优先使用会话别名。"""
    if alias:
        if nickname and nickname != alias:
            return f"({nickname}){alias}"
        return alias

    return nickname or f"({user_id})未知用户"


def format_conversation_name(
    conversation_id: str | None,
    conversation_name: str | None,
) -> str:
    """返回会话展示名称，缺失时回退为未知会话占位。"""
    return conversation_name or f"({conversation_id})未知会话"


def format_location(event: ChatEvent) -> str:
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
