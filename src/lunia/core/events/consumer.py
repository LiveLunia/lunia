import asyncio
import sqlite3
from collections.abc import Awaitable, Callable

from lunia.core.history.store import HISTORY_FAILURES
from lunia.logging import get_logger

from .delivery import DeliveryLog, reserved
from .models import EventEnvelope

logger = get_logger(__name__)

type AsyncHandler = Callable[[EventEnvelope], Awaitable[bool | None]]


class AsyncConsumer:
    """通过同步接收入口排队，并逐条执行异步处理器。"""

    def __init__(
        self,
        handler: AsyncHandler,
        maxsize: int = 256,
        *,
        delivery: DeliveryLog | None = None,
    ) -> None:
        self.handler = handler
        self.delivery = delivery or DeliveryLog()
        self.mailbox: asyncio.Queue[EventEnvelope] = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task[None] | None = None
        self._accepting = True

    def receive(self, envelope: EventEnvelope) -> bool:
        """允许启动前预排队，停止或 worker 退出后拒收。成功仅表示进入邮箱。"""
        worker = self._task
        if not self._accepting or (worker and (worker.done() or worker.cancelling())):
            self.delivery.record(envelope.event_id, consumption="rejected")
            logger.error("消费者已停止或退出，拒收 event_id=%s", envelope.event_id)
            return False
        try:
            if reserved(envelope, self.mailbox.qsize(), self.mailbox.maxsize):
                raise asyncio.QueueFull
            self.mailbox.put_nowait(envelope)
        except asyncio.QueueFull:
            self.delivery.record(envelope.event_id, consumption="rejected")
            logger.error("消费者邮箱已满，拒收 event_id=%s", envelope.event_id)
            return False
        self.delivery.record(envelope.event_id, consumption="accepted")
        return True

    def start(self) -> asyncio.Task[None]:
        if self._task is not None:
            raise RuntimeError("AsyncConsumer 已启动")
        self._accepting = True
        self._task = asyncio.create_task(self.run())
        return self._task

    async def run(self) -> None:
        while True:
            envelope = await self.mailbox.get()

            try:
                self.delivery.record(envelope.event_id, consumption="processing")
                result = await self.handler(envelope)
                self.delivery.record(
                    envelope.event_id,
                    consumption="handled"
                    if result is None
                    else "persisted"
                    if result is True
                    else "skipped",
                )
            except asyncio.CancelledError:
                self.delivery.record(envelope.event_id, consumption="cancelled")
                logger.error("消费者处理被取消 event_id=%s", envelope.event_id)
                raise
            except Exception as exc:
                self.delivery.record(envelope.event_id, consumption="failed")
                if isinstance(exc, HISTORY_FAILURES) and not isinstance(
                    exc, sqlite3.IntegrityError
                ):
                    raise
                logger.exception(
                    "消费者处理事件失败 event_id=%s reason=%s",
                    envelope.event_id,
                    type(exc).__name__,
                )
            finally:
                self.mailbox.task_done()

    async def stop(self) -> None:
        self._accepting = False
        worker = self._task
        if worker is None:
            self._cancel_pending()
            return

        drain = asyncio.create_task(self.mailbox.join())
        try:
            done, _ = await asyncio.wait(
                (drain, worker), return_when=asyncio.FIRST_COMPLETED
            )
            if worker in done:
                await worker
                raise RuntimeError("AsyncConsumer 任务意外结束")
        finally:
            drain.cancel()
            if not worker.done() and not worker.cancelling():
                worker.cancel()
            try:
                await asyncio.gather(drain, worker, return_exceptions=True)
            finally:
                if self._task is worker:
                    self._task = None
                self._cancel_pending()

    def _cancel_pending(self) -> None:
        while not self.mailbox.empty():
            item = self.mailbox.get_nowait()
            self.delivery.record(item.event_id, consumption="cancelled")
            self.mailbox.task_done()
            logger.error("消费中止 event_id=%s", item.event_id)
