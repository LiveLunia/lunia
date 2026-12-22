import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from lunia.llm.models import ImagePart
from lunia.llm.protocols.openai import to_image_url
from lunia.resources.models import BytesSource, FileSource, ResourceOrigin, URLSource
from lunia.resources.repository import ResourceRepository
from lunia.resources.storage import LocalBlobStorage
from lunia.resources.store import ResourceStore


def test_persistent_identity_and_status(tmp_path):
    async def scenario():
        repo = ResourceRepository(tmp_path / "resources.db")
        origin = ResourceOrigin(
            "qq", "adapter", "1", "group", "2", "3", "evt", 0, file_id="id"
        )
        await repo.start()
        try:

            async def register(source):
                return await repo.register(source, "image", "bytes", staged=b"img")

            first, duplicate = await asyncio.gather(
                register(origin), register(replace(origin, event_id="next"))
            )
            assert first == duplicate
            assert first.status == "pending"
            assert await repo.staged_bytes(first.id) == b"img"
            assert (
                await register(replace(first.origin, message_id=None))
            ).id == first.id
            for i, change in enumerate(
                [
                    dict(account_id="4"),
                    dict(conversation_id="4"),
                    dict(segment_index=1),
                    dict(platform="web"),
                    dict(conversation_type="private"),
                ]
            ):
                assert (
                    await register(replace(origin, event_id=str(i), **change))
                ).id != first.id
            await repo.ready(first.id, "key", 3, "image/png")
            with pytest.raises(FileNotFoundError):
                await repo.staged_bytes(first.id)
            pending = await repo.pending(0)
            assert pending is not None
            _, other = pending
            await repo.failed(other, "timeout")
        finally:
            await repo.close()
        await repo.start()
        try:
            saved = await repo.get(first.id)
            assert saved.origin == first.origin
            assert (saved.status, saved.storage_key, saved.size, saved.mime_type) == (
                "ready",
                "key",
                3,
                "image/png",
            )
            assert (await repo.get(other)).status == "failed"
            await repo.retry_failed()
            assert (await repo.get(other)).status == "pending"
            assert (await repo.get(first.id)).status == "ready"
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_blob_atomicity_and_paths(tmp_path, monkeypatch):
    async def scenario():
        storage = LocalBlobStorage(tmp_path)
        key = "ab/res_" + "ab" * 16
        await storage.put(key, b"original")
        assert await storage.read(key) == b"original"
        with pytest.raises(ValueError):
            await storage.put("../outside", b"bad")

        def fail(*args):
            raise OSError("write failed")

        monkeypatch.setattr("lunia.resources.storage.os.replace", fail)
        with pytest.raises(OSError):
            await storage.put(key, b"partial")
        assert await storage.read(key) == b"original"
        assert list((tmp_path / "ab").iterdir()) == [tmp_path / key]

    asyncio.run(scenario())


def make_store(root, **kwargs):
    return ResourceStore(
        repository=ResourceRepository(root / "resources.db"),
        storage=LocalBlobStorage(root / "blobs"),
        allowed_hosts=("media.invalid",),
        allowed_roots=(root / "allowed",),
        **kwargs,
    )


