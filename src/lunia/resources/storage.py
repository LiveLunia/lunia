import asyncio
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol


class BlobStorage(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...

    async def read(self, key: str) -> bytes: ...


class LocalBlobStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.absolute()

    def _path(self, key: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{2}/res_[0-9a-f]{32}", key):
            raise ValueError("Invalid storage key")
        path = self._root / key
        if path.resolve() != path:
            raise ValueError("Redirected storage path")
        return path

    def _put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)

    async def put(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._put, key, data)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(lambda: self._path(key).read_bytes())
