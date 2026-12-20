import asyncio

from lunia.logging import get_logger

from .delivery import DeliveryLog, reserved
from .dispatcher import EventDispatcher
from .models import EventEnvelope

logger = get_logger(__name__)


class EventBus:
    """Lunia 进程内事件总线"""

    def __init__(
        self,
        dispatcher: EventDispatcher,
        maxsize: int = 1024,
    ) -> None:
        self.dispatcher = dispatcher
        self.delivery = DeliveryLog()
        self.queue: asyncio.Queue[EventEnvelope] = asyncio.Queue(maxsize=maxsize)
        self.dropped_events = 0
        self.dispatch_failures = 0
        self._task: asyncio.Task[None] | None = None
        self._accepting = False

    async def start(self) -> asyncio.Task[None]:
        """启动事件投递循环"""
        if self._task is not None:
            raise RuntimeError("EventBus 不允许多次启动")

        self._accepting = True
        self._task = asyncio.create_task(
            self._run(),
            name="lunia-event-bus",
        )
        return self._task

    def _check_worker(self) -> None:
        """检查事件投递任务是否意外结束。"""
        if self._task is None:
            raise RuntimeError("EventBus 尚未启动")

        if self._task.cancelling() or self._task.cancelled():
            raise RuntimeError("EventBus 投递任务已取消")
        if not self._task.done():
            return

        exc = self._task.exception()
        if exc is not None:
            raise RuntimeError("EventBus 投递任务异常退出") from exc

        raise RuntimeError("EventBus 投递任务意外结束")

    def publish(self, envelope: EventEnvelope) -> bool:
        """非阻塞入队；返回是否成功入队"""
        try:
            if not self._accepting:
                raise RuntimeError("EventBus 未运行")
            self._check_worker()
            if reserved(envelope, self.queue.qsize(), self.queue.maxsize):
                raise asyncio.QueueFull
            self.queue.put_nowait(envelope)
        except RuntimeError as exc:
            self.delivery.record(envelope.event_id, dispatch="rejected")
            logger.error("EventBus 拒收 event_id=%s reason=%s", envelope.event_id, exc)
            raise
        except asyncio.QueueFull:
            self.delivery.record(envelope.event_id, dispatch="rejected")
            self.dropped_events += 1
            logger.warning(
                "EventBus 队列已满，拒收 event_id=%s dropped_events=%d",
                envelope.event_id,
                self.dropped_events,
            )
            return False

        self.delivery.record(envelope.event_id, dispatch="queued")
        return True

    async def _run(self) -> None:
        """按照入队顺序投递事件"""
        while True:
            envelope = await self.queue.get()

            try:
                accepted = self.dispatcher.dispatch(envelope)
                self.delivery.record(
                    envelope.event_id, dispatch="dispatched" if accepted else "partial"
                )
                if not accepted:
                    self.dispatch_failures += 1
            except Exception as exc:
                self.delivery.record(envelope.event_id, dispatch="partial")
                self.dispatch_failures += 1
                logger.exception(
                    "分发器异常退出 event_id=%s reason=%s",
                    envelope.event_id,
                    type(exc).__name__,
                )
                raise
            finally:
                self.queue.task_done()

    async def stop(self, timeout: float = 5.0) -> None:
        """停止事件接收，排空队列并回收投递任务"""
        if self._task is None:
            return

        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")

        self._accepting = False
        worker = self._task
        drain = asyncio.create_task(
            self.queue.join(),
            name="lunia-event-bus-drain",
        )

        try:
            done, _ = await asyncio.wait(
                {drain, worker},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if worker in done:
                if worker.cancelled():
                    raise RuntimeError("EventBus 投递任务意外取消")

                exc = worker.exception()
                if exc is not None:
                    raise RuntimeError("EventBus 投递任务异常退出") from exc

                raise RuntimeError("EventBus 投递任务意外结束")

            if drain not in done:
                raise TimeoutError(
                    f"EventBus 关闭超时: {timeout}s, 剩余队列事件: {self.queue.qsize()}"
                )

        finally:
            if not drain.done():
                drain.cancel()
            if not worker.done():
                worker.cancel()

            try:
                await asyncio.gather(drain, worker, return_exceptions=True)
            finally:
                self._task = None
                while not self.queue.empty():
                    item = self.queue.get_nowait()
                    self.delivery.record(item.event_id, dispatch="cancelled")
                    self.queue.task_done()
                    logger.error("投递中止 event_id=%s", item.event_id)
