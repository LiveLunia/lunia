import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.parser import parse_segments
from lunia.core.actions.errors import ActionRejectedError
from lunia.core.actions.models import RecallAccepted, RecallMessage, SendMessage
from lunia.core.actions.router import ActionRouter
from lunia.core.actions.segments import SendAt, SendFace, SendImage, SendReply
from lunia.core.events.bus import EventBus
from lunia.core.events.models import (
    AtSegment,
    EventEnvelope,
    FaceSegment,
    MessageEvent,
    MessagePayload,
    RecallEvent,
    ReplySegment,
    TextSegment,
    UnknownSegment,
)
from lunia.core.history.store import HistoryStore
from lunia.core.identity import ConversationKey, MessageKey
from lunia.formatters.actor import format_actor_event
from lunia.formatters.ui import format_segments
from lunia.resources.models import BytesSource, ResourceOrigin
from lunia.resources.repository import ResourceRepository
from lunia.resources.storage import LocalBlobStorage
from lunia.resources.store import ResourceStore

KEY = ConversationKey("main", "1", "group", "10")
TARGET = MessageKey(KEY, "42")
TEXT = TextSegment("你好")
SEND = SendMessage("main", "group", "10", (TEXT,), account_id="1")
OK = {"status": "ok", "retcode": 0, "data": {"message_id": 51}}


@pytest.fixture
def stack(tmp_path, monkeypatch):
    history = HistoryStore(tmp_path / "history.db")
    asyncio.run(history.start())
    bus = Mock(spec=EventBus)
    adapter = NapCatAdapter("main", bus, "ws://unused", "token")
    adapter.bind_stores(history)
    adapter.on_event({"post_type": "meta_event", "self_id": 1})
    api = AsyncMock(return_value=OK)
    monkeypatch.setattr(adapter._client, "call_api", api)
    try:
        yield history, adapter, ActionRouter({"main": adapter.providers}), api, bus
    finally:
        asyncio.run(history.close())


def original():
    return EventEnvelope(
        MessageEvent(
            "qq",
            "1",
            "group",
            "10",
            None,
            "2",
            "Minai",
            None,
            1,
            MessagePayload("42", (TEXT,)),
        ),
        "main",
    )


def notice(adapter, mid):
    adapter.on_event(
        dict(
            post_type="notice",
            notice_type="group_recall",
            self_id=1,
            group_id=10,
            user_id=1,
            operator_id=1,
            time=12,
            message_id=mid,
        )
    )


def test_reply_at_order(stack):
    history, _, router, api, _ = stack
    asyncio.run(history.append(original()))
    action = replace(SEND, segments=(SendReply(TARGET), SendAt("2"), TEXT))
    result = asyncio.run(router.execute(action))
    assert result.feedback.event.payload.segments == (
        ReplySegment("42"),
        AtSegment("2"),
        TEXT,
    )
    assert api.await_args.args[1]["message"] == [
        {"type": "reply", "data": {"id": "42"}},
        {"type": "at", "data": {"qq": "2"}},
        {"type": "text", "data": {"text": "你好"}},
    ]


@pytest.mark.parametrize(
    "segments",
    [
        (),
        ("raw",),
        (UnknownSegment("json", {}),),
        (SendAt("all"),),
        (SendFace("all"),),
        (SendAt("0"),),
        (SendAt("abc"),),
        (TEXT, SendReply(TARGET)),
        (SendReply(TARGET), SendReply(TARGET), TEXT),
        (SendReply(TARGET),),
    ],
)
def test_invalid_segments_never_sent(stack, segments):
    _, _, router, api, _ = stack
    with pytest.raises(ValueError):
        asyncio.run(router.execute(replace(SEND, segments=segments)))
    api.assert_not_awaited()


def test_private_at_rejected(stack):
    _, _, router, api, _ = stack
    with pytest.raises(ValueError):
        asyncio.run(
            router.execute(
                replace(SEND, conversation_type="private", segments=(SendAt("2"),))
            )
        )
    api.assert_not_awaited()


