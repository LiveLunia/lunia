from fastapi.testclient import TestClient

from lunia.paths import Home
from lunia.web.app import create_app


def test_home_priority_and_initialization(tmp_path, monkeypatch, capsys):
    cwd = tmp_path / "untrusted"
    cwd.mkdir()
    (cwd / "config.yaml").write_text("invalid")
    monkeypatch.chdir(cwd)
    for key in ("USERPROFILE", "HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.delenv("LUNIA_HOME", raising=False)
    assert Home.resolve().root == tmp_path / ".lunia"
    monkeypatch.setenv("LUNIA_HOME", str(tmp_path / "env"))
    assert Home.resolve().root == tmp_path / "env"
    home = Home.resolve(tmp_path / "explicit")
    assert home.root == tmp_path / "explicit"
    with TestClient(create_app(home=home.root), base_url="http://localhost") as client:
        assert client.get("/api/v1/system/health").is_success
    assert home.port() == 8765
    assert home.admin.exists()
    assert not (cwd / "data").exists()
    assert not (tmp_path / "env").exists()
    capsys.readouterr()
    home.config.write_text("invalid: [")
    home.server.write_text("port = 9876")
    custom = home.prompts / "system.md"
    custom.write_text("custom")
    with TestClient(create_app(home=home.root), base_url="http://localhost") as client:
        assert client.get("/api/v1/system/health").is_success
    assert not capsys.readouterr().out
    assert home.port() == 9876 and custom.read_text() == "custom"
    assert home.config.read_text() == "invalid: ["
