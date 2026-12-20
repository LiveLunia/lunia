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
    def dispatch(self, envelope: EventEnvelope) -> bool:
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
        assert bus.dispatch_failures == 0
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
        third = _message_envelope(3)
        assert bus.publish(third) is False
        assert bus.dropped_events == 2
        assert all(
            "队列已满" in line and event.event_id in line
            for line, event in zip(caplog.messages, [second, third], strict=True)
        )

        await bus.stop()
        assert received == [first]

    asyncio.run(scenario())


def test_bus_detects_worker_failure(caplog) -> None:
    async def scenario() -> None:
        bus = EventBus(_BrokenDispatcher())
        await bus.start()
        first, second = _message_envelope(), _message_envelope(2)
        with pytest.raises(RuntimeError, match="未运行"):
            EventBus(EventDispatcher()).publish(first)
        assert "未运行" in caplog.text and first.event_id in caplog.text
        caplog.clear()
        bus.publish(first)

        # 让后台投递任务得到运行机会。
        await asyncio.sleep(0)

        with pytest.raises(RuntimeError, match="投递任务异常退出"):
            bus.publish(second)
        assert first.event_id in caplog.text and "ValueError" in caplog.text
        assert second.event_id in caplog.text and "投递任务异常退出" in caplog.text
        assert bus.dispatch_failures == 1

        with pytest.raises(RuntimeError, match="投递任务异常退出"):
            await bus.stop()

    asyncio.run(scenario())


def test_bus_rejects_while_worker_cancellation_is_pending(caplog):
    async def scenario():
        bus = EventBus(EventDispatcher())
        worker = await bus.start()
        worker.cancel()
        event = _message_envelope()
        with pytest.raises(RuntimeError, match="已取消"):
            bus.publish(event)
        assert event.event_id in caplog.text and "已取消" in caplog.text
        with pytest.raises(RuntimeError, match="意外取消"):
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

        assert bus.queue.empty()
        assert bus.delivery.counts["dispatch.cancelled"] == 1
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
    assert dispatcher.dispatch(_message_envelope()) is True
    rejected = _message_envelope(2)
    assert dispatcher.dispatch(rejected) is False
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
    assert dispatcher.dispatch(envelope) is False

    assert calls == ["broken", "receive"]
    assert received == [envelope]
    assert received[0] is envelope
    assert mismatched == []
    assert envelope.event_id in caplog.text and "reason=ValueError" in caplog.text

    dispatcher.unsubscribe("chat.message", receive)
    dispatcher.unsubscribe("chat.message", broken)
    assert dispatcher.dispatch(envelope) is False
    assert "无订阅者" in caplog.text
    assert calls == ["broken", "receive"]


def test_rejection_isolated_and_counted_after_bus_acceptance(caplog):
    async def scenario():
        dispatcher = EventDispatcher()
        bus = EventBus(dispatcher)
        accepted = []
        dispatcher.subscribe("chat.message", lambda event: False)
        dispatcher.subscribe("chat.message", accepted.append)
        event = _message_envelope()
        await bus.start()
        assert bus.publish(event) is True
        await bus.stop()
        assert accepted == [event]
        assert bus.dispatch_failures == 1 and bus.dropped_events == 0
        assert event.event_id in caplog.text and "订阅者拒收" in caplog.text

    asyncio.run(scenario())


def test_consumer_failure_and_worker_exit(caplog):
    async def scenario():
        first, second, third = [_message_envelope(i) for i in range(3)]

        async def handle(event):
            if event is first:
                raise ValueError("bad event")
            raise asyncio.CancelledError

        consumer = AsyncConsumer(handle)
        task = consumer.start()
        assert consumer.receive(first) and consumer.receive(second)
        with pytest.raises(asyncio.CancelledError):
            await task
        assert consumer.receive(third) is False
        assert [
            consumer.delivery.get(e.event_id).consumption
            for e in (first, second, third)
        ] == ["failed", "cancelled", "rejected"]
        assert consumer.mailbox.empty()
        assert first.event_id in caplog.text and "reason=ValueError" in caplog.text
        assert second.event_id in caplog.text and "处理被取消" in caplog.text
        assert third.event_id in caplog.text and "退出" in caplog.text
        with pytest.raises(asyncio.CancelledError):
            await consumer.stop()
        assert consumer.receive(third) is False

    asyncio.run(scenario())


def test_delivery_tracks_rejection_and_commit_separately():
    async def scenario():
        dispatcher = EventDispatcher()
        bus = EventBus(dispatcher)

        async def commit(e):
            return True

        consumer = AsyncConsumer(commit, 1, delivery=bus.delivery)
        dispatcher.subscribe("chat.message", consumer.receive)
        first, second = _message_envelope(), _message_envelope(2)
        await bus.start()
        assert bus.publish(first) and bus.publish(second)
        await bus.queue.join()
        assert bus.delivery.get(first.event_id).consumption == "accepted"
        result = bus.delivery.get(second.event_id)
        assert (result.dispatch, result.consumption) == ("partial", "rejected")
        consumer.start()
        await consumer.stop()
        await bus.stop()
        assert bus.delivery.get(first.event_id).consumption == "persisted"

    asyncio.run(scenario())


def test_feedback_reserve_is_bounded_and_keeps_fifo():
    from dataclasses import replace

    async def scenario():
        dispatcher = EventDispatcher()
        bus = EventBus(dispatcher, maxsize=16)
        events = [_message_envelope(i) for i in range(17)]
        own = replace(
            events[-1], event=replace(events[-1].event, actor_id="1"), lunia_sent=True
        )
        received = []
        dispatcher.subscribe("chat.message", received.append)
        await bus.start()
        assert all(bus.publish(e) for e in events[:15])
        assert not bus.publish(events[15])
        assert bus.publish(own)
        rejected = replace(own, event_id=_message_envelope().event_id)
        assert not bus.publish(rejected)
        await bus.stop()
        assert bus.delivery.get(rejected.event_id).dispatch == "rejected"
        assert received == [*events[:15], own]

    asyncio.run(scenario())


def test_interrupted_start_cancels_prequeued_events_before_restart():
    async def scenario():
        handled = []

        async def handle(event):
            handled.append(event)

        consumer = AsyncConsumer(handle)
        old, fresh = _message_envelope(), _message_envelope(2)
        assert consumer.receive(old)
        await consumer.stop()
        assert consumer.delivery.get(old.event_id).consumption == "cancelled"
        await asyncio.wait_for(consumer.mailbox.join(), timeout=1)
        consumer.start()
        assert consumer.receive(fresh)
        await consumer.stop()
        assert handled == [fresh]

    asyncio.run(scenario())
