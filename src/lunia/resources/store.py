import asyncio
from pathlib import Path
from uuid import uuid4

import httpx

from .models import (
    BytesSource,
    FileSource,
    Resource,
    ResourceSource,
    URLSource,
)


class ResourceStore:
    """资源管理器"""

    def __init__(
        self,
        max_size: int = 10 * 1024 * 1024,
        max_resources: int = 4096,
        max_memory: int = 32 * 1024 * 1024,
        max_concurrent_reads: int = 4,
    ) -> None:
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
        self._semaphore = asyncio.Semaphore(max_concurrent_reads)
        self._close_task: asyncio.Task[None] | None = None
        self._http = httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=False,
        )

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

        size = len(source.data) if isinstance(source, BytesSource) else 0
        if size > self._max_size:
            raise ValueError("Resource exceeds size limit")
        if self._memory_used + size > self._max_memory:
            raise ValueError("Resource memory limit exceeded")

        resource_id = f"res_{uuid4().hex}"
        resource = Resource(
            id=resource_id,
            source=source,
            mime_type=mime_type,
            filename=filename,
        )
        self._resources[resource_id] = resource
        self._memory_used += size

        return resource

    def get(self, resource_id: str) -> Resource:
        return self._resources[resource_id]

    def remove(self, resource_id: str) -> None:
        resource = self._resources.pop(resource_id)
        if isinstance(resource.source, BytesSource):
            self._memory_used -= len(resource.source.data)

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
    ) -> bytes:
        data = bytearray()

        async with asyncio.timeout(timeout):
            async with self._http.stream("GET", url) as response:
                response.raise_for_status()

                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > self._max_size:
                        raise ValueError("Resource exceeds size limit")
                    data.extend(chunk)

        return bytes(data)

    async def read(self, resource_id: str) -> bytes:
        if self._close_task is not None:
            raise RuntimeError("ResourceStore is closed")
        async with self._semaphore:
            if self._close_task is not None:
                raise RuntimeError("ResourceStore is closed")
            resource = self.get(resource_id)
            match resource.source:
                case BytesSource(data=data):
                    return data
                case FileSource(path=path):
                    return await asyncio.to_thread(self._read_file, path)
                case URLSource(url=url):
                    return await self._read_url(url)

    async def close(self) -> None:
        if self._close_task is None:
            self._resources.clear()
            self._memory_used = 0
            self._close_task = asyncio.create_task(self._http.aclose())
        await asyncio.shield(self._close_task)
