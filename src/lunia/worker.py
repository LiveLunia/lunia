"""单次 Runtime 子进程。stdin 为管理管道，stdout 仅输出 JSON 行。"""

import asyncio
import json
import logging
import os
import signal
import sys
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from lunia.config import ConfigError, load_config
from lunia.core.runtime import Runtime
from lunia.local import revision
from lunia.logging import (
    opt_in_debug_enabled,
    protect_credentials,
    redact,
    setup_logging,
    turn,
)
from lunia.ownership import acquire
from lunia.paths import Home

_pipe = sys.stdout
_write = threading.Lock()


def send(**frame) -> None:
    with _write:
        print(json.dumps(frame, ensure_ascii=False), file=_pipe, flush=True)


class ForwardLogs(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno < logging.INFO and not opt_in_debug_enabled():
            return
        if ended := getattr(record, "turn_end", None):
            send(type="turn_end", turn_id=ended, steps=getattr(record, "steps", None))
            return
        channel = getattr(record, "channel", None)
        if channel in ("raw", "formatted"):
            return
        detail = getattr(record, "request_detail", None)
        turn_id = turn.get().partition(" ")[0].removeprefix("turn_id=") or None
        if detail:
            data = dict(detail, truncated=False)
            for key in (
                "context",
                "output",
                "model",
                "provider",
                "finish_reason",
                "conversation",
                "error",
            ):
                if data[key] is not None:
                    value = redact(data[key])
                    limit = 60000 if key in {"context", "output"} else 512
                    if len(value) > limit:
                        data["truncated"] = True
                    data[key] = value[:limit]
            turn_id = data["turn_id"]
            send(type="trace", data=data)
        send(
            type="log",
            data=dict(
                timestamp=datetime.fromtimestamp(record.created, UTC).isoformat(),
                logger=record.name,
                level=record.levelname,
                turn_id=turn_id,
                channel=channel
                or (
                    "perception" if record.name == "lunia.perception" else "engineering"
                ),
                message=redact(record.getMessage())[:4096],
            ),
        )


def watch(loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> None:
    while os.read(0, 1):
        loop.call_soon_threadsafe(stop.set)
    # 管理端意外消失，仅退出当前角色进程。
    os._exit(1)


async def run(home: Home) -> None:
    stop = asyncio.Event()
    threading.Thread(
        target=watch, args=(asyncio.get_running_loop(), stop), daemon=True
    ).start()
    rev = revision(home.root)
    config = load_config(home.config)
    if rev != revision(home.root):
        raise ConfigError("配置已变更")
    protect_credentials(
        config.napcat.token, *(p.api_key for p in config.providers.values())
    )
    setup_logging(home)
    logging.getLogger("lunia").addHandler(ForwardLogs())
    runtime = Runtime(config, home=home)
    task = asyncio.create_task(runtime.run())

    async def report():
        await runtime.started.wait()
        connected = None
        while True:
            if connected != runtime.adapter.connected:
                connected = runtime.adapter.connected
                send(
                    type="status",
                    revision=rev,
                    data=dict(
                        actor={"name": config.actor.name},
                        platforms=[dict(name="NapCat", connected=connected)],
                        active_chat_model=config.models[
                            config.actor.chat_model
                        ].model_id,
                    ),
                )
            await asyncio.sleep(0.25)

    reporter = asyncio.create_task(report())
    stopping = asyncio.create_task(stop.wait())
    await asyncio.wait([task, stopping], return_when=asyncio.FIRST_COMPLETED)
    reporter.cancel()
    if not task.done():
        runtime.stop_accepting_events()
        task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        if not stop.is_set():
            raise


if __name__ == "__main__":
    sys.stdout = sys.stderr
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        home = Home(Path(sys.argv[1]))
        if not home.root.is_absolute():
            raise ValueError
        with closing(acquire(home)):
            asyncio.run(run(home))
    except ConfigError:
        send(type="error", message="请检查 config.yaml、模型引用与密钥配置")
        sys.exit(1)
    except BlockingIOError:
        send(type="error", message="当前 Lunia Home 已有角色运行")
        sys.exit(1)
    except Exception:
        send(type="error", message="角色启动或运行失败，请检查运行日志")
        sys.exit(1)
