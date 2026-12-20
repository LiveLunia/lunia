import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Literal, TypedDict, Unpack
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from lunia.llm.models import ImagePart
from lunia.llm.protocols.openai import to_image_url
from lunia.resources import store as store_module
from lunia.resources.models import BytesSource, FileSource, ResourceSource, URLSource
from lunia.resources.store import ResourceStore

URL = "https://resources.invalid/resource"
MAX_SIZE = 4

type Handler = (
    Callable[[httpx.Request], httpx.Response]
    | Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]
)


class ResponseStream(httpx.AsyncByteStream):
    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self.chunks = chunks
        self.yielded: list[bytes] = []
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self.chunks:
            self.yielded.append(chunk)
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


async def chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


def unexpected_http(request: httpx.Request) -> httpx.Response:
    pytest.fail(f"Unexpected HTTP request: {request.method} {request.url}")


class Limits(TypedDict, total=False):
    max_resources: int
    max_memory: int
    max_concurrent_reads: int


@asynccontextmanager
async def offline_store(
    monkeypatch: pytest.MonkeyPatch,
    handler: Handler = unexpected_http,
    **limits: Unpack[Limits],
) -> AsyncIterator[ResourceStore]:
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(store_module, "httpx", SimpleNamespace(AsyncClient=client))
    store = ResourceStore(max_size=MAX_SIZE, **limits)
    try:
        yield store
    finally:
        await store.close()


@pytest.mark.parametrize(("bad_bytes", "bad_source"), [(bytearray(b"data"), object())])
def test_invalid_sources_do_not_consume_quota(monkeypatch, bad_bytes, bad_source):
    async def scenario():
        async with offline_store(monkeypatch, max_memory=4, max_resources=1) as store:
            with pytest.raises(TypeError, match="immutable bytes"):
                store.register(BytesSource(bad_bytes))
            with pytest.raises(TypeError, match="Unsupported"):
                store.register(bad_source)
            store.register(BytesSource(b"data"))

    asyncio.run(scenario())


def test_duplicate_bytes_share_quota_until_last_removal(monkeypatch):
    async def scenario():
        async with offline_store(monkeypatch, max_memory=4, max_resources=2) as store:
            first = store.register(BytesSource(b"abcd"))
            second = store.register(BytesSource(bytes(range(97, 101))))
            assert first.id != second.id and first.source is second.source
            with pytest.raises(ValueError, match="count limit"):
                store.register(first.source)
            store.remove(first.id)
            assert await store.read(second.id) == b"abcd"
            with pytest.raises(ValueError, match="memory limit"):
                store.register(BytesSource(b"x"))
            store.remove(second.id)
            store.register(BytesSource(b"next"))

    asyncio.run(scenario())


def test_remote_image_checks_each_download_without_charging_storage(monkeypatch):
    replies = iter([(500, b""), (200, b"12345"), (200, b"abcd"), (200, b"12345")])

    def respond(request):
        status, data = next(replies)
        return httpx.Response(
            status, content=data, headers={"Content-Type": "image/png"}
        )

    async def scenario():
        async with offline_store(
            monkeypatch, respond, max_memory=4, max_resources=2
        ) as store:
            part = ImagePart(store.register(URLSource(URL)).id)
            with pytest.raises(httpx.HTTPStatusError):
                await to_image_url(part, store)
            with pytest.raises(ValueError, match="size limit"):
                await to_image_url(part, store)
            assert await to_image_url(part, store) == "data:image/png;base64,YWJjZA=="
            with pytest.raises(ValueError, match="size limit"):
                await to_image_url(part, store)
            store.register(BytesSource(b"abcd"))

    asyncio.run(scenario())


