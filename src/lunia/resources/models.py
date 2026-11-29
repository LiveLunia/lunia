from dataclasses import dataclass
from pathlib import Path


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
