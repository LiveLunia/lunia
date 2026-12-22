import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from threading import Thread

import httpx
import pytest
import yaml
from fastapi import FastAPI
from websockets.sync.client import connect
from websockets.sync.server import serve
from websockets.typing import Origin

from lunia.application import Application, Conflict
from lunia.cli import management_server
from lunia.paths import Home
from lunia.web.auth import Auth

ROOT = Path(__file__).resolve().parents[2]


def test_management(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = dict(
        os.environ,
        LUNIA_HOME=str(tmp_path),
        PYTHONPATH=str(ROOT / "src"),
        OFFLINE_KEY="offline",
        OFFLINE_TOKEN="offline",
        NO_PROXY="127.0.0.1",
        LUNIA_FILE_LOG="0",
    )
    cmd = [sys.executable, "-X", "utf8", "-m", "lunia"]
    proc = subprocess.Popen(
        [*cmd, "--no-browser", "--port", str(port)],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    assert proc.stdout
    try:
        for line in proc.stdout:
            if "仅显示一次" in line.decode():
                password = line.decode().strip().split("：")[-1]
                break
        else:
            raise AssertionError("initialization failed")
        with httpx.Client(
            base_url=url + "/api/v1/", headers={"Origin": url}, trust_env=False
        ) as c:

            def wait(status, connected=False):
                for _ in range(200):
                    data = c.get("runtime/status").raise_for_status().json()
                    if data["status"] == status and (
                        not connected or data["platforms"][0]["connected"]
                    ):
                        return data
                    time.sleep(0.05)
                raise AssertionError(status)

            for _ in range(100):
                try:
                    assert c.get("runtime/status").status_code == 401
                    break
                except httpx.ConnectError:
                    time.sleep(0.05)
            c.post("auth/login", json={"password": password}).raise_for_status()
            c.post("runtime/start").raise_for_status()
            assert c.post("runtime/start").status_code == 409
            assert wait("failed")["error"]

            def napcat(ws):
                ws.wait_closed()

            with serve(napcat, "127.0.0.1", 0) as server:
                Thread(target=server.serve_forever, daemon=True).start()
                config = yaml.safe_load(
                    (ROOT / "config.example.yaml").read_text(encoding="utf8")
                )
                config["napcat"].update(
                    url=f"ws://127.0.0.1:{server.socket.getsockname()[1]}",
                    token_env="OFFLINE_TOKEN",
                )
                config["llm"]["providers"] = {
                    "mock": {
                        "base_url": "http://127.0.0.1:1",
                        "api_key_env": "OFFLINE_KEY",
                    }
                }
                config["llm"]["models"] = {
                    "chat": {"provider": "mock", "model_id": "offline"}
                }
                config["actor"].update(id="offline", chat_model="chat")
                (tmp_path / "config.yaml").write_text(
                    yaml.safe_dump(config), encoding="utf8"
                )
                c.post("runtime/start").raise_for_status()
                initial = wait("running", True)
                assert (
                    initial["active_chat_model"] == "offline" and initial["runtime_id"]
                )
                with connect(
                    f"ws://127.0.0.1:{port}/api/v1/ws/logs",
                    origin=Origin(url),
                    additional_headers={
                        "Cookie": f"lunia_session={c.cookies['lunia_session']}"
                    },
                    proxy=None,
                ) as logs:
                    history = json.loads(logs.recv(timeout=5))
                    assert history["type"] == "history" and history["items"]
                    c.post("runtime/restart").raise_for_status()
                restarted = wait("running", True)
                assert restarted["runtime_id"] != initial["runtime_id"]
                with connect(
                    f"ws://127.0.0.1:{port}/api/v1/ws/logs",
                    origin=Origin(url),
                    additional_headers={
                        "Cookie": f"lunia_session={c.cookies['lunia_session']}"
                    },
                    proxy=None,
                ) as logs:
                    snapshot = json.loads(logs.recv(timeout=5))
                    assert history["stream_id"] == snapshot["stream_id"]
                    assert {initial["runtime_id"], restarted["runtime_id"]} <= {
                        r["runtime_id"] for r in snapshot["items"]
                    }
                c.post("runtime/stop").raise_for_status()
                wait("stopped")
                c.post("runtime/start").raise_for_status()
                wait("running", True)
                c.post("runtime/abort").raise_for_status()
                wait("stopped")
            subprocess.run(
                [*cmd, "reset-password"],
                cwd=tmp_path,
                env=env,
                stdout=subprocess.DEVNULL,
                check=True,
            )
            assert c.get("runtime/status").status_code == 401
    finally:
        proc.kill()
        proc.wait(timeout=10)
        proc.stdout.close()


def test_worker_crash_and_second_stop(tmp_path, monkeypatch):
    # 真实管道和进程，替身忽略排空请求以稳定覆盖第二次停止。
    spawn = asyncio.create_subprocess_exec
    script = """import time
print('{"type":"status","data":{}}',flush=True)
time.sleep(30)
"""

    async def launch(*args, **kwargs):
        assert args[-1] == str(tmp_path)
        return await spawn(sys.executable, "-I", "-c", script, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    async def scenario():
        app = Application(Home(tmp_path))

        async def start():
            app.start()
            with pytest.raises(Conflict):
                app.start()
            while app.snapshot().status == "starting":
                await asyncio.sleep(0.01)
            assert app.snapshot().status == "running" and app.process and app.task
            return app.process, app.task

        try:
            proc, task = await start()
            proc.kill()
            await task
            assert app.snapshot().status == "failed" and app.snapshot().error
            replacement, task = await start()
            assert replacement is not proc
            app.stop()
            assert app.snapshot().status == "stopping"
            with pytest.raises(Conflict):
                app.start()
            app.stop()
            await task
            assert replacement.returncode is not None
            assert app.snapshot().status == "stopped" and app.process is None
        finally:
            if app.task:
                app.stop(force=True)
            await app.close()

    asyncio.run(asyncio.wait_for(scenario(), 10))


@pytest.mark.parametrize("mode", ["normal", "stale_transport", "force"])
def test_management_shutdown(tmp_path, monkeypatch, mode):
    home = Home(tmp_path)
    auth = Auth(tmp_path)
    password = auth.initialize()
    assert password
    token = auth.authenticate(password)

    async def scenario():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            addr = sock.getsockname()
            server = management_server(home, addr[1], open_browser=False)
            assert server.config.timeout_graceful_shutdown == 5
            server.config.timeout_graceful_shutdown = 1
            serving = asyncio.create_task(server.serve(sockets=[sock]))
            while not server.started:
                if serving.done():
                    await serving
                await asyncio.sleep(0.02)
            assert isinstance(server.config.app, FastAPI)
            app = server.config.app.state.application
            try:

                def receive():
                    with connect(
                        f"ws://127.0.0.1:{addr[1]}/api/v1/ws/logs",
                        origin=Origin(f"http://127.0.0.1:{addr[1]}"),
                        additional_headers={"Cookie": f"lunia_session={token}"},
                        proxy=None,
                    ) as ws:
                        assert json.loads(ws.recv(timeout=3))["type"] == "history"

                await asyncio.to_thread(receive)
                # 只替换角色工作负载，不替换进程管道或管理逻辑。
                spawn = asyncio.create_subprocess_exec

                async def launch(*args, **kwargs):
                    return await spawn(
                        sys.executable, "-I", "-c", "import os; os.read(0,1)", **kwargs
                    )

                monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
                app.start()
                while app.process is None:
                    await asyncio.sleep(0.01)
                worker = app.process
                waited = asyncio.Event()
                if mode == "stale_transport":

                    async def stale():
                        waited.set()
                        await asyncio.Future()

                    monkeypatch.setattr(server.servers[0], "wait_closed", stale)
                server.force_exit = mode == "force"
                server.should_exit = True
                await asyncio.wait_for(asyncio.shield(serving), 4)
                assert waited.is_set() == (mode == "stale_transport")
                assert worker.returncode is not None and app.process is None
                with socket.socket() as probe:
                    if sys.platform != "win32":
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    probe.bind(addr)
            finally:
                server.should_exit = True
                await app.close()
                if not serving.done():
                    serving.cancel()
                await asyncio.gather(serving, return_exceptions=True)

    asyncio.run(asyncio.wait_for(scenario(), 12))


def test_management_ctrl_c_exits_without_traceback(tmp_path):
    Auth(tmp_path).initialize()
    driver = """
import signal, uvicorn
from lunia.cli import main
original=uvicorn.Server.main_loop
async def interrupt(server):
    signal.raise_signal(signal.SIGINT)
    await original(server)
uvicorn.Server.main_loop=interrupt
main()
"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            driver,
            "--no-browser",
            "--port",
            str(port),
            "--home",
            str(tmp_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        timeout=20,
    )
    assert b"Application shutdown complete" in result.stderr
    assert b"Traceback" not in result.stderr
    assert result.returncode == 0