@pytest.mark.parametrize(
    "reason",
    [
        "account_id",
        "adapter_id",
        "conversation_id",
        "conversation_type",
        "platform",
        "missing",
        "ambiguous",
        "local",
        "recalled",
    ],
)
def test_reply_denied(stack, reason):
    history, adapter, router, api, bus = stack
    target = TARGET
    event = original()
    if reason == "platform":
        event = replace(event, event=replace(event.event, platform="web"))
    if reason != "missing":
        asyncio.run(history.append(event))
    if reason in ("account_id", "adapter_id", "conversation_id", "conversation_type"):
        target = MessageKey(replace(KEY, **{reason: "other"}), "42")
    elif reason == "ambiguous":
        asyncio.run(history.append(original()))
    elif reason == "local":
        target = MessageKey(KEY, None, event.event_id)
    elif reason == "recalled":
        notice(adapter, 42)
        asyncio.run(history.append(bus.publish.call_args.args[0]))
    with pytest.raises((ValueError, ActionRejectedError)):
        asyncio.run(router.execute(replace(SEND, segments=(SendReply(target), TEXT))))
    api.assert_not_awaited()


def test_recall_accepted_then_notified(stack):
    history, adapter, router, api, bus = stack
    result = asyncio.run(router.execute(SEND))
    asyncio.run(history.append(result.feedback))
    target = MessageKey(KEY, "51")
    action = RecallMessage("main", target)
    assert asyncio.run(router.execute(action)) == RecallAccepted(target)
    api.assert_awaited_with("delete_msg", {"message_id": "51"}, timeout=10.0)
    assert bus.publish.call_count == 1
    assert asyncio.run(history.lookup_message(KEY, "51")).status == "found"
    notice(adapter, 51)
    record = bus.publish.call_args.args[0]
    assert isinstance(record.event, RecallEvent)
    asyncio.run(history.append(record))
    assert asyncio.run(history.lookup_message(KEY, "51")).status == "recalled"
    assert asyncio.run(history.get(result.feedback.event_id)) is not None


@pytest.mark.parametrize(
    "reason",
    [
        "manual",
        "other",
        "restart",
        "recalled",
        "foreign",
        "collision",
        "evicted",
        "account",
    ],
)
def test_recall_denied(stack, reason, monkeypatch):
    history, adapter, router, api, bus = stack
    monkeypatch.setattr("lunia.adapters.napcat.providers.message.MAX_SENT", 1)
    target = MessageKey(KEY, "51")
    if reason in ("manual", "other", "collision"):
        adapter.on_event(
            dict(
                post_type="message_sent" if reason != "other" else "message",
                self_id=1,
                user_id=2,
                group_id=10,
                message_id=51,
                time=12,
                message=[{"type": "text", "data": {"text": "真人"}}],
            )
        )
        asyncio.run(history.append(bus.publish.call_args.args[0]))
    if reason not in ("manual", "other"):
        sent = asyncio.run(router.execute(SEND))
        if reason != "collision":
            asyncio.run(history.append(sent.feedback))
    if reason == "restart":
        adapter.bind_stores(history)
    if reason == "account":
        adapter.on_event(dict(post_type="meta_event", self_id=2))
    if reason == "foreign":
        target = MessageKey(replace(KEY, conversation_id="20"), "51")
    if reason == "evicted":
        api.return_value = dict(OK, data={"message_id": 52})
        asyncio.run(router.execute(SEND))
    if reason == "recalled":
        notice(adapter, 51)
        asyncio.run(history.append(bus.publish.call_args.args[0]))
    api.reset_mock()
    with pytest.raises(ActionRejectedError):
        asyncio.run(router.execute(RecallMessage("main", target)))
    api.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [TimeoutError, ConnectionError, asyncio.CancelledError, ActionRejectedError],
)
def test_uncertain_recall_never_retried(stack, error):
    history, _, router, api, bus = stack
    sent = asyncio.run(router.execute(SEND))
    asyncio.run(history.append(sent.feedback))
    api.reset_mock()
    if error is ActionRejectedError:
        api.return_value = {"status": "failed", "retcode": 1}
    else:
        api.side_effect = error
    action = RecallMessage("main", MessageKey(KEY, "51"))
    with pytest.raises(error):
        asyncio.run(router.execute(action))
    with pytest.raises(ActionRejectedError):
        asyncio.run(router.execute(action))
    assert api.await_count == 1 and bus.publish.call_count == 1


