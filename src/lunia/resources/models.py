from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lunia.core.identity import ConversationKey


@dataclass(frozen=True, slots=True)
class URLSource:
    url: str


@dataclass(frozen=True, slots=True)
class FileSource:
    path: Path


@dataclass(frozen=True, slots=True)
class BytesSource:
    data: bytes


type ResourceSource = URLSource | FileSource | BytesSource


@dataclass(frozen=True, slots=True)
class Resource:
    id: str
    source: ResourceSource
    mime_type: str | None = None
    filename: str | None = None


@dataclass(frozen=True, slots=True)
class ResourceOrigin:
    platform: str | None = None
    adapter_id: str | None = None
    account_id: str | None = None
    conversation_type: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None
    event_id: str | None = None
    segment_index: int | None = None
    file_id: str | None = None
    file: str | None = None
    url: str | None = None
    path: str | None = None
    forward_parent: str | None = None
    forward_node: int | None = None

    @property
    def scope(self) -> ConversationKey:
        return ConversationKey(
            self.adapter_id,
            self.account_id or "",
            self.conversation_type or "",
            self.conversation_id or "",
            self.platform or "",
        )


@dataclass(frozen=True, slots=True)
class ResourceMetadata:
    id: str
    media_type: str
    origin: ResourceOrigin
    source_kind: Literal["url", "file", "bytes", "unavailable", "structured"]
    status: Literal["pending", "ready", "failed"]
    created_at: int
    mime_type: str | None = None
    filename: str | None = None
    size: int | None = None
    storage_key: str | None = None
    error: str | None = None