def test_register_get_and_remove_without_reading_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    path = tmp_path / "original.bin"
    path.write_bytes(b"data")
    sources = (BytesSource(b"data"), FileSource(path), URLSource(URL))

    async def scenario() -> None:
        async with offline_store(monkeypatch) as store:
            resources = [
                store.register(
                    source, mime_type="application/octet-stream", filename="alias.bin"
                )
                for source in sources
            ]
            duplicate = store.register(sources[-1])
            ids = [resource.id for resource in (*resources, duplicate)]
            assert len(set(ids)) == len(ids)
            assert all(resource_id.startswith("res_") for resource_id in ids)
            assert duplicate.mime_type is None
            assert duplicate.filename is None

            for source, resource in zip(sources, resources, strict=True):
                assert resource.source is source
                assert resource.mime_type == "application/octet-stream"
                assert resource.filename == "alias.bin"
                assert store.get(resource.id) is resource
                store.remove(resource.id)
                with pytest.raises(KeyError):
                    store.get(resource.id)
                with pytest.raises(KeyError):
                    store.remove(resource.id)
                with pytest.raises(KeyError):
                    await store.read(resource.id)

            assert store.get(duplicate.id) is duplicate
            assert path.read_bytes() == b"data"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "name", ["max_size", "max_resources", "max_memory", "max_concurrent_reads"]
)
@pytest.mark.parametrize(
    ("value", "error_type"),
    [
        (True, TypeError),
        (1.5, TypeError),
        ("2", TypeError),
        (0, ValueError),
        (-1, ValueError),
    ],
)
def test_capacity_parameters_require_positive_integers(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value,
    error_type: type[Exception],
) -> None:
    client = Mock(side_effect=AssertionError("HTTP client created for invalid limits"))
    monkeypatch.setattr(store_module, "httpx", SimpleNamespace(AsyncClient=client))
    with pytest.raises(error_type, match=name):
        ResourceStore(**{name: value})
    client.assert_not_called()


def test_resource_count_limit_preserves_registrations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def scenario() -> None:
        async with offline_store(monkeypatch, max_resources=2) as store:
            local = store.register(FileSource(tmp_path / "resource"))
            remote = store.register(URLSource(URL))

            for _ in range(2):
                with pytest.raises(ValueError, match="Resource count limit"):
                    store.register(BytesSource(b""))
            assert store.get(local.id) is local
            assert store.get(remote.id) is remote

            store.remove(local.id)
            replacement = store.register(BytesSource(b""))
            assert await store.read(replacement.id) == b""
            with pytest.raises(ValueError, match="Resource count limit"):
                store.register(URLSource(URL))
            assert store.get(remote.id) is remote

    asyncio.run(scenario())


def test_bytes_memory_limit_and_failed_registration_accounting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def scenario() -> None:
        async with offline_store(monkeypatch, max_resources=4, max_memory=5) as store:
            with pytest.raises(ValueError, match="Resource exceeds size limit"):
                store.register(BytesSource(b"abcde"))

            first = store.register(BytesSource(b"abcd"))
            with pytest.raises(ValueError, match="Resource memory limit"):
                store.register(BytesSource(b"xy"))
            second = store.register(BytesSource(b"e"))
            local = store.register(FileSource(tmp_path / "resource"))
            remote = store.register(URLSource(URL))
            assert await store.read(first.id) == b"abcd"
            assert await store.read(second.id) == b"e"

            store.remove(local.id)
            with pytest.raises(KeyError):
                store.remove(local.id)
            with pytest.raises(ValueError, match="Resource memory limit"):
                store.register(BytesSource(b"x"))

            store.remove(first.id)
            with pytest.raises(KeyError):
                store.remove(first.id)
            replacement = store.register(BytesSource(b"wxyz"))
            assert await store.read(replacement.id) == b"wxyz"
            with pytest.raises(ValueError, match="Resource memory limit"):
                store.register(BytesSource(b"x"))
            assert store.get(remote.id) is remote

    asyncio.run(scenario())


@pytest.mark.parametrize("source_kind", ["bytes", "file", "url"])
@pytest.mark.parametrize(
    "parts",
    [(), (b"a", b"b"), (b"ab", b"cd"), (b"ab", b"cde", b"unread")],
    ids=["empty", "within-limit", "at-limit", "over-limit"],
)
def test_read_size_limits(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    source_kind: Literal["bytes", "file", "url"],
    parts: tuple[bytes, ...],
) -> None:
    data = b"".join(parts)
    stream = ResponseStream(chunks(*parts))
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with offline_store(monkeypatch, respond) as store:
            if source_kind == "bytes" and len(data) > MAX_SIZE:
                with pytest.raises(ValueError, match="Resource exceeds size limit"):
                    store.register(BytesSource(data))
                assert requests == []
                return

            source: ResourceSource
            match source_kind:
                case "bytes":
                    source = BytesSource(data)
                case "file":
                    path = tmp_path / "resource.bin"
                    path.write_bytes(data)
                    source = FileSource(path)
                case "url":
                    source = URLSource(URL)

            resource = store.register(source)
            assert requests == []
            if len(data) > MAX_SIZE:
                with pytest.raises(ValueError, match="Resource exceeds size limit"):
                    await store.read(resource.id)
            else:
                assert await store.read(resource.id) == data

            if source_kind == "url":
                (request,) = requests
                assert request.method == "GET"
                assert str(request.url) == URL
                assert stream.yielded == list(
                    parts[:2] if len(data) > MAX_SIZE else parts
                )
                assert stream.closed
            else:
                assert requests == []

    asyncio.run(scenario())


