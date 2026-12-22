"""管理服务事件循环独占的单角色进程控制。"""

import asyncio
import json
import sys
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from lunia.observations import Observations
from lunia.paths import Home


class ActorInfo(BaseModel):
    name: str


class Platform(BaseModel):
    name: str
    connected: bool


class RuntimeStatus(BaseModel):
    runtime_id: str | None = None
    status: Literal["starting", "running", "stopping", "stopped", "failed"] = "stopped"
    actor: ActorInfo | None = None
    platforms: list[Platform] = []
    active_chat_model: str | None = None
    uptime_seconds: int = 0
    error: str | None = None


class Conflict(Exception):
    pass


class Application:
    def __init__(self, home: Home):
        self.home = home
        self.state = RuntimeStatus()
        self.history = Observations()
        self.process: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task[None] | None = None
        self.started = 0.0
        self.revision = None
        self.restart = False
        self.forced = False

    def snapshot(self) -> RuntimeStatus:
        if self.started:
            self.state.uptime_seconds = int(monotonic() - self.started)
        return self.state.model_copy()

    def start(self) -> None:
        if self.task is not None:
            raise Conflict
        self.forced = False
        self.revision = None
        self.history.runtime_id = uuid4().hex
        self.state = RuntimeStatus(
            status="starting", runtime_id=self.history.runtime_id
        )
        self.history.lifecycle("角色启动中")
        self.task = asyncio.create_task(self._run())

    def stop(self, *, force: bool = False, restart: bool = False) -> None:
        if self.task is None or (restart and self.state.status != "running"):
            raise Conflict
        self.restart = restart
        self.forced = force or self.state.status == "stopping"
        self.state.status = "stopping"
        self.history.lifecycle("角色强制停止中" if self.forced else "角色停止中")
        self._signal()

    def _signal(self) -> None:
        proc = self.process
        if proc is None or proc.returncode is not None:
            return
        try:
            if self.forced:
                proc.kill()
            else:
                assert proc.stdin
                proc.stdin.write(b"S")
        except ProcessLookupError, BrokenPipeError, ConnectionResetError:
            # 进程已退出，由唯一的等待任务回收。
            return

    async def _run(self) -> None:
        error = None
        try:
            proc = self.process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-X",
                "utf8",
                "-m",
                "lunia.worker",
                str(self.home.root),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=2**20,
            )
            if self.state.status == "stopping":
                self._signal()
            assert proc.stdout
            async for line in proc.stdout:
                frame = json.loads(line)
                if frame["type"] in ("log", "trace", "turn_end"):
                    self.history.append(frame)
                elif frame["type"] == "error":
                    error = frame["message"]
                elif frame["type"] == "status" and self.state.status != "stopping":
                    if not self.started:
                        self.history.lifecycle("角色运行中")
                        self.started = monotonic()
                        self.revision = frame.get("revision")
                    self.state = RuntimeStatus(
                        status="running",
                        runtime_id=self.history.runtime_id,
                        **frame["data"],
                    )
            code = await proc.wait()
            if not self.forced and (code or self.state.status != "stopping"):
                error = error or f"角色意外退出（{code}）"
        except OSError, ValueError, KeyError, TypeError:
            error = "角色进程启动或通信失败"
        finally:
            if self.process:
                if self.process.returncode is None:
                    self.forced = True
                    self._signal()
                await self.process.wait()
                if self.process.stdin:
                    self.process.stdin.close()
            self.process = None
            self.started = 0.0
            self.task = None
            self.state = RuntimeStatus(
                status="failed" if error else "stopped",
                error=error,
                runtime_id=self.history.runtime_id,
            )
            self.history.lifecycle(error or "角色已停止", "ERROR" if error else "INFO")
            restart, self.restart = self.restart, False
            if restart and not error:
                self.start()

    async def close(self) -> None:
        self.restart = False
        if self.task:
            if self.state.status != "stopping":
                self.stop()
            try:
                await asyncio.wait_for(asyncio.shield(self.task), 70)
            except TimeoutError:
                if self.task:
                    self.stop(force=True)
                    await self.task
