from dataclasses import dataclass

from lunia.core.events.models import EventEnvelope
from lunia.core.history.store import HistoryStore
from lunia.llm.models import ImagePart, Message, TextPart
from lunia.logging import trace
from lunia.resources.store import ResourceStore
from lunia.xmlite import Perceive

from .context import Context


@dataclass(frozen=True, slots=True)
class ObservationSource:
    resource_id: str
    source_event_id: str


class TurnImages:
    """按指令产生时的快照选图，续接时合并引用中的可见图片。"""

    def __init__(self, context: Context, envelope: EventEnvelope) -> None:
        self.pending = context.unseen_images(envelope)
        self.images = context.image_sources()
        self._references = context.resources.snapshot()
        self._continuation = False
        self.index: int | None = None
        self._rid: str | None = None
        self.source: ObservationSource | None = None

    def select(self, instruction: Perceive | None, *, forward: bool = False) -> None:
        index = None
        rid = None
        if instruction is not None:
            if instruction.kind == "resource" and not forward:
                index = instruction.index
                rid = self._references.get(index)
        elif self.pending:
            rid = next(iter(self.pending))
            index = next(i for i, value in self._references.items() if value == rid)
        origin = self.pending.pop(rid, self.images.get(rid)) if rid else None
        self.index = index
        self._rid = rid
        self.source = ObservationSource(rid, origin) if rid and origin else None

    def refresh(self, context: Context, temporary: dict[str, str]) -> None:
        self._references = context.resources.snapshot()
        self._continuation = True
        self.images = temporary | context.image_sources()
        self.pending = {
            r: e for r, e in self.pending.items() if r in self.images and r != self._rid
        }

    async def inject(
        self,
        messages: list[Message],
        context: Context,
        history: HistoryStore,
        label: str,
        store: ResourceStore | None = None,
    ) -> None:
        if self.index is None:
            return
        previous = None
        if self.source and self.source.resource_id in self.images:
            self.source = ObservationSource(
                self.source.resource_id, self.images[self.source.resource_id]
            )
        elif (
            self.source
            and context.recalls
            and not await context.recalls.allows_anchor(
                self.source.source_event_id, image=self.source.resource_id
            )
        ):
            self.source = None
            self._rid = None
        if self.source and store is not None:
            try:
                origin = (await store.metadata(self.source.resource_id)).origin
            except KeyError:
                self.source = None
            else:
                if origin.scope != context.key:
                    self.source = None
                elif origin.message_id and context.recalls:
                    await context.recalls.check({origin.message_id})
                    if origin.message_id in context.recalls.hidden:
                        self.source = None
        if self.source and self.source.resource_id not in self.images:
            previous = await context.detached_description(
                history, self.source.resource_id
            )
        trace("PERCEPTION %s index=#%s status=loading", label, self.index)
        label = (
            f"上一请求中的 #{self.index}" if self._continuation else f"#{self.index}"
        )
        if self.source is None:
            reason = "目前仅支持图片和合并转发" if self._rid is not None else "索引无效"
            messages.append(
                Message(
                    "user", (TextPart(f"[感知失败：{label}，{reason}。未提供图片。]"),)
                )
            )
            return
        text = f"[感知输入：{label}，已提供图片。]"
        if previous:
            text += f"\n[我的感知] {previous}"
        messages.append(
            Message("user", (TextPart(text), ImagePart(self.source.resource_id)))
        )