def test_faces_render_separately():
    segments = parse_segments(
        [{"type": "face", "data": {"id": i}} for i in (0, "14", True)]
    )
    assert segments[:2] == (FaceSegment("0"), FaceSegment("14"))
    assert isinstance(segments[2], UnknownSegment)
    assert format_segments(segments[:2]) == "[表情 0][表情 14]"
    event = original().event
    assert isinstance(event, MessageEvent)
    assert "[表情 14]" in format_actor_event(
        replace(event, payload=MessagePayload("42", segments))
    )


@pytest.mark.parametrize(
    "reason",
    [
        "adapter_id",
        "account_id",
        "platform",
        "conversation_id",
        "conversation_type",
        "type",
        "mime",
        "url",
        "path",
        "foreign_store",
        "size",
        "rejected",
        "missing_id",
        "timeout",
        "cancel",
        "repeat",
    ],
)
def test_send_media(stack, tmp_path, reason, monkeypatch):
    history, adapter, router, api, bus = stack
    resources = ResourceStore(
        repository=ResourceRepository(tmp_path / "media.db"),
        storage=LocalBlobStorage(tmp_path / "blobs"),
    )
    adapter.bind_stores(history, resources)

    async def scenario():
        await resources.start()
        try:
            origin = ResourceOrigin("qq", "main", "1", "group", "10", "42")
            if reason in (
                "adapter_id",
                "account_id",
                "platform",
                "conversation_id",
                "conversation_type",
            ):
                origin = replace(origin, **{reason: "other"})
            record = await resources.register_persistent(
                BytesSource(b"GIF89a"),
                origin=origin,
                media_type="record" if reason == "type" else "image",
                mime_type="text/plain" if reason == "mime" else None,
            )
            rid = {
                "url": "https://example.invalid",
                "path": "D:/private",
                "foreign_store": "res_unknown",
            }.get(reason, record.id)
            read = AsyncMock(wraps=resources.read_image)
            monkeypatch.setattr(resources, "read_image", read)
            if reason == "size":
                monkeypatch.setattr("lunia.adapters.napcat.encoder.MAX_IMAGE_BYTES", 10)
            await history.append(original())
            action = replace(
                SEND, segments=(SendReply(TARGET), TEXT, SendImage(rid), SendImage(rid))
            )
            if reason == "repeat":
                result = await router.execute(action)
                assert result.feedback.event.payload.segments[-1].resource_id == rid
                read.assert_awaited_once_with(rid)
                return
            if reason == "missing_id":
                api.return_value = dict(OK, data={})
                assert (await router.execute(action)).feedback is None
            else:
                error = {"timeout": TimeoutError, "cancel": asyncio.CancelledError}.get(
                    reason, ActionRejectedError
                )
                if reason == "rejected":
                    api.return_value = dict(status="failed", retcode=1)
                elif reason in ("timeout", "cancel"):
                    api.side_effect = error
                with pytest.raises(error):
                    await router.execute(action)
            assert api.await_count == int(
                reason in ("missing_id", "rejected", "timeout", "cancel")
            )
            bus.publish.assert_not_called()
        finally:
            await resources.close()

    asyncio.run(scenario())


PRIVATE_KEY = replace(KEY, conversation_type="private", conversation_id="2")
PRIVATE_SEND = replace(SEND, conversation_type="private", conversation_id="2")
PRIVATE_RECALL = RecallMessage("main", MessageKey(PRIVATE_KEY, "51"))


def friend_notice(**extra):
    return (
        dict(
            post_type="notice",
            notice_type="friend_recall",
            self_id=1,
            user_id=1,
            message_id=51,
            time=12,
        )
        | extra
    )