def test_missing_file_error_propagates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "missing.bin"

    async def scenario() -> None:
        async with offline_store(monkeypatch) as store:
            resource_id = store.register(FileSource(path)).id
            with pytest.raises(FileNotFoundError) as raised:
                await store.read(resource_id)
            assert raised.value.filename == str(path)

    asyncio.run(scenario())


@pytest.mark.parametrize("status", [302, 404, 500])
def test_http_status_error_closes_response_without_reading_body(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    stream = ResponseStream(chunks(b"body"))
    urls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        assert str(request.url) == URL
        return httpx.Response(
            status,
            headers={"Location": "https://redirect.invalid/target"}
            if status == 302
            else {},
            stream=stream,
        )

    async def scenario() -> None:
        async with offline_store(monkeypatch, respond) as store:
            resource_id = store.register(URLSource(URL)).id
            with pytest.raises(httpx.HTTPStatusError) as raised:
                await store.read(resource_id)
            assert raised.value.response.status_code == status
            assert urls == [URL]
            assert stream.yielded == []
            assert stream.closed

    asyncio.run(scenario())


@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ConnectTimeout])
def test_http_transport_errors_propagate(
    monkeypatch: pytest.MonkeyPatch, error_type: type[httpx.RequestError]
) -> None:
    failure = error_type("offline connection failure")

    def respond(_request: httpx.Request) -> httpx.Response:
        raise failure

    async def scenario() -> None:
        async with offline_store(monkeypatch, respond) as store:
            resource_id = store.register(URLSource(URL)).id
            with pytest.raises(error_type) as raised:
                await store.read(resource_id)
            assert raised.value is failure

    asyncio.run(scenario())


@pytest.mark.parametrize("error_type", [httpx.ReadError, httpx.ReadTimeout])
def test_http_body_error_propagates_and_closes_response(
    monkeypatch: pytest.MonkeyPatch, error_type: type[httpx.RequestError]
) -> None:
    failure = error_type("offline body failure")

    async def failing_body() -> AsyncIterator[bytes]:
        yield b"ab"
        raise failure

    stream = ResponseStream(failing_body())

    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with offline_store(monkeypatch, respond) as store:
            resource_id = store.register(URLSource(URL)).id
            with pytest.raises(error_type) as raised:
                await store.read(resource_id)
            assert raised.value is failure
            assert stream.yielded == [b"ab"]
            assert stream.closed

    asyncio.run(scenario())


@pytest.mark.parametrize("phase", ["connect", "headers", "body"])
def test_total_url_timeout_covers_each_request_phase(
    monkeypatch: pytest.MonkeyPatch, phase: Literal["connect", "headers", "body"]
) -> None:
    async def scenario() -> None:
        stalled = asyncio.Event()
        unblock = asyncio.Event()

        async def pause_at(current_phase: str) -> None:
            if current_phase == phase:
                stalled.set()
                await unblock.wait()

        async def body() -> AsyncIterator[bytes]:
            yield b"a"
            await pause_at("body")
            yield b"b"

        stream = ResponseStream(body())

        async def respond(_request: httpx.Request) -> httpx.Response:
            await pause_at("connect")
            await pause_at("headers")
            return httpx.Response(200, stream=stream)

        async with offline_store(monkeypatch, respond) as store:
            # Expire the real asyncio deadline only after the tested phase is reached.
            deadline = asyncio.timeout(None)
            timeout = Mock(return_value=deadline)
            resource_id = store.register(URLSource(URL)).id
            with monkeypatch.context() as scoped:
                scoped.setattr(
                    store_module, "asyncio", SimpleNamespace(timeout=timeout)
                )
                task = asyncio.create_task(store.read(resource_id))
                try:
                    await asyncio.wait_for(stalled.wait(), timeout=5)
                    timeout.assert_called_once_with(30.0)
                    deadline.reschedule(asyncio.get_running_loop().time())
                    done, _ = await asyncio.wait([task], timeout=5)
                    assert task in done
                    with pytest.raises(TimeoutError):
                        await task
                finally:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

            if phase == "body":
                assert stream.yielded == [b"a"]
                assert stream.closed

    asyncio.run(scenario())


