import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.client import NapCatClient
from lunia.core.actions.models import SendMessageResult
from lunia.core.events.bus import EventBus
from lunia.core.events.dispatcher import EventDispatcher
from lunia.core.events.models import TextSegment


def test_client_counts_rejected_chat_and_continues(caplog, monkeypatch):
    async def scenario():
        dispatcher = EventDispatcher()
        bus = EventBus(dispatcher, maxsize=1)
        received = []
        dispatcher.subscribe("chat.message", received.append)
        adapter = NapCatAdapter("offline", bus, "ws://unused.invalid", "test-token")
        client = adapter._client
        event = dict(post_type="message", self_id=1, user_id=2, time=123, message=[])

        async def messages():
            yield json.dumps({**event, "message_id": 2})
            yield json.dumps({"post_type": "meta_event"})
            await bus.queue.join()
            yield json.dumps({**event, "message_id": 3})

        monkeypatch.setattr(client, "ws", messages())
        await bus.start()
        try:
            assert client._handle_message({**event, "message_id": 1}) is True
            await client._receive_loop()
        finally:
            await bus.stop()
        assert [e.event.payload.message_id for e in received] == ["1", "3"]
        assert client.rejected_events == bus.dropped_events == 1
        assert "event_id=" in caplog.text and "队列已满" in caplog.text

    asyncio.run(scenario())


@pytest.mark.parametrize("mode", ["unknown-account", "stopped", "bus-refused"])
def test_adapter_feedback_delivery_after_send(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mode: str
) -> None:
    bus = Mock(spec=EventBus)
    bus.publish.return_value = mode != "bus-refused"
    adapter = NapCatAdapter("offline", bus, "ws://unused.invalid", "test-token")
    call_api = AsyncMock(
        return_value={"status": "ok", "retcode": 0, "data": {"message_id": 42}},
    )
    monkeypatch.setattr(NapCatClient, "call_api", call_api)
    if mode != "unknown-account":
        adapter.on_event(
            {"post_type": "meta_event", "meta_event_type": "heartbeat", "self_id": 1}
        )
    if mode == "stopped":
        adapter.stop_accepting_events()

    provider = adapter.providers.message
    assert provider is not None
    attempt = provider.send_message(
        "private", "2", (TextSegment("离线消息"),), account_id="1"
    )
    if mode == "unknown-account":
        from lunia.core.actions.errors import ActionRejectedError

        with pytest.raises(ActionRejectedError):
            asyncio.run(attempt)
        call_api.assert_not_awaited()
        bus.publish.assert_not_called()
        return
    result = asyncio.run(attempt)
    assert result == SendMessageResult("42")
    call_api.assert_awaited_once()
    bus.publish.assert_called_once_with(result.feedback)
    assert result.feedback is not None
    if mode == "bus-refused":
        assert result.feedback.event_id in caplog.text
