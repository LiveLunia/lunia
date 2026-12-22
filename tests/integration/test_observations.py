import logging

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from lunia import worker
from lunia.llm.models import Message, TextPart, Usage
from lunia.llm.protocols.trace import RequestLog
from lunia.logging import turn
from lunia.web.app import create_app
from lunia.web.auth import Auth


@pytest.mark.parametrize("enabled", [False, True])
def test_observations(tmp_path, monkeypatch, enabled):
    url = "http://127.0.0.1"
    password = Auth(tmp_path).initialize(reset=True)
    app = create_app(home=tmp_path)
    monkeypatch.setenv("LUNIA_LLM_RAW", "1" if enabled else "0")
    with TestClient(app, base_url=url, headers={"origin": url}) as c:
        assert c.get("/api/v1/turns").status_code == 401
        with pytest.raises(WebSocketDisconnect), c.websocket_connect("/api/v1/ws/logs"):
            pass
        c.post("/api/v1/auth/login", json={"password": password}).raise_for_status()
        history = app.state.application.history
        monkeypatch.setattr(worker, "send", lambda **frame: history.append(frame))
        logger = logging.getLogger("lunia.llm.protocols.openai")
        handler = worker.ForwardLogs()
        monkeypatch.setattr(logger, "level", logging.INFO)
        logger.addHandler(handler)
        try:
            with (
                turn.set("turn_id=evt_example step=0"),
                RequestLog("model", "provider", "private-key", True) as log,
            ):
                log.request(
                    [{"role": "user", "content": "hello private-key"}],
                    [Message("user", (TextPart("hello private-key"),))],
                    None,
                    None,
                    None,
                    None,
                )
                log.delta("answer private-key")
                log.reason = "stop"
                log.usage = Usage(1, 2, 3)
        finally:
            logger.removeHandler(handler)
        summary = c.get("/api/v1/turns").json()[0]
        assert summary["usage"]["total_tokens"] == 3 and "context" not in summary
        resp = c.get("/api/v1/turns/evt_example")
        assert "private-key" not in resp.text
        item = resp.json()[0]
        assert bool(item["context"]) == bool(item["output"]) == enabled
        with c.websocket_connect("ws://127.0.0.1/api/v1/ws/logs") as ws:
            assert ws.receive_json()["items"][0]["turn_id"] == "evt_example"
            history.append(
                {"type": "log", "data": history.logs[0].model_dump(exclude={"id"})}
            )
            assert ws.receive_json()["type"] == "log"
            c.post("/api/v1/auth/logout")
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()


def test_auth_boundaries_and_log_disconnect(tmp_path):
    url = "http://127.0.0.1"
    password = Auth(tmp_path).initialize()
    app = create_app(home=tmp_path)
    ws_url = "ws://127.0.0.1/api/v1/ws/logs"
    with TestClient(app, base_url=url, headers={"origin": url}) as client:
        for route in ("config", "prompts", "runtime/status", "turns", "turns/unknown"):
            assert client.get("/api/v1/" + route).status_code == 401
        assert client.post("/api/v1/runtime/start").status_code == 401
        client.post(
            "/api/v1/auth/login", json={"password": password}
        ).raise_for_status()
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                ws_url, headers={"origin": "https://other.invalid"}
            ),
        ):
            pass
        with client.websocket_connect(ws_url) as first:
            snapshot = first.receive_json()
            assert (
                snapshot["type"] == "history"
                and snapshot["items"] == []
                and not snapshot["gap"]
            )
        history = app.state.application.history
        for _ in range(205):
            history.append(
                {
                    "type": "log",
                    "data": dict(
                        timestamp="2026-01-01T00:00:00Z",
                        level="INFO",
                        logger="test",
                        channel="engineering",
                        message="ok",
                        turn_id=None,
                    ),
                }
            )
        with client.websocket_connect(
            ws_url + "?after=201&stream_id=" + snapshot["stream_id"]
        ) as resumed:
            frame = resumed.receive_json()
            assert not frame["gap"] and len(frame["items"]) == 4
        with client.websocket_connect(ws_url + "?after=1") as lost:
            assert lost.receive_json()["gap"]
        with client.websocket_connect(ws_url) as second:
            replay = second.receive_json()["items"]
            assert len(replay) == 200 and replay[0]["id"] == 6
            Auth(tmp_path).initialize(reset=True)
            with pytest.raises(WebSocketDisconnect) as error:
                second.receive_json()
            assert error.value.code == 1008


def test_usage_sources_and_eviction():
    from collections import deque

    from lunia.observations import Observations

    h = Observations()
    h.requests = deque(maxlen=2)
    h.runtime_id = "one"
    tokens = dict(input_tokens=2, output_tokens=5, total_tokens=7)

    def add(step, usage=None, estimate=None):
        h.append(
            dict(
                type="trace",
                data=dict(
                    turn_id="t",
                    request_id=str(step),
                    step=step,
                    conversation=None,
                    started_at="2026-12-22T00:00:00Z",
                    model="a",
                    provider="b",
                    status="complete",
                    duration_ms=3,
                    usage=usage,
                    estimate=estimate,
                    finish_reason=None,
                    error=None,
                    context=None,
                    output=None,
                    truncated=False,
                ),
            )
        )

    add(0, None, tokens)
    add(1, tokens, tokens)
    assert h.requests[-1].turn_usage.kind == "subtotal"
    h.append(dict(type="turn_end", turn_id="t", steps=2))
    assert h.requests[-1].turn_usage.kind == "estimated"
    assert h.requests[-1].turn_usage.estimated_total_tokens == 14
    assert h.requests[-1].turn_usage.reported_tokens == 7
    assert h.requests[0].usage_source == "estimated"
    h.runtime_id = "two"
    add(0)
    assert h.requests[-1].turn_usage.kind == "unknown"
    assert h.requests[0].turn_usage.kind == "subtotal"
    assert not h.requests[0].turn_usage.records_complete
    add(1, tokens)
    h.append(dict(type="turn_end", turn_id="t", steps=2))
    assert h.requests[-1].turn_usage.kind == "subtotal"
    h.runtime_id = "three"
    add(0, tokens)
    h.append(dict(type="turn_end", turn_id="t", steps=1))
    assert h.requests[-1].turn_usage.complete
