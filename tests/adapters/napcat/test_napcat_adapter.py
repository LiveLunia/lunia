import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from lunia.adapters.napcat.adapter import NapCatAdapter
from lunia.adapters.napcat.client import NapCatClient
from lunia.core.actions.models import SendMessageResult
from lunia.core.events.bus import EventBus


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
    result = asyncio.run(provider.send_message("private", "2", "离线消息"))

    assert result == SendMessageResult("42")
    call_api.assert_awaited_once()
    if mode != "unknown-account":
        bus.publish.assert_called_once_with(result.feedback)
        assert result.feedback is not None
        if mode == "bus-refused":
            assert result.feedback.event_id in caplog.text
    else:
        bus.publish.assert_not_called()
        assert "自身发送事件创建失败：账号 ID 尚未获取" in caplog.messages
