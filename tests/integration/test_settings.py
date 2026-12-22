from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Barrier, Thread

import yaml
from fastapi.testclient import TestClient

from lunia.config import load_config
from lunia.web.app import create_app
from lunia.web.auth import Auth


@contextmanager
def api(root):
    password = Auth(root).initialize(reset=True)
    url = "http://127.0.0.1"
    with TestClient(
        create_app(home=root), base_url=url + "/api/v1/", headers={"origin": url}
    ) as client:
        client.post("auth/login", json={"password": password}).raise_for_status()
        yield client


def test_settings(tmp_path):
    with api(tmp_path) as c:
        s = c.get("config").raise_for_status().json()

        def update():
            return {"config": s["config"], "revision": s["revision"]}

        body = update()
        assert c.post("config/validate", json=body).status_code == 204
        s = c.put("config", json=body).raise_for_status().json()
        assert c.put("config", json=body).status_code == 409
        for provider in ("deepseek", None):
            value = "abcdefghij123456789"
            resp = c.put(
                "config/secret",
                json={"revision": s["revision"], "provider": provider, "value": value},
            )
            assert value not in resp.text
            s = resp.raise_for_status().json()
        assert s["secrets"]["napcat"]["preview"] == "abc…6789"
        path = tmp_path / "config.yaml"
        assert load_config(path).providers["deepseek"].api_key == value
        assert value not in path.read_text(encoding="utf8")
        s["config"]["llm"]["providers"]["deepseek"]["enabled"] = False
        assert c.post("config/validate", json=update()).status_code == 422
        s["config"]["llm"]["providers"]["deepseek"] = {
            "base_url": "https://other.invalid"
        }
        s = c.put("config", json=update()).raise_for_status().json()
        assert not s["secrets"]["llm:deepseek"]["configured"]
        s = (
            c.put(
                "config/secret",
                json={"revision": s["revision"], "provider": None, "value": None},
            )
            .raise_for_status()
            .json()
        )
        assert not s["secrets"]["napcat"]["configured"]
        p = c.get("prompts").json()
        c.put(
            "prompts",
            json={
                "revision": p["revision"],
                "name": "personality",
                "content": "example",
            },
        ).raise_for_status()
        assert c.put("config", json=update()).status_code == 409
        assert c.get("prompts").json()["prompts"]["personality"]["content"] == "example"


