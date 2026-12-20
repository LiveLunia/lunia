"""独立命令行进程的信号处理，不在 Runtime 中安装进程级退出钩子。"""

import asyncio
import os
import signal
import sys
from threading import Timer

from lunia.core.runtime import configured_runtime

FORCE_TIMEOUT = 3.0


async def _run() -> None:
    runtime = configured_runtime()
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    stopping = False
    deadline: Timer | None = None

    def interrupt() -> None:
        nonlocal stopping, deadline
        if task.done() or deadline is not None:
            return
        if not stopping:
            stopping = True
            runtime.stop_accepting_events()
            task.cancel()
            print("正在停止接收消息并排空响应。再次按 Ctrl+C 强制停止。", flush=True)
        else:
            print("正在强制停止，未确认的发送结果可能未知。", flush=True)
            # 仅限独立 CLI。即使底层连接清理卡住，也不重新等待完整排空期限。
            deadline = Timer(FORCE_TIMEOUT, os._exit, args=(130,))
            deadline.daemon = True
            deadline.start()
            runtime.interrupt_drain()

    previous = signal.signal(
        signal.SIGINT, lambda *_: loop.call_soon_threadsafe(interrupt)
    )

    # Windows 空闲时 Proactor 可能长时间等待 I/O，定期让主线程处理信号。
    def wake() -> None:
        nonlocal tick
        tick = loop.call_later(0.2, wake)

    tick = loop.call_later(0.2, wake) if sys.platform == "win32" else None
    try:
        print("正在启动 Lunia，按 Ctrl+C 停止。", flush=True)
        await runtime.run()
    except asyncio.CancelledError:
        if not stopping:
            raise
    finally:
        signal.signal(signal.SIGINT, previous)
        if tick is not None:
            tick.cancel()
        if deadline is not None:
            deadline.cancel()
    if stopping:
        print("Lunia 已停止。", flush=True)


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        print("\nLunia 已中断。")