@pytest.mark.parametrize(
    "reason",
    [
        "peer",
        "group",
        "manual",
        "unknown",
        "invalid_platform",
        "restart",
        "other_account",
        "other_adapter",
        "runtime_collision",
        "foreign_notice",
        "already_recalled",
        "account_switch",
    ],
)
def test_private_recall_proof(stack, reason):
    history, adapter, router, api, bus = stack

    async def run():
        receipt = await router.execute(PRIVATE_SEND)
        record = receipt.feedback
        if reason == "manual":
            record = replace(record, lunia_sent=False)
        if reason == "invalid_platform":
            record = replace(record, event=replace(record.event, platform="web"))
        if reason != "unknown":
            await history.append(record)
        if reason in ("peer", "group", "other_account", "other_adapter"):
            event = replace(record.event, conversation_id="3")
            if reason == "group":
                event = replace(event, conversation_type="group")
            if reason == "other_account":
                event = replace(event, account_id="9", actor_id="9")
            await history.append(
                EventEnvelope(
                    event,
                    "other" if reason == "other_adapter" else "main",
                    lunia_sent=True,
                )
            )
        if reason == "runtime_collision":
            await router.execute(replace(PRIVATE_SEND, conversation_id="3"))
        if reason == "restart":
            adapter.bind_stores(history)
        if reason == "already_recalled":
            adapter.on_event(friend_notice(user_id=2))
            await history.append(bus.publish.call_args.args[0])
        if reason == "account_switch":
            adapter.on_event(dict(post_type="meta_event", self_id=9))
        adapter.on_event(
            friend_notice(**({"target_id": 3} if reason == "foreign_notice" else {}))
        )
        if reason == "account_switch":
            assert adapter._account_id == "9"
        else:
            event = bus.publish.call_args.args[0].event
            assert isinstance(event, RecallEvent)
            provider = adapter.providers.message
            assert await provider.resolve_private_recall("other", event) is None
            if reason in ("restart", "foreign_notice"):
                assert await provider.resolve_private_recall("main", event) == (
                    PRIVATE_KEY if reason == "restart" else None
                )
            elif reason not in ("other_adapter", "other_account"):
                assert await provider.resolve_private_recall("main", event) is None
        api.reset_mock()
        if reason in ("other_adapter", "other_account", "foreign_notice"):
            assert await router.execute(PRIVATE_RECALL) == RecallAccepted(
                PRIVATE_RECALL.target
            )
            api.assert_awaited_once_with(
                "delete_msg", {"message_id": "51"}, timeout=10.0
            )
        else:
            with pytest.raises(ActionRejectedError):
                await router.execute(PRIVATE_RECALL)
            api.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize(
    "error", [TimeoutError, ConnectionError, asyncio.CancelledError]
)
def test_private_recall_no_retry_on_unknown_result(stack, error):
    history, _, router, api, bus = stack

    async def run():
        sent = await router.execute(PRIVATE_SEND)
        await history.append(sent.feedback)
        api.reset_mock()
        api.side_effect = error
        with pytest.raises(error):
            await router.execute(PRIVATE_RECALL)
        with pytest.raises(ActionRejectedError):
            await router.execute(PRIVATE_RECALL)
        assert bus.publish.call_count == 1 and api.await_count == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    "conflict",
    [
        dict(group_id=10),
        dict(peer_id=2, target_id=3),
        dict(target_id=1),
        dict(operator_id=3),
        dict(target_id=""),
    ],
)
def test_private_notice_conflicts_are_not_published(stack, conflict):
    _, adapter, _, _, bus = stack
    adapter.on_event(friend_notice(**conflict))
    bus.publish.assert_not_called()


def test_old_account_rejected_after_pacing_and_disconnect(stack, monkeypatch):
    from lunia.actor.pacing import Pacing, PacingConfig
    from lunia.core.actions.models import Poke

    _, adapter, router, api, bus = stack

    async def switch(_):
        adapter.on_event({"post_type": "meta_event", "self_id": 2})

    monkeypatch.setattr("lunia.actor.pacing.sleep", switch)

    async def scenario():
        await Pacing(PacingConfig(enabled=True, first_delay=10)).wait("你好")
        for account in ("2", None, "3"):
            if account is None:
                adapter._client.on_disconnect()
            else:
                adapter.on_event({"post_type": "meta_event", "self_id": int(account)})
            for action in (SEND, Poke("main", "group", "10", "2", account_id="1")):
                with pytest.raises(ActionRejectedError):
                    await router.execute(action)
        api.assert_not_awaited()
        bus.publish.assert_not_called()

    asyncio.run(scenario())