def test_legacy(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    template = (Path(__file__).resolve().parents[2] / "config.example.yaml").read_text(
        encoding="utf8"
    )
    path.write_text(
        "# keep\n"
        + template.replace(
            "injections: []", "injections: [{content: hidden, enabled: false}]"
        ),
        encoding="utf8",
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")
    monkeypatch.setenv("NAPCAT_TOKEN", "token")
    original = load_config(path)
    assert not original.actor.injections
    with api(tmp_path) as c:
        assert load_config(path) == original
        assert c.get("prompts").json()["prompts"]["system"]["source"] == "inline"
        s = c.get("config").json()
        assert s["secrets"]["napcat"]["preview"] is None
        s["config"]["llm"]["providers"]["deepseek"]["base_url"] = (
            "https://other.invalid"
        )
        body = {"revision": s["revision"], "config": s["config"]}
        result = c.put("config", json=body).raise_for_status().json()
        assert not result["secrets"]["llm:deepseek"]["configured"]
        text = path.read_text(encoding="utf8")
        assert "# keep" in text and "DEEPSEEK_API_KEY" not in text
        assert (
            yaml.safe_load(text)["actor"]["system_prompt"]
            == original.actor.system_prompt
        )


def test_local_probe(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        status = 200

        def do_GET(self):
            assert self.path == "/v1/models"
            assert self.headers["Authorization"] == "Bearer test"
            self.send_response(self.status)
            self.send_header("Location", "http://127.0.0.1:1")
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Handler) as server, api(tmp_path) as c:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            s = c.get("config").json()
            s["config"]["llm"]["providers"]["deepseek"]["base_url"] = (
                f"http://127.0.0.1:{server.server_port}/v1"
            )
            s = (
                c.put("config", json={"revision": s["revision"], "config": s["config"]})
                .raise_for_status()
                .json()
            )
            s = (
                c.put(
                    "config/secret",
                    json={
                        "revision": s["revision"],
                        "provider": "deepseek",
                        "value": "test",
                    },
                )
                .raise_for_status()
                .json()
            )
            body = {"revision": s["revision"], "provider": "deepseek"}
            assert c.post("config/test", json=body).status_code == 204
            Handler.status = 302
            assert c.post("config/test", json=body).status_code == 502
        finally:
            server.shutdown()


def test_competing_writers_and_rollback(tmp_path, monkeypatch):
    with api(tmp_path) as c:
        first = c.get("config").json()
        gate = Barrier(2)

        def save(name):
            cfg = deepcopy(first["config"])
            cfg["actor"]["name"] = name
            gate.wait(timeout=5)
            return c.put("config", json={"revision": first["revision"], "config": cfg})

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(save, ["one", "two"]))
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner = next(r.json() for r in responses if r.status_code == 200)
        assert c.get("config").json() == winner
        path = tmp_path / "config.yaml"
        before = path.read_bytes()
        original = set(tmp_path.iterdir())

        def deny(source, destination):
            assert destination == path
            raise PermissionError("private failure detail")

        monkeypatch.setattr("lunia.local.os.replace", deny)
        winner["config"]["actor"]["name"] = "lost"
        resp = c.put(
            "config", json={"config": winner["config"], "revision": winner["revision"]}
        )
        assert resp.status_code == 500 and "private failure detail" not in resp.text
        assert path.read_bytes() == before and set(tmp_path.iterdir()) == original


def test_rebound_provider_cannot_probe_with_old_key(tmp_path):
    with api(tmp_path) as c:
        snapshot = c.get("config").json()
        change = {
            "revision": snapshot["revision"],
            "provider": "deepseek",
            "value": "short",
        }
        saved = c.put("config/secret", json=change).raise_for_status().json()
        assert saved["secrets"]["llm:deepseek"]["preview"] is None
        provider = saved["config"]["llm"]["providers"]["deepseek"]
        provider["api_key_env"] = "UNRELATED_HOST_VARIABLE"
        body = {"revision": saved["revision"], "config": saved["config"]}
        assert c.put("config", json=body).status_code == 422
        del provider["api_key_env"]
        provider["base_url"] = "http://127.0.0.1:1"
        latest = c.put("config", json=body).raise_for_status().json()
        for rev, err in [
            (saved["revision"], "revision_conflict"),
            (latest["revision"], "missing_key"),
        ]:
            response = c.post(
                "config/test", json={"revision": rev, "provider": "deepseek"}
            )
            assert response.status_code == 409 and response.json()["code"] == err


def test_fixed_identity_and_template_restore(tmp_path):
    with api(tmp_path) as c:
        s = c.get("config").json()
        actor = s["config"]["actor"]
        assert not s["actor_id_locked"] and (actor["id"], actor["name"]) == (
            "default",
            "Lunia",
        )
        actor["id"] = "../bad"
        body = {"revision": s["revision"], "config": s["config"]}
        assert c.put("config", json=body).status_code == 422
        actor["id"] = "chosen"
        s = c.put("config", json=body).raise_for_status().json()
        assert s["actor_id_locked"]
        body["revision"] = s["revision"]
        actor["id"] = "other"
        for method, url in [(c.put, "config"), (c.post, "config/validate")]:
            assert method(url, json=body).json()["code"] == "actor_id_locked"
        actor.update(id="chosen", name="Renamed")
        c.put("config", json=body).raise_for_status()
        p = c.get("prompts").json()
        old = {"revision": p["revision"], "name": "system", "confirm": True}
        changed = c.put(
            "prompts",
            json={"revision": p["revision"], "name": "system", "content": "custom"},
        ).json()
        assert c.post("prompts/restore", json=old).status_code == 409
        old.update(revision=changed["revision"], confirm=False)
        assert c.post("prompts/restore", json=old).status_code == 422
        assert c.get("prompts").json()["prompts"]["system"]["content"] == "custom"
        old["confirm"] = True
        restored = c.post("prompts/restore", json=old).raise_for_status().json()
        assert restored["prompts"] == p["prompts"]
    with api(tmp_path) as c:
        assert c.get("config").json()["config"]["actor"]["id"] == "chosen"
        path = tmp_path / "config.yaml"
        path.write_text(
            path.read_text(encoding="utf8").replace("id: chosen", "id: moved"),
            encoding="utf8",
        )
        assert c.get("config").json()["code"] == "actor_id_locked"


def test_policy_legacy_and_omitted_fields(tmp_path):
    with api(tmp_path) as c:
        s = c.get("config").json()
        assert s["legacy_filter"]
        cfg = s["config"]
        cfg["napcat"].update(
            account_id="1", event_filter={"groups": ["10"], "private": []}
        )
        cfg["actor"]["policy"] = {"ignore_patterns": ["("], "groups": {"10": "listen"}}
        body = {"config": cfg, "revision": s["revision"]}
        r = c.post("config/validate", json=body)
        assert r.status_code == 422 and "invalid_pattern" in r.text
        cfg["actor"]["policy"]["ignore_patterns"] = ["^!"]
        s = c.put("config", json=body).raise_for_status().json()
        assert not s["legacy_filter"]
        for k in ("account_id", "event_filter"):
            del cfg["napcat"][k]
        del cfg["actor"]["policy"]
        body["revision"] = s["revision"]
        s = c.put("config", json=body).raise_for_status().json()
        assert s["config"]["actor"]["policy"]["groups"] == {"10": "listen"}
        assert s["config"]["napcat"]["event_filter"]["private"] == []
        assert s["config"]["napcat"]["account_id"] == "1"


def test_independent_timezones_and_context(tmp_path):
    with api(tmp_path) as c:
        s = c.get("config").json()
        cfg = s["config"]
        assert cfg["actor"]["context"]["trim_turns"] == 2
        body = {"config": cfg, "revision": s["revision"]}
        cfg["application"]["display_timezone"] = "Asia/Shanghai"
        cfg["actor"]["context"]["timezone"] = "Unknown/Zone"
        assert "invalid_timezone" in c.post("config/validate", json=body).text
        cfg["actor"]["context"]["timezone"] = "America/New_York"
        cfg["actor"]["context"]["token_budget"] = 0
        assert c.post("config/validate", json=body).status_code == 422
        cfg["actor"]["context"]["token_budget"] = 8192
        cfg["llm"]["models"]["chat"]["context_window"] = 32768
        out = c.put("config", json=body).raise_for_status().json()["config"]
        assert out["application"] == cfg["application"]
        assert out["actor"]["context"] == cfg["actor"]["context"]
        assert out["llm"]["models"]["chat"]["context_window"] == 32768