def test_reopen_offline_and_no_duplicate_fetch(tmp_path):
    async def scenario():
        path = tmp_path / "allowed" / "file"
        path.parent.mkdir()
        path.write_bytes(b"file")
        store = make_store(tmp_path, max_resources=1)
        store._read_url = AsyncMock(return_value=(b"img", "image/png"))
        await store.start()
        try:
            url = URLSource("https://media.invalid/img")
            origin = ResourceOrigin(event_id="event", segment_index=0)
            a, b = await asyncio.gather(
                *(
                    store.register_persistent(url, origin=origin, media_type="image")
                    for _ in range(2)
                )
            )
            assert a.id == b.id
            file = await store.register_persistent(FileSource(path), media_type="video")
            memory = await store.register_persistent(
                BytesSource(b"voice"), media_type="record"
            )
            ids = [a.id, b.id, file.id, memory.id]
            expected = [b"img", b"img", b"file", b"voice"]
            assert await asyncio.gather(*(store.read(i) for i in ids)) == expected
            store._read_url.assert_awaited_once()
        finally:
            await store.close()
        path.unlink()
        other = make_store(tmp_path)
        other._read_url = AsyncMock(side_effect=AssertionError)
        await other.start()
        try:
            assert await asyncio.gather(*(other.read(i) for i in ids)) == expected
            assert (
                await to_image_url(ImagePart(a.id), other)
                == "data:image/png;base64,aW1n"
            )
            other._read_url.assert_not_called()
            with pytest.raises(KeyError):
                other.remove(a.id)
            assert await other.read(a.id) == b"img"
        finally:
            await other.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_concurrency_shutdown_and_pending_recovery(tmp_path, monkeypatch):
    async def scenario():
        entered = asyncio.Event()
        count = 0

        async def wait(url):
            nonlocal count
            count += 1
            if count == 2:
                entered.set()
            await asyncio.Future()

        store = make_store(tmp_path, max_concurrent_reads=2)
        monkeypatch.setattr(store, "_read_url", wait)
        await store.start()
        try:
            records = [
                await store.register_persistent(
                    URLSource(f"https://media.invalid/{i}"), media_type="image"
                )
                for i in range(5)
            ]
            await entered.wait()
            assert count == 2
            assert (await store.metadata(records[0].id)).status == "pending"
            reader = asyncio.create_task(store.read(records[0].id))
            await asyncio.sleep(0)
            monkeypatch.setattr("lunia.resources.store.WRITE_DRAIN_TIMEOUT", 0.01)
        finally:
            await store.close()
        with pytest.raises(RuntimeError, match="closed"):
            await reader
        assert all(t.done() for t in store._workers)
        store = make_store(tmp_path)
        store._read_url = AsyncMock(return_value=(b"img", "image/png"))
        await store.start()
        try:
            for record in records:
                assert await store.read(record.id) == b"img"
        finally:
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_reject_untrusted_sources(tmp_path):
    async def scenario():
        store = make_store(tmp_path)
        store._read_url = AsyncMock(side_effect=AssertionError)
        await store.start()
        try:
            for source in [
                URLSource("https://127.0.0.1/a"),
                URLSource("http://media.invalid/x"),
                URLSource("https://media.invalid.evil/x"),
                URLSource("https://media.invalid:123/x"),
                URLSource("https://user@media.invalid/"),
                FileSource(tmp_path / "other"),
                None,
            ]:
                record = await store.register_persistent(source, media_type="image")
                with pytest.raises(OSError):
                    await store.read(record.id)
                failed = await store.metadata(record.id)
                assert failed.status == "failed" and failed.storage_key is None
                assert failed.error in ("PermissionError", "FileNotFoundError")
            store._read_url.assert_not_called()
        finally:
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


@pytest.mark.parametrize("after_put", [False, True])
def test_write_interruption_recovery(tmp_path, after_put, monkeypatch):
    async def scenario():
        store = make_store(tmp_path)
        assert store._storage is not None
        put = store._storage.put

        async def fail(key, data):
            if after_put:
                await put(key, data)
            raise OSError("lost acknowledgement")

        monkeypatch.setattr(store._storage, "put", fail)
        await store.start()
        try:
            record = await store.register_persistent(
                BytesSource(b"image"), media_type="image"
            )
            with pytest.raises(OSError):
                await store.read(record.id)
            assert (await store.metadata(record.id)).status == "failed"
        finally:
            await store.close()
        store = make_store(tmp_path)
        await store.start()
        try:
            assert await store.read(record.id) == b"image"
            assert (await store.metadata(record.id)).status == "ready"
        finally:
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_failed_download_retries_on_restart_and_missing_blob_fails(tmp_path):
    async def scenario():
        store = make_store(tmp_path)
        store._read_url = AsyncMock(side_effect=TimeoutError)
        await store.start()
        try:
            record = await store.register_persistent(
                URLSource("https://media.invalid/a"), media_type="image"
            )
            with pytest.raises(OSError, match="TimeoutError"):
                await store.read(record.id)
            store._read_url.assert_awaited_once()
        finally:
            await store.close()
        store = make_store(tmp_path)
        store._read_url = AsyncMock(return_value=(b"img", "image/png"))
        await store.start()
        try:
            saved = await store.materialize(record.id)
            assert saved.status == "ready"
            (tmp_path / "blobs" / saved.storage_key).unlink()
            with pytest.raises(FileNotFoundError):
                await store.read(record.id)
            assert (await store.metadata(record.id)).status == "failed"
        finally:
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 5))


