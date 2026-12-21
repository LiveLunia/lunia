"""进程级离线验收。Windows 用 Python SIGINT 模拟，不操作真实控制台进程组。"""

import asyncio
import json
import os
import signal
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
import yaml
from websockets.asyncio.server import serve

ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
WINDOWS_DRIVER = """
import _thread, os, runpy, threading, sys
sys.argv=["lunia","run"]
def interrupts():
    while os.read(0, 1):
        _thread.interrupt_main()
threading.Thread(target=interrupts, daemon=True).start()
runpy.run_module('lunia', run_name='__main__')
"""


@pytest.mark.parametrize("phase", ["idle", "stream", "pacing", "sending", "drain"])
def test_cli_interrupts(tmp_path, phase):
    async def scenario():
        connected = asyncio.Event()
        requested = asyncio.Event()
        sent = asyncio.Event()
        release = asyncio.Event()
        outgoing = []

        async def napcat(ws):
            connected.set()
            if phase != "idle":
                await ws.send(
                    json.dumps(
                        {
                            "post_type": "message",
                            "message_type": "private",
                            "self_id": 1,
                            "user_id": 2,
                            "time": 123,
                            "message_id": 42,
                            "sender": {"nickname": "fixture"},
                            "message": [
                                {"type": "text", "data": {"text": "offline hello"}}
                            ],
                        }
                    )
                )
            async for raw in ws:
                call = json.loads(raw)
                if call["action"] == "send_msg":
                    outgoing.append(call["params"]["message"])
                    sent.set()
                    if phase == "sending":
                        continue
                await ws.send(
                    json.dumps(
                        {
                            "echo": call["echo"],
                            "status": "ok",
                            "retcode": 0,
                            "data": {"message_id": 43, "nickname": "fixture"},
                        }
                    )
                )

        async def model(reader, writer):
            try:
                header = await reader.readuntil(b"\r\n\r\n")
                length = next(
                    int(line.split(b":")[1])
                    for line in header.lower().splitlines()
                    if line.startswith(b"content-length:")
                )
                payload = json.loads(await reader.readexactly(length))
                assert "offline hello" in payload["messages"][-1]["content"]
                requested.set()
                if phase == "stream":
                    await reader.read()
                    return
                if phase == "drain":
                    await release.wait()
                output = "<speech>first</speech>"
                if phase == "pacing":
                    output += "<speech>never</speech>"
                chunk = {
                    "id": "offline",
                    "model": "offline",
                    "created": 1,
                    "object": "chat.completion.chunk",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": output},
                            "finish_reason": "stop",
                        }
                    ],
                }
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\ndata: "
                    + json.dumps(chunk).encode()
                    + b"\n\ndata: [DONE]\n\n"
                )
                await writer.drain()
            finally:
                writer.close()

        async with (
            serve(napcat, HOST, 0) as ws,
            await asyncio.start_server(model, HOST, 0) as http,
        ):
            config = yaml.safe_load(
                (ROOT / "config.example.yaml").read_text(encoding="utf8")
            )
            config["napcat"].update(
                url=f"ws://{HOST}:{ws.sockets[0].getsockname()[1]}",
                token_env="OFFLINE_TOKEN",
            )
            config["llm"]["providers"] = {
                "mock": {
                    "base_url": f"http://{HOST}:{http.sockets[0].getsockname()[1]}",
                    "api_key_env": "OFFLINE_KEY",
                }
            }
            config["llm"]["models"] = {
                "chat": {"provider": "mock", "model_id": "offline"}
            }
            actor = config["actor"]
            actor.update(id="offline", chat_model="chat")
            actor["response"]["private_allowlist"] = ["2"]
            actor["pacing"].update(base_delay=90, jitter=0)
            (tmp_path / "config.yaml").write_text(
                yaml.safe_dump(config), encoding="utf8"
            )
            args = (
                ["-c", WINDOWS_DRIVER]
                if sys.platform == "win32"
                else ["-m", "lunia", "run"]
            )
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-X",
                "utf8",
                *args,
                cwd=tmp_path,
                env=dict(
                    os.environ,
                    OFFLINE_TOKEN="offline",
                    OFFLINE_KEY="offline",
                    LUNIA_HOME=str(tmp_path),
                    PYTHONPATH=str(ROOT / "src"),
                    NO_PROXY=HOST,
                    no_proxy=HOST,
                    LUNIA_FILE_LOG="0",
                ),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            assert proc.stdout and proc.stdin

            def interrupt():
                if sys.platform == "win32":
                    assert proc.stdin
                    proc.stdin.write(b"!")
                else:
                    proc.send_signal(signal.SIGINT)

            try:
                await connected.wait()
                if phase != "idle":
                    await requested.wait()
                if phase in ("pacing", "sending"):
                    await sent.wait()
                interrupt()
                await proc.stdout.readuntil("再次按 Ctrl+C".encode())
                if phase == "drain":
                    release.set()
                elif phase != "idle":
                    interrupt()
                output = await asyncio.wait_for(proc.stdout.read(), 6)
                assert await proc.wait() == 0, output.decode()
                assert "Traceback" not in output.decode()
                assert ("正在强制停止" in output.decode()) == (
                    phase not in ("idle", "drain")
                )
            finally:
                release.set()
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
        assert len(outgoing) == int(phase in ("drain", "sending", "pacing"))
        root = tmp_path / "data/actors/offline"
        assert (root / "resources/resources.db").is_file()
        with closing(sqlite3.connect(root / "history.db")) as db:
            rows = [
                json.loads(row[0])
                for row in db.execute("SELECT data FROM events ORDER BY rowid")
            ]
        assert (
            len(rows)
            == {"idle": 0, "stream": 1, "sending": 1, "pacing": 2, "drain": 2}[phase]
        )
        if len(rows) == 2:
            assert rows[-1]["event"]["payload"]["message_id"] == "43"

    asyncio.run(asyncio.wait_for(scenario(), 20))
