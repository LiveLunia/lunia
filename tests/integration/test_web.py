from fastapi.testclient import TestClient

from lunia.web.app import create_app


def test_api_without_build_or_runtime(tmp_path):
    with TestClient(
        create_app(home=tmp_path / "web", dist=tmp_path / "missing"),
        base_url="http://127.0.0.1",
    ) as client:
        assert client.get("/").status_code == 503
        assert client.get("/api/v1/system/health").json() == {"status": "ok"}
        caps = client.get("/api/v1/system/capabilities").json()
        assert caps["auth"] is True
        assert caps["config_read"] and not caps["plugins"]
        schema = client.get("/api/v1/openapi.json").json()
        assert set(schema["paths"]) >= {
            "/api/v1/system/health",
            "/api/v1/system/capabilities",
        }


def test_spa_and_reserved_paths(tmp_path):
    (tmp_path / "index.html").write_bytes(b"spa")
    for directory in ("assets", "fonts"):
        (tmp_path / directory).mkdir()
        (tmp_path / directory / "file").write_bytes(b"static")
    with TestClient(
        create_app(home=tmp_path / "web", dist=tmp_path), base_url="http://127.0.0.1"
    ) as client:
        for route in ("/", "/login", "/studio/editor", "/apiary"):
            assert client.get(route).content == b"spa"
        for directory in ("assets", "fonts"):
            assert client.get(f"/{directory}/file").content == b"static"
            assert client.get(f"/{directory}/missing").status_code == 404
        for path in ("/api", "/api/v1/missing", "/assets", "/fonts"):
            assert client.get(path).status_code == 404
        assert client.post("/studio").status_code == 405
