import asyncio
from collections.abc import Awaitable, Callable

from lunia.logging import get_logger

from .models import EventEnvelope

logger = get_logger(__name__)

type AsyncHandler = Callable[[EventEnvelope], Awaitable[None]]


class AsyncConsumer:
    """通过同步接收入口排队，并逐条执行异步处理器。"""

    def __init__(
        self,
        handler: AsyncHandler,
        maxsize: int = 256,
    ) -> None:
        self.handler = handler
        self.mailbox: asyncio.Queue[EventEnvelope] = asyncio.Queue(maxsize=maxsize)
        self._task: asyncio.Task[None] | None = None

    def receive(self, envelope: EventEnvelope) -> None:
        self.mailbox.put_nowait(envelope)

    def start(self) -> asyncio.Task[None]:
        if self._task is not None:
            raise RuntimeError("AsyncConsumer 已启动")
        self._task = asyncio.create_task(self.run())
        return self._task

    async def run(self) -> None:
        while True:
            envelope = await self.mailbox.get()

            try:
                await self.handler(envelope)
            except Exception:
                logger.exception("消费者处理事件失败")
            finally:
                self.mailbox.task_done()

    async def stop(self) -> None:
        worker = self._task
        if worker is None:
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