@pytest.mark.parametrize(
    ("data", "mime"),
    [
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF89a", "image/gif"),
        (b"RIFF1234WEBP", "image/webp"),
    ],
)
def test_stable_image_waits_for_blob_and_reads_once(tmp_path, monkeypatch, data, mime):
    async def scenario():
        store = make_store(tmp_path)
        await store.start()
        storage = store._storage
        assert storage is not None
        held = asyncio.Event()
        release = asyncio.Event()
        put = storage.put

        async def pending(key, raw):
            held.set()
            await release.wait()
            await put(key, raw)

        monkeypatch.setattr(storage, "put", pending)
        try:
            record = await store.register_persistent(
                BytesSource(data),
                media_type="image",
                mime_type="application/octet-stream",
            )
            await held.wait()
            read = AsyncMock(wraps=storage.read)
            monkeypatch.setattr(storage, "read", read)
            with monkeypatch.context() as patch:
                patch.setattr("lunia.resources.store.IMAGE_READ_TIMEOUT", 0.05)
                with pytest.raises(TimeoutError):
                    await to_image_url(ImagePart(record.id), store)
            read.assert_not_awaited()
            release.set()
            url = await to_image_url(ImagePart(record.id), store)
            assert url.startswith(f"data:{mime};base64,")
            read.assert_awaited_once()
            assert store._memory_used == 0 and not store._resources
        finally:
            release.set()
            await store.close()

    asyncio.run(asyncio.wait_for(scenario(), 4))


def test_cancelled_close_waits_for_resource_cleanup(tmp_path, monkeypatch):
    async def scenario():
        store = make_store(tmp_path)
        await store.start()
        entered, release = asyncio.Event(), asyncio.Event()
        close_http = store._http.aclose

        async def slow_close():
            entered.set()
            await release.wait()
            await close_http()

        monkeypatch.setattr(store._http, "aclose", slow_close)
        closing = asyncio.create_task(store.close())
        await entered.wait()
        closing.cancel()
        await asyncio.sleep(0)
        try:
            assert not closing.done()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await closing
        assert store._http.is_closed
        await store.close()
        assert all(t.done() for t in store._workers)

    asyncio.run(asyncio.wait_for(scenario(), 5))


def test_scope_upgrade_backup_and_quarantine(tmp_path):
    import sqlite3

    path = tmp_path / "resources.db"

    async def run():
        repo = ResourceRepository(path)
        await repo.start()
        origin = ResourceOrigin("qq", "one", "1", "group", "2", "3", "evt", 0)
        first = await repo.register(origin, "image", "bytes", staged=b"data")
        old = await repo.register(
            replace(origin, event_id="missing", adapter_id=None),
            "image",
            "bytes",
            staged=b"old",
        )
        await repo.db.executescript(
            "DROP TABLE resource_quarantine; PRAGMA user_version=0; UPDATE resources SET message_key=id"
        )
        await repo.close()
        await repo.start()
        try:
            with pytest.raises(KeyError):
                await repo.get(old.id)
            assert await repo.pending(1) is None
            assert (
                await repo.register(replace(origin, event_id="other"), "image", "bytes")
                == first
            )
            assert (
                await repo.register(
                    replace(origin, event_id="other", adapter_id="two"),
                    "image",
                    "bytes",
                )
            ).id != first.id
            with pytest.raises(ValueError):
                await repo.register(replace(origin, adapter_id="two"), "image", "bytes")
        finally:
            await repo.close()
        await repo.start()
        await repo.close()
        (backup,) = tmp_path.glob("*.bak")
        with sqlite3.connect(backup) as db:
            assert db.execute(
                "SELECT staged FROM resources WHERE id=?", (old.id,)
            ).fetchone() == (b"old",)
        db.close()

    asyncio.run(run())
