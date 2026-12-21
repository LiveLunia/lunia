from fastapi.testclient import TestClient

from lunia.web.app import create_app
from lunia.web.auth import COOKIE, Auth


def test_password_flow(tmp_path, capsys):
    url = "https://127.0.0.1:8765"
    path = "/api/v1/auth/"
    with TestClient(create_app(home=tmp_path), base_url=url) as client:
        password = capsys.readouterr().out.strip().split("：")[-1]
        body = {"password": password, "remember": True}
        assert client.post(path + "login", json=body).status_code == 403
        client.headers["origin"] = url
        bad = client.post(path + "login", json={**body, "username": "x"})
        assert bad.status_code == 422 and password not in bad.text
        login = client.post(path + "login", json=body)
        assert login.json() == {"authenticated": True}
        cookie = login.headers["set-cookie"]
        assert all(
            x in cookie
            for x in ("HttpOnly", "Secure", "Max-Age=2592000", "SameSite=strict")
        )
        token = client.cookies[COOKIE]
        assert all(
            v.encode() not in (tmp_path / "data/web/admin.sqlite3").read_bytes()
            for v in (password, token)
        )
    with TestClient(
        create_app(home=tmp_path), base_url=url, headers={"origin": url}
    ) as client:
        assert not capsys.readouterr().out
        second = Auth(tmp_path).authenticate(password, remember=True)
        client.cookies.set(COOKIE, token)
        assert client.get(path + "session").json()["authenticated"]
        assert (
            client.post(
                path + "password",
                json={"current_password": password, "new_password": "changed"},
            ).status_code
            == 204
        )
        assert not Auth(tmp_path).valid(token)
        assert not Auth(tmp_path).valid(second)
        assert (
            client.post(path + "login", json={"password": password}).status_code == 401
        )
        assert (
            client.post(path + "login", json={"password": "changed"}).status_code == 200
        )
        assert client.post(path + "logout").status_code == 204
        assert not client.get(path + "session").json()["authenticated"]


def test_limit_expiry_reset_and_proxy(tmp_path, monkeypatch):
    auth = Auth(tmp_path)
    password = auth.initialize()
    with TestClient(
        create_app(home=tmp_path),
        base_url="http://localhost:8765",
        headers={"origin": "http://127.0.0.1:5182"},
    ) as c:
        path = "/api/v1/auth/login"
        monkeypatch.setattr("lunia.web.auth.time", lambda: 40)
        for _ in range(5):
            assert c.post(path, json={"password": "wrong"}).status_code == 401
        assert c.post(path, json={"password": password}).status_code == 429
        monkeypatch.setattr("lunia.web.auth.time", lambda: 100)
        assert c.post(path, json={"password": password}).status_code == 200
        token = c.cookies[COOKIE]
        assert password
        persistent = auth.authenticate(password, remember=True)
        assert auth.valid(token)
        monkeypatch.setattr("lunia.web.auth.time", lambda: 43300)
        assert not auth.valid(token)
        assert auth.valid(persistent)
        monkeypatch.setattr("lunia.web.auth.time", lambda: 100 + 30 * 86400)
        assert not auth.valid(persistent)
        assert c.post(path, json={"password": password}).status_code == 200
        auth.initialize(reset=True)
        assert not auth.valid(c.cookies[COOKIE])