def test_cancelled_url_read_closes_response(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        reading = asyncio.Event()
        unblock = asyncio.Event()

        async def body() -> AsyncIterator[bytes]:
            yield b"a"
            reading.set()
            await unblock.wait()

        stream = ResponseStream(body())

        def respond(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, stream=stream)

        async with offline_store(monkeypatch, respond) as store:
            resource_id = store.register(URLSource(URL)).id
            task = asyncio.create_task(store.read(resource_id))
            try:
                await asyncio.wait_for(reading.wait(), timeout=5)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert stream.yielded == [b"a"]
                assert stream.closed
                assert store._memory_used == 0
                store.remove(resource_id)
                assert not store._resources
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


@pytest.mark.parametrize("limit", [1, 2])
@pytest.mark.parametrize("outcome", ["success", "failed", "cancelled"])
def test_read_limit_releases_permits(
    monkeypatch: pytest.MonkeyPatch, limit: int, outcome: str
) -> None:
    async def scenario() -> None:
        active = 0
        limit_reached = asyncio.Event()
        release = asyncio.Event()
        waiting = asyncio.Event()
        follower_entered = asyncio.Event()

        async def respond(request: httpx.Request) -> httpx.Response:
            nonlocal active
            if str(request.url) == URL:
                active += 1
                if active == limit:
                    limit_reached.set()
                await release.wait()
                if outcome == "failed":
                    raise httpx.ReadError("offline failure")
                return httpx.Response(200, content=b"held")
            follower_entered.set()
            return httpx.Response(200, content=b"next")

        async with offline_store(
            monkeypatch, respond, max_concurrent_reads=limit
        ) as store:
            held_id = store.register(URLSource(URL)).id
            follower_id = store.register(URLSource(f"{URL}/next")).id

            async def read_held() -> None:
                if outcome == "failed":
                    with pytest.raises(httpx.ReadError, match="offline failure"):
                        await store.read(held_id)
                else:
                    assert await store.read(held_id) == b"held"

            async def read_follower() -> bytes | None:
                waiting.set()
                return await store.read(follower_id)

            async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                readers = [tasks.create_task(read_held()) for _ in range(limit)]
                await limit_reached.wait()
                follower = tasks.create_task(read_follower())
                await waiting.wait()
                assert not follower_entered.is_set()
                assert not follower.done()

                follower.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await follower
                waiting.clear()
                follower = tasks.create_task(read_follower())
                await waiting.wait()
                assert not follower_entered.is_set()

                if outcome == "cancelled":
                    for reader in readers:
                        reader.cancel()
                else:
                    release.set()
                assert await follower == b"next"

    asyncio.run(scenario())


def test_close_clears_registrations_and_closes_http_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    close_transport = AsyncMock()
    monkeypatch.setattr(httpx.MockTransport, "aclose", close_transport)

    async def scenario() -> None:
        async with offline_store(monkeypatch) as store:
            resources = [
                store.register(BytesSource(b"held")),
                store.register(FileSource(tmp_path / "resource")),
                store.register(URLSource(URL)),
            ]
            await asyncio.gather(store.close(), store.close())
            await store.close()
            for resource in resources:
                with pytest.raises(KeyError):
                    store.get(resource.id)
                with pytest.raises(RuntimeError, match="ResourceStore is closed"):
                    await store.read(resource.id)
                with pytest.raises(RuntimeError, match="ResourceStore is closed"):
                    store.register(resource.source)

    asyncio.run(scenario())
    close_transport.assert_awaited_once()


def test_queued_read_rechecks_closed_state(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        reading = asyncio.Event()
        queued = asyncio.Event()

        async def respond(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == URL
            reading.set()
            await asyncio.Future[None]()
            raise AssertionError("Active read should have been cancelled")

        async with offline_store(monkeypatch, respond, max_concurrent_reads=1) as store:
            active_id = store.register(URLSource(URL)).id
            queued_id = store.register(BytesSource(b"next")).id

            async def read_queued() -> None:
                queued.set()
                with pytest.raises(RuntimeError, match="ResourceStore is closed"):
                    await store.read(queued_id)

            async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                active = tasks.create_task(store.read(active_id))
                await reading.wait()
                pending = tasks.create_task(read_queued())
                await queued.wait()
                assert not pending.done()
                await store.close()
                active.cancel()
                await pending

    asyncio.run(scenario())
