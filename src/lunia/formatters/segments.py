from collections.abc import Mapping

from lunia.core.events.models import (
    AtSegment,
    FaceSegment,
    ForwardSegment,
    ImageSegment,
    JsonSegment,
    MessageSegment,
    RecordSegment,
    ReplySegment,
    TextSegment,
    UnknownSegment,
    VideoSegment,
)


def format_segments(
    segments: tuple[MessageSegment, ...],
    *,
    resource_indices: Mapping[str, int] | None = None,
) -> str:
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
                name = "全体成员" if target == "all" else segment.display_name or target
                parts.append(f"@{name} ")
            case FaceSegment(face_id=face):
                parts.append(f"[表情 {face}]")
            case ReplySegment():
                parts.append("[引用消息] ")
            case ImageSegment() | RecordSegment() | VideoSegment() | ForwardSegment():
                label = {
                    "image": "图片",
                    "record": "语音",
                    "video": "视频",
                    "forward": "合并转发",
                }[segment.type]
                if resource_indices is not None and segment.resource_id:
                    label += f" #{resource_indices[segment.resource_id]}"
                parts.append(f"[{label}]")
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
