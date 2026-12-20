from dataclasses import replace

from lunia.core.events.models import (
    ForwardSegment,
    ImageSegment,
    MessageEvent,
    MessageSegment,
    RecordSegment,
    VideoSegment,
)
from lunia.logging import get_logger
from lunia.resources.models import ResourceOrigin, URLSource
from lunia.resources.store import ResourceStore

logger = get_logger(__name__)


async def register_media(
    event: MessageEvent,
    resources: ResourceStore,
    adapter_id: str | None,
    event_id: str | None = None,
) -> MessageEvent:
    """补取消息只使用平台身份，禁止占用引用事件的资源段位置。"""
    origin = ResourceOrigin(
        platform=event.platform,
        adapter_id=adapter_id,
        account_id=event.account_id,
        conversation_type=event.conversation_type,
        conversation_id=event.conversation_id,
        message_id=event.payload.message_id,
        event_id=event_id,
    )
    segments = await register_segments(event.payload.segments, resources, origin)
    return replace(event, payload=replace(event.payload, segments=segments))


async def register_segments(
    body: tuple[MessageSegment, ...], resources: ResourceStore, source: ResourceOrigin
) -> tuple[MessageSegment, ...]:
    segments = list(body)
    for index, segment in enumerate(segments):
        if not isinstance(
            segment, (ImageSegment, RecordSegment, VideoSegment, ForwardSegment)
        ):
            continue
        if source.forward_parent and not isinstance(segment, ForwardSegment):
            # 转发内的 file/path 和内联数据均不可信，仅交由资源库按 HTTPS 白名单读取。
            url = (
                segment.url
                if segment.url and segment.url.startswith("https://")
                else None
            )
            if isinstance(segment, RecordSegment):
                segment = replace(segment, path=None)
            segment = replace(
                segment, file=None, file_id=None, url=url, resource_id=None
            )
            segments[index] = segment
        if segment.resource_id is not None:
            continue
        fields = (
            ()
            if isinstance(segment, ForwardSegment)
            else (
                ("file", "url", "file_id", "path")
                if isinstance(segment, RecordSegment)
                else ("file", "url", "file_id")
            )
        )
        inline = {
            name: value
            for name in fields
            if (value := getattr(segment, name))
            and value[:9].lower().startswith(("data:", "base64://"))
        }
        if inline:
            segment = replace(segment, **dict.fromkeys(inline))
            segments[index] = segment
        origin = replace(
            source,
            segment_index=index,
            file_id=segment.forward_id
            if isinstance(segment, ForwardSegment)
            else segment.file_id,
            file=getattr(segment, "file", None),
            url=getattr(segment, "url", None),
            path=segment.path if isinstance(segment, RecordSegment) else None,
        )
        url = next(iter(inline.values()), origin.url)
        if not url and origin.file and origin.file.startswith("https://"):
            url = origin.file
        try:
            resource = await resources.register_persistent(
                URLSource(url) if url else None,
                origin=origin,
                media_type=segment.type,
            )
        except Exception as exc:
            logger.error(
                "媒体登记失败 event_id=%s segment_index=%d error_type=%s",
                source.event_id,
                index,
                type(exc).__name__,
            )
            continue
        if resource.origin.adapter_id != source.adapter_id:
            logger.warning("忽略其他 Adapter 的媒体记录")
            continue
        segments[index] = replace(segment, resource_id=resource.id)
    return tuple(segments)
