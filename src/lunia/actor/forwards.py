"""合并转发只在当前响应中展开，不生成聊天事件和行为目标。"""

import asyncio
from dataclasses import dataclass, replace

from lunia.actor.policy import DEFAULT_POLICY, ActorPolicy
from lunia.core.events.models import (
    ForwardSegment,
    ImageSegment,
    RecordSegment,
    VideoSegment,
)
from lunia.core.history.store import HISTORY_FAILURES
from lunia.core.identity import ConversationKey
from lunia.core.providers import MessageProvider
from lunia.core.providers.message import ForwardNode, ForwardReader
from lunia.formatters.actor import format_forward
from lunia.formatters.segments import format_segments
from lunia.logging import get_logger
from lunia.resources.models import ResourceOrigin
from lunia.resources.store import ResourceStore
from lunia.xmlite import Perceive

from .context import Context
from .media import register_segments
from .recalls import RecallPolicy

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ForwardConfig:
    max_depth: int = 3
    max_nodes: int = 50
    max_chars: int = 6000


DEFAULT_FORWARDS = ForwardConfig()


@dataclass(frozen=True, slots=True)
class Source:
    anchor: str
    parents: tuple[str, ...] = ()
    embedded: ForwardReader | None = None


@dataclass(frozen=True, slots=True)
class Block:
    source: Source
    origin: ResourceOrigin
    nodes: tuple[ForwardNode, ...]
    note_budget: int

    def media(self):
        for node in self.nodes:
            for index, segment in enumerate(node.segments):
                if (
                    isinstance(
                        segment,
                        (ForwardSegment, ImageSegment, RecordSegment, VideoSegment),
                    )
                    and segment.resource_id
                ):
                    yield segment.resource_id, segment, node.embedded.get(index)


class TurnForwards:
    def __init__(
        self,
        context: Context,
        provider: MessageProvider | None,
        store: ResourceStore | None,
        config: ForwardConfig = DEFAULT_FORWARDS,
        policy: ActorPolicy = DEFAULT_POLICY,
    ):
        self.provider = provider
        self.policy = policy
        self.store = store
        self.config = config
        self.resources = context.resources
        self.snapshot = self.resources.snapshot()
        self.sources = {
            rid: Source(anchor)
            for rid, anchor in context.media_sources(ForwardSegment).items()
        }
        self.blocks: dict[str, Block] = {}
        self.images: dict[str, str] = {}
        self.attempted: set[str] = set()
        self.status = "idle"
        self.selected: tuple[int, str, Source] | None = None

    def select(self, instruction: Perceive | None) -> bool:
        self.selected = None
        if instruction and instruction.kind == "resource":
            rid = self.snapshot.get(instruction.index)
            if rid and rid in self.sources:
                self.selected = (instruction.index, rid, self.sources[rid])
                self._reserve(rid)
                return True
        return False

    def _reserve(self, *extra: str) -> dict[str, int]:
        ids = [
            item
            for rid, b in self.blocks.items()
            for item in (rid, *(k for k, _, _ in b.media()))
        ]
        return self.resources.temporary((*ids, *extra), owner="forwards")

    async def _load(
        self, key: ConversationKey, rid: str, source: Source, reader: RecallPolicy
    ) -> str:
        if len(source.parents) >= self.config.max_depth:
            return "嵌套过深"
        store = self.store
        if not store or not self.provider or not key.adapter_id:
            return "资源不可用"
        meta = await store.metadata(rid)
        origin = meta.origin
        fid = origin.file_id
        if meta.media_type != "forward" or not fid or origin.scope != key:
            return "资源不可用"
        if fid in source.parents:
            return "循环转发"
        if fid in self.attempted:
            return "本轮已尝试读取"
        self.attempted.add(fid)
        if origin.message_id:
            await reader.check({origin.message_id})
            if origin.message_id in reader.hidden:
                return "消息已撤回"
        if source.embedded is not None:
            result = source.embedded()
        else:
            async with asyncio.timeout(5):
                result = await self.provider.read_forward(
                    key,
                    fid,
                    max_nodes=self.config.max_nodes,
                    max_chars=self.config.max_chars,
                )
        if not result or len(result) > self.config.max_nodes:
            return "内容不可用或过长"
        remaining = self.config.max_chars
        for node in result:
            remaining -= len(node.sender) + len(format_segments(node.segments))
            if remaining < 0:
                return "内容过长"
        nodes = []
        for i, node in enumerate(result):
            if self.policy.ignores(node.segments):
                continue
            base = ResourceOrigin(
                platform=origin.platform,
                adapter_id=key.adapter_id,
                account_id=key.account_id,
                conversation_type=key.conversation_type,
                conversation_id=key.conversation_id,
                message_id=origin.message_id,
                forward_parent=rid,
                forward_node=i,
            )
            segments = await register_segments(node.segments, store, base)
            nodes.append(replace(node, segments=segments))
        self.blocks[rid] = Block(source, origin, tuple(nodes), remaining)
        return ""

    async def project(self, context: Context, quoted: dict[str, str]) -> str:
        reader = context.recalls
        assert reader is not None
        roots = {
            rid: Source(anchor)
            for rid, anchor in (quoted | context.media_sources(ForwardSegment)).items()
        }
        for rid, block in list(self.blocks.items()):
            mid = block.origin.message_id
            if mid:
                await reader.check({mid})
            if mid in reader.hidden or not await reader.allows_anchor(
                block.source.anchor
            ):
                del self.blocks[rid]
        failure = ""
        if self.selected:
            index, rid, source = self.selected
            try:
                if await reader.allows_anchor(source.anchor):
                    reason = await self._load(reader.key, rid, source, reader)
                else:
                    reason = "消息不可用"
            except HISTORY_FAILURES:
                raise
            except Exception as exc:
                logger.warning("合并转发读取失败 error_type=%s", type(exc).__name__)
                reason = "读取失败"
            self.status = "failed" if reason else "expanded"
            if reason:
                failure = f"[合并转发读取失败：上一请求中的 #{index}，{reason}。]"
        self.sources = roots
        for rid, b in self.blocks.items():
            self.sources[rid] = b.source
            for child, seg, embedded in b.media():
                if isinstance(seg, ForwardSegment):
                    self.sources[child] = Source(
                        b.source.anchor,
                        (*b.source.parents, b.origin.file_id or ""),
                        embedded,
                    )
        self.images = {
            child: b.source.anchor
            for b in self.blocks.values()
            for child, seg, _ in b.media()
            if isinstance(seg, ImageSegment)
        }
        notes = (
            await reader.history.latest_observations(
                reader.key, set(self.images), through=reader.through
            )
            if self.images
            else {}
        )
        numbers = self._reserve()
        self.snapshot = self.resources.snapshot()
        parts = [
            format_forward(numbers[rid], b.nodes, numbers, notes, b.note_budget)
            for rid, b in self.blocks.items()
        ]
        if failure:
            parts.append(failure)
        return "\n\n".join(parts)

    def prune(self, context: Context, quoted: dict[str, str]) -> None:
        # 已展开的块仍在本次输入中，仅移除被裁掉且没有展开过的根。
        kept = (
            set(context.media_sources(ForwardSegment))
            | set(quoted)
            | self.blocks.keys()
        )
        self.sources = {
            rid: source
            for rid, source in self.sources.items()
            if rid in kept or source.parents
        }
        self.snapshot = self.resources.snapshot()

    def close(self) -> None:
        self.resources.temporary((), owner="forwards")
        self.images.clear()
        self.blocks.clear()
        self.sources.clear()
        self.selected = None
