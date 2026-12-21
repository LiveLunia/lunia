"""独立命令行进程的信号处理，不在 Runtime 中安装进程级退出钩子。"""

import argparse
import asyncio
import os
import signal
import sys
import webbrowser
from contextlib import closing
from pathlib import Path
from threading import Timer

from lunia.core.runtime import configured_runtime
from lunia.ownership import acquire
from lunia.paths import Home

FORCE_TIMEOUT = 3.0


async def _run(home: Home) -> None:
    runtime = configured_runtime(home)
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


def run_cli(home: Home) -> None:
    try:
        asyncio.run(_run(home))
    except KeyboardInterrupt:
        print("\nLunia 已中断。")


def main() -> None:
    parser = argparse.ArgumentParser(prog="lunia")
    parser.add_argument("command", choices=["run", "reset-password"], nargs="?")
    parser.add_argument(
        "--home", type=Path, help="数据根目录，优先于 LUNIA_HOME 和 ~/.lunia"
    )
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    home = Home.resolve(args.home)
    if args.command == "run":
        try:
            with closing(acquire(home)):
                run_cli(home)
        except BlockingIOError:
            parser.error("当前 Lunia Home 已有角色运行")
        return
    if args.command == "reset-password":
        from lunia.web.auth import Auth

        password = Auth(home.root).initialize(reset=True)
        print(f"新管理密码（仅显示一次）：{password}", flush=True)
        return
    home.initialize()
    if args.port is None:
        try:
            args.port = home.port()
        except (ValueError, OSError) as exc:
            parser.error(f"请检查 {home.server}：{exc}")
    if not 1 <= args.port <= 65535:
        parser.error("端口须在 1 到 65535 之间")
    server = management_server(home, args.port, open_browser=not args.no_browser)
    try:
        server.run()
    except KeyboardInterrupt:
        # Uvicorn 完成停机后会再次触发收到的 SIGINT。
        return


def management_server(home: Home, port: int, *, open_browser: bool):
    import uvicorn

    from lunia.web.app import create_app

    app = create_app(home=home.root)

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started and open_browser:
                await asyncio.to_thread(webbrowser.open, f"http://127.0.0.1:{port}/")

        async def shutdown(self, sockets=None):
            try:
                await super().shutdown(sockets)
            finally:
                # Uvicorn 二次中断会跳过 ASGI lifespan 关闭。
                application = app.state.application
                if application.task is not None:
                    if self.force_exit:
                        application.stop(force=True)
                    await application.close()

    return Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,
            # Proactor 在连接重置后可能未解除 transport，限制 wait_closed 等待。
            timeout_graceful_shutdown=5,
        )
    )
