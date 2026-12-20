from base64 import b64encode

from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.segments import (
    OutboundSegment,
    SendAt,
    SendFace,
    SendImage,
    SendReply,
)
from lunia.core.events.models import (
    AtSegment,
    FaceSegment,
    ImageSegment,
    MessageSegment,
    ReplySegment,
    TextSegment,
)
from lunia.core.identity import ConversationKey, MessageKey
from lunia.resources.store import ResourceStore

MAX_IMAGE_BYTES = 10 * 1024 * 1024


async def _image(
    scope: ConversationKey, rid: str, resources: ResourceStore | None
) -> tuple[str, int]:
    if (
        not resources
        or not scope.adapter_id
        or not scope.account_id
        or not rid.startswith("res_")
    ):
        raise ActionRejectedError("缺少有效图片身份")
    try:
        record = await resources.metadata(rid)
    except KeyError as exc:
        raise ActionRejectedError("未知图片资源") from exc
    origin = record.origin
    if (
        record.media_type != "image"
        or origin.platform != "qq"
        or origin.adapter_id != scope.adapter_id
        or origin.account_id != scope.account_id
        or origin.conversation_type != scope.conversation_type
        or origin.conversation_id != scope.conversation_id
    ):
        raise ActionRejectedError("图片来源与当前会话不符")
    data, mime = await resources.read_image(rid)
    if not mime or mime.lower() not in {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
    }:
        raise ActionRejectedError("不支持的图片类型")
    return "base64://" + b64encode(data).decode("ascii"), len(data)


async def encode_message(
    scope: ConversationKey,
    segments: tuple[OutboundSegment, ...],
    resources: ResourceStore | None,
) -> tuple[list[dict[str, object]], tuple[MessageSegment, ...]]:
    """从同一份已校验的发送内容生成平台参数与自身反馈。"""
    if not isinstance(segments, tuple) or not segments:
        raise ValueError("消息段必须是非空元组")
    images: dict[str, tuple[str, int]] = {}
    remaining = MAX_IMAGE_BYTES
    wire: list[dict[str, object]] = []
    feedback: list[MessageSegment] = []
    for index, segment in enumerate(segments):
        match segment:
            case TextSegment(str(text)) if text:
                wire.append({"type": "text", "data": {"text": text}})
                feedback.append(segment)
            case SendAt(str(uid)) if (
                scope.conversation_type == "group"
                and uid.isascii()
                and uid.isdecimal()
                and not uid.startswith("0")
            ):
                wire.append({"type": "at", "data": {"qq": uid}})
                feedback.append(AtSegment(uid))
            case SendFace(str(face)) if face.isascii() and face.isdecimal():
                wire.append({"type": "face", "data": {"id": face}})
                feedback.append(FaceSegment(face))
            case SendImage(str(rid)):
                if rid not in images:
                    images[rid] = await _image(scope, rid, resources)
                payload, size = images[rid]
                remaining -= size
                if remaining < 0:
                    raise ActionRejectedError("单条消息图片总大小超限")
                wire.append({"type": "image", "data": {"file": payload}})
                feedback.append(ImageSegment(None, None, rid))
            case SendReply(MessageKey() as target) if (
                index == 0 and target.message_id and len(segments) > 1
            ):
                wire.append({"type": "reply", "data": {"id": target.message_id}})
                feedback.append(ReplySegment(target.message_id))
            case _:
                raise ValueError("非法消息段或组合")
    return wire, tuple(feedback)
