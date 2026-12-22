import asyncio
import base64
import sqlite3
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import httpx

from lunia.logging import get_logger

from .models import (
    BytesSource,
    FileSource,
    Resource,
    ResourceMetadata,
    ResourceOrigin,
    ResourceSource,
    URLSource,
)
from .repository import ResourceRepository
from .storage import BlobStorage

logger = get_logger(__name__)
WRITE_DRAIN_TIMEOUT = 5.0
IMAGE_READ_TIMEOUT = 30.0


class ResourceStore:
    """资源管理器"""

    def __init__(
        self,
        max_size: int = 10 * 1024 * 1024,
        max_resources: int = 4096,
        max_memory: int = 32 * 1024 * 1024,
        max_concurrent_reads: int = 4,
        *,
        repository: ResourceRepository | None = None,
        storage: BlobStorage | None = None,
        allowed_hosts: tuple[str, ...] = (),
        allowed_roots: tuple[Path, ...] = (),
    ) -> None:
        if (repository is None) != (storage is None):
            raise ValueError("Resource repository and blob storage must be paired")
        self._repository = repository
        self._storage = storage
        self._hosts = frozenset(allowed_hosts)
        self._roots = tuple(root.resolve() for root in allowed_roots)
        self._workers: list[asyncio.Task[None]] = []
        self._concurrency = max_concurrent_reads
        self._changed = asyncio.Condition()
        self._cursor = 0
        self._worker_error: Exception | None = None
        for name, value in (
            ("max_size", max_size),
            ("max_resources", max_resources),
            ("max_memory", max_memory),
            ("max_concurrent_reads", max_concurrent_reads),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
            if value <= 0:
                raise ValueError(f"{name} must be positive")
        self._resources: dict[str, Resource] = {}
        self._max_size = max_size
        self._max_resources = max_resources
        self._max_memory = max_memory
        self._memory_used = 0
        self._bytes: dict[bytes, tuple[BytesSource, int]] = {}
        self._semaphore = asyncio.Semaphore(max_concurrent_reads)
        self._close_task: asyncio.Task[None] | None = None
        self._http = httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=False,
        )

    async def start(self) -> None:
        if self._close_task is not None:
            raise RuntimeError("ResourceStore is closed")
        if self._repository is None or self._workers:
            return
        await self._repository.start()
        await self._repository.retry_failed()
        self._workers = [
            asyncio.create_task(self._persist_pending(), name=f"resource-write-{i}")
            for i in range(self._concurrency)
        ]

    @property
    def workers(self) -> tuple[asyncio.Task[None], ...]:
        return tuple(self._workers)

    def _persistent(self) -> ResourceRepository:
        if self._close_task is not None:
            raise RuntimeError("ResourceStore is closed")
        if self._repository is None or not self._workers:
            raise RuntimeError("Resource persistence not started")
        if self._worker_error is not None:
            raise RuntimeError(
                "Resource persistence worker failed"
            ) from self._worker_error
        return self._repository

    async def register_persistent(
        self,
        source: ResourceSource | None,
        *,
        media_type: str,
        origin: ResourceOrigin | None = None,
        mime_type: str | None = None,
        filename: str | None = None,
    ) -> ResourceMetadata:
        repo = self._persistent()
        if origin is None:
            origin = ResourceOrigin()
        staged = None
        match source:
            case URLSource(url):
                if url.lower().startswith(("data:", "base64://")):
                    kind = "bytes"
                    staged, inline_mime = await asyncio.to_thread(
                        self._decode_inline, url
                    )
                    mime_type = mime_type or inline_mime
                else:
                    kind = "url"
                    origin = replace(origin, url=url)
            case FileSource(path):
                kind = "file"
                origin = replace(origin, path=str(path))
            case BytesSource(data):
                if not isinstance(data, bytes):
                    raise TypeError("BytesSource requires immutable bytes")
                if len(data) > self._max_size:
                    raise ValueError("Resource exceeds size limit")
                kind = "bytes"
                staged = data
            case None:
                kind = "structured" if media_type == "forward" else "unavailable"
            case _:
                raise TypeError("Unsupported resource source")
        async with self._changed:
            try:
                return await repo.register(
                    origin, media_type, kind, mime_type, filename, staged
                )
            finally:
                self._changed.notify_all()

    def _decode_inline(self, url: str) -> tuple[bytes, str | None]:
        mime = None
        if url[:5].lower() == "data:":
            header, _, payload = url.partition(",")
            if not header.lower().endswith(";base64"):
                raise ValueError("Unsupported inline resource")
            mime = header[5:].partition(";")[0] or None
        else:
            payload = url[9:]
        if not payload or len(payload) > 4 * ((self._max_size + 2) // 3):
            raise ValueError("Invalid inline resource size")
        data = base64.b64decode(payload, validate=True)
        if len(data) > self._max_size:
            raise ValueError("Resource exceeds size limit")
        return data, mime

    async def metadata(self, resource_id: str) -> ResourceMetadata:
        if self._repository is None:
            raise KeyError(resource_id)
        return await self._persistent().get(resource_id)

    async def materialize(self, resource_id: str) -> ResourceMetadata:
        async with self._changed:
            while True:
                record = await self.metadata(resource_id)
                if record.status == "ready":
                    return record
                if record.status == "failed":
                    raise OSError(f"Resource {resource_id} failed: {record.error}")
                await self._changed.wait()

    async def _persist_pending(self) -> None:
        repo = self._repository
        assert repo is not None
        try:
            while True:
                async with self._changed:
                    if self._close_task is not None:
                        return
                    item = await repo.pending(self._cursor)
                    if item is None:
                        await self._changed.wait()
                        continue
                    self._cursor, resource_id = item
                record = await repo.get(resource_id)
                try:
                    async with self._semaphore:
                        await self._save(record)
                except sqlite3.Error:
                    raise
                except Exception as exc:
                    reason = type(exc).__name__
                    await repo.failed(resource_id, reason)
                    logger.warning(
                        "资源持久化失败 resource_id=%s reason=%s", resource_id, reason
                    )
                async with self._changed:
                    self._changed.notify_all()
        except Exception as exc:
            self._worker_error = exc
            logger.error("资源写入任务异常退出 error_type=%s", type(exc).__name__)
            async with self._changed:
                self._changed.notify_all()
            raise

    async def _save(self, record: ResourceMetadata) -> None:
        repo, storage = self._repository, self._storage
        assert repo is not None and storage is not None
        key = f"{record.id[4:6]}/{record.id}"
        mime = record.mime_type
        try:
            data = await storage.read(key)
        except FileNotFoundError:
            data, mime = await self._fetch(record)
            if len(data) > self._max_size:
                raise ValueError("Resource exceeds size limit") from None
            await repo.prepare(record.id, len(data), mime)
            await storage.put(key, data)
        else:
            if len(data) > self._max_size or record.size != len(data):
                raise OSError("Stored resource size mismatch")
        await repo.ready(record.id, key, len(data), mime)

    async def _fetch(self, record: ResourceMetadata) -> tuple[bytes, str | None]:
        origin = record.origin
        if record.source_kind == "url" and origin.url:
            data, mime = await self._read_url(self._allowed_url(origin.url))
            return data, record.mime_type or mime
        if record.source_kind == "file" and origin.path:
            return await asyncio.to_thread(
                self._read_allowed_file, Path(origin.path)
            ), record.mime_type
        if record.source_kind == "bytes":
            assert self._repository is not None
            return await self._repository.staged_bytes(record.id), record.mime_type
        raise FileNotFoundError("Missing resource source")

    def _allowed_url(self, source: str) -> str:
        url = httpx.URL(source)
        if (
            url.scheme != "https"
            or url.host not in self._hosts
            or url.userinfo
            or url.port not in (None, 443)
        ):
            raise PermissionError("Untrusted resource URL")
        return str(url)

    def _read_allowed_file(self, path: Path) -> bytes:
        if ".." in path.parts or not any(
            path.is_relative_to(root) for root in self._roots
        ):
            raise PermissionError("Untrusted resource path")
        path = path.resolve(strict=True)
        if (
            not any(path.is_relative_to(root) for root in self._roots)
            or not path.is_file()
        ):
            raise PermissionError("Untrusted resource path")
        return self._read_file(path)

    def register(
        self,
        source: ResourceSource,
        *,
        mime_type: str | None = None,
        filename: str | None = None,
    ) -> Resource:
        if self._close_task is not None:
            raise RuntimeError("ResourceStore is closed")
        if len(self._resources) >= self._max_resources:
            raise ValueError("Resource count limit exceeded")

        refs = 0
        if isinstance(source, BytesSource):
            if not isinstance(source.data, bytes):
                raise TypeError("BytesSource requires immutable bytes")
            if len(source.data) > self._max_size:
                raise ValueError("Resource exceeds size limit")
            # 独立登记共享同一份不可变数据，最后一个引用移除时释放配额。
            source, refs = self._bytes.get(source.data, (source, 0))
            if not refs and self._memory_used + len(source.data) > self._max_memory:
                raise ValueError("Resource memory limit exceeded")
        elif not isinstance(source, (FileSource, URLSource)):
            raise TypeError("Unsupported resource source")

        resource_id = f"res_{uuid4().hex}"
        resource = Resource(
            id=resource_id,
            source=source,
            mime_type=mime_type,
            filename=filename,
        )
        self._resources[resource_id] = resource
        if isinstance(source, BytesSource):
            self._bytes[source.data] = (source, refs + 1)
            if not refs:
                self._memory_used += len(source.data)

        return resource

    def get(self, resource_id: str) -> Resource:
        return self._resources[resource_id]

    def remove(self, resource_id: str) -> None:
        resource = self._resources.pop(resource_id)
        if isinstance(resource.source, BytesSource):
            data = resource.source.data
            source, refs = self._bytes[data]
            if refs == 1:
                del self._bytes[data]
                self._memory_used -= len(data)
            else:
                self._bytes[data] = (source, refs - 1)

    def _read_file(self, path: Path) -> bytes:
        with path.open("rb") as file:
            data = file.read(self._max_size + 1)

            if len(data) > self._max_size:
                raise ValueError("Resource exceeds size limit")

        return data

    async def _read_url(
        self,
        url: str,
        timeout: float = 30.0,
    ) -> tuple[bytes, str | None]:
        data = bytearray()

        async with asyncio.timeout(timeout):
            async with self._http.stream("GET", url) as response:
                response.raise_for_status()

                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > self._max_size:
                        raise ValueError("Resource exceeds size limit")
                    data.extend(chunk)

        return bytes(data), response.headers.get("Content-Type")

    async def read(self, resource_id: str) -> bytes:
        data, _ = await self.read_with_mime(resource_id)
        return data

    async def read_image(self, resource_id: str) -> tuple[bytes, str | None]:
        """一次读取覆盖持久化等待和 Blob 访问，仅在类型缺失时识别文件头。"""
        async with asyncio.timeout(IMAGE_READ_TIMEOUT):
            data, mime = await self.read_with_mime(resource_id)
        if not data:
            raise ValueError("Empty image")
        mime = (mime or "").partition(";")[0].strip()
        if not mime or mime.lower() == "application/octet-stream":
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif data.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            elif data.startswith((b"GIF87a", b"GIF89a")):
                mime = "image/gif"
            elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
                mime = "image/webp"
        return data, mime

    async def read_with_mime(self, resource_id: str) -> tuple[bytes, str | None]:
        """按需读取，未声明类型的 URL 使用同一响应的 Content-Type。"""
        if self._close_task is not None:
            raise RuntimeError("ResourceStore is closed")
        record = None
        if resource_id not in self._resources and self._repository is not None:
            record = await self.materialize(resource_id)
        async with self._semaphore:
            if self._close_task is not None:
                raise RuntimeError("ResourceStore is closed")
            if record is not None:
                if record.source_kind == "structured":
                    raise ValueError("Structured resources have no binary content")
                assert self._storage is not None and record.storage_key is not None
                if record.size is None or record.size > self._max_size:
                    raise ValueError("Resource exceeds size limit")
                try:
                    data = await self._storage.read(record.storage_key)
                    if len(data) != record.size:
                        raise OSError("Stored resource size mismatch")
                except OSError as exc:
                    await self._persistent().failed(resource_id, type(exc).__name__)
                    raise
                return data, record.mime_type
            resource = self.get(resource_id)
            match resource.source:
                case BytesSource(data=data):
                    return data, resource.mime_type
                case FileSource(path=path):
                    read = (
                        self._read_allowed_file
                        if self._repository is not None
                        else self._read_file
                    )
                    data = await asyncio.to_thread(read, path)
                    return data, resource.mime_type
                case URLSource(url=url):
                    if self._repository is not None:
                        url = self._allowed_url(url)
                    data, content_type = await self._read_url(url)
                    return data, resource.mime_type or content_type

    async def close(self) -> None:
        if self._close_task is None:
            self._resources.clear()
            self._bytes.clear()
            self._memory_used = 0
            self._close_task = asyncio.create_task(self._shutdown())
        try:
            await asyncio.shield(self._close_task)
        except asyncio.CancelledError:
            # 调用方退出事件循环前，等待共享清理任务释放数据库和 HTTP 连接。
            await asyncio.shield(self._close_task)
            raise

    async def _shutdown(self) -> None:
        try:
            if self._workers:
                async with self._changed:
                    self._changed.notify_all()
                _, pending = await asyncio.wait(
                    self._workers, timeout=WRITE_DRAIN_TIMEOUT
                )
                for task in pending:
                    task.cancel()
                await asyncio.gather(*self._workers, return_exceptions=True)
                if self._worker_error is not None:
                    raise RuntimeError(
                        "Resource persistence worker failed"
                    ) from self._worker_error
        finally:
            try:
                if self._repository is not None:
                    await self._repository.close()
            finally:
                await self._http.aclose()
