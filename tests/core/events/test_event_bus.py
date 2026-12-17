import asyncio

import pytest

from lunia.core.events.bus import EventBus
from lunia.core.events.consumer import AsyncConsumer
from lunia.core.events.dispatcher import EventDispatcher
from lunia.core.events.models import EventEnvelope, MessageEvent, MessagePayload


def _message_envelope(number: int = 1) -> EventEnvelope:
    return EventEnvelope(
        event=MessageEvent(
            platform="qq",
            account_id="1",
            conversation_type="group",
            conversation_id="10",
            conversation_name=None,
            actor_id="2",
            actor_name=None,
            actor_alias=None,
            timestamp=number,
            payload=MessagePayload(message_id=str(number), segments=()),
        ),
        adapter_id=f"adapter-{number}",
    )


class _BrokenDispatcher(EventDispatcher):
    def dispatch(self, envelope: EventEnvelope) -> None:
        raise ValueError("模拟投递循环故障")


def test_bus_fifo() -> None:
    async def scenario() -> None:
        dispatcher = EventDispatcher()
        bus = EventBus(dispatcher)
        received: list[EventEnvelope] = []

        async def handle(envelope: EventEnvelope) -> None:
            received.append(envelope)

        consumer = AsyncConsumer(handle)
        dispatcher.subscribe("chat.message", consumer.receive)
        envelopes = [_message_envelope(number) for number in (1, 2, 3)]
        await bus.start()
        consumer.start()
        try:
            for envelope in envelopes:
                assert bus.publish(envelope) is True
        finally:
            await bus.stop()
            await consumer.stop()

        assert received == envelopes
        assert all(
            receipt is sent for receipt, sent in zip(received, envelopes, strict=True)
        )
        assert [receipt.adapter_id for receipt in received] == [
            "adapter-1",
            "adapter-2",
            "adapter-3",
        ]

    asyncio.run(scenario())


def test_bus_rejects_when_full(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        dispatcher = EventDispatcher()
        bus = EventBus(dispatcher, maxsize=1)
        received: list[EventEnvelope] = []
        dispatcher.subscribe("chat.message", received.append)
        first, second = _message_envelope(), _message_envelope(2)

        await bus.start()
        # 中间没有 await，Bus 的投递任务还没有机会运行。
        assert bus.publish(first) is True
        assert bus.publish(second) is False
        assert bus.dropped_events == 1

        await bus.stop()
        assert received == [first]

    asyncio.run(scenario())
    assert caplog.messages == [
        "EventBus 队列已满, 拒收事件: event_type=chat.message, dropped_events=1"
    ]


def test_bus_detects_worker_failure() -> None:
    async def scenario() -> None:
        bus = EventBus(_BrokenDispatcher())
        await bus.start()
        bus.publish(_message_envelope())

        # 让后台投递任务得到运行机会。
        await asyncio.sleep(0)

        with pytest.raises(RuntimeError, match="投递任务异常退出"):
            bus.publish(_message_envelope(2))

        with pytest.raises(RuntimeError, match="投递任务异常退出"):
            await bus.stop()

    asyncio.run(scenario())


def test_bus_stop_is_idempotent() -> None:
    async def scenario() -> None:
        bus = EventBus(EventDispatcher())
        await bus.start()
        bus.publish(_message_envelope())
        await bus.stop()
        await bus.stop()
        await bus.start()
        assert bus.publish(_message_envelope(2)) is True
        await bus.stop()

    asyncio.run(scenario())


def test_bus_stop_after_worker_failure() -> None:
    async def scenario() -> None:
        bus = EventBus(_BrokenDispatcher())
        await bus.start()
        bus.publish(_message_envelope())
        bus.publish(_message_envelope(2))
        await asyncio.sleep(0)

        with pytest.raises(RuntimeError, match="投递任务异常退出"):
            await asyncio.wait_for(bus.stop(), timeout=1)

        assert bus.queue.qsize() == 1
        await asyncio.wait_for(bus.stop(), timeout=1)

    asyncio.run(scenario())


def test_bus_stop_timeout() -> None:
    async def scenario() -> None:
        bus = EventBus(EventDispatcher())
        await bus.start()
        # 人为增加一项未完成工作，模拟无法排空。
        bus.queue.put_nowait(_message_envelope())
        bus.queue.get_nowait()

        with pytest.raises(TimeoutError, match="关闭超时"):
            await bus.stop(timeout=0.05)

        await asyncio.wait_for(bus.stop(timeout=0.05), timeout=1)

    asyncio.run(scenario())


def test_consumer_stop_reclaims_cancelled_worker_with_pending_events() -> None:
    async def scenario() -> None:
        async def cancel_worker(_envelope: EventEnvelope) -> None:
            raise asyncio.CancelledError()

        consumer = AsyncConsumer(cancel_worker)
        consumer.receive(_message_envelope())
        consumer.receive(_message_envelope(2))
        consumer.start()
        with pytest.raises(RuntimeError, match="AsyncConsumer 已启动"):
            consumer.start()

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(consumer.stop(), timeout=1)

        await consumer.stop()
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(scenario())


def test_full_mailbox_reports_rejected_event(caplog):
    async def ignore(envelope):
        pass

    dispatcher = EventDispatcher()
    consumer = AsyncConsumer(ignore, maxsize=1)
    dispatcher.subscribe("chat.message", consumer.receive)
    dispatcher.dispatch(_message_envelope())
    rejected = _message_envelope(2)
    dispatcher.dispatch(rejected)
    assert "邮箱已满" in caplog.text and rejected.event_id in caplog.text


def test_dispatcher_matches_kind_and_isolates_receivers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dispatcher = EventDispatcher()
    envelope = _message_envelope()
    calls: list[str] = []
    received: list[EventEnvelope] = []
    mismatched: list[EventEnvelope] = []

    def broken(_envelope: EventEnvelope) -> None:
        calls.append("broken")
        raise ValueError("接收者失败")

    def receive(receipt: EventEnvelope) -> None:
        calls.append("receive")
        received.append(receipt)

    dispatcher.subscribe("chat.poke", mismatched.append)
    dispatcher.subscribe("chat.message", broken)
    dispatcher.subscribe("chat.message", receive)
    dispatcher.subscribe("chat.message", receive)
    dispatcher.dispatch(envelope)

    assert calls == ["broken", "receive"]
    assert received == [envelope]
    assert received[0] is envelope
    assert mismatched == []
    assert "事件投递失败: event_type=chat.message" in caplog.messages

    dispatcher.unsubscribe("chat.message", receive)
    dispatcher.unsubscribe("chat.message", broken)
    dispatcher.dispatch(envelope)
    assert calls == ["broken", "receive"]
