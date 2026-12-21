"""本机发行验收。只在临时目录安装指定 wheel，使用回环地址与虚构凭据。"""

import argparse
import os
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]


def inspect_archives(wheel: Path):
    dist = ROOT / "frontend/dist"
    assets = {
        p.relative_to(dist).as_posix(): p.read_bytes()
        for p in dist.rglob("*")
        if p.is_file()
    }
    package = {
        p.relative_to(ROOT / "src/lunia").as_posix(): p.read_bytes()
        for p in (ROOT / "src/lunia").rglob("*.py")
    }
    for name in (
        "default.yaml",
        "system.md",
        "xmlite.md",
        "perception.md",
        "personality.md",
    ):
        package["templates/" + name] = (
            ROOT / "src/lunia/templates" / name
        ).read_bytes()
    package.update({"static/" + key: value for key, value in assets.items()})
    sdist = wheel.with_name(wheel.name.split("-py3")[0] + ".tar.gz")
    with zipfile.ZipFile(wheel) as whl, tarfile.open(sdist) as src:
        files = {f.filename: whl.read(f) for f in whl.infolist() if not f.is_dir()}
        members = {}
        for member in src:
            if member.isdir():
                continue
            assert member.isfile()
            stream = src.extractfile(member)
            assert stream
            members[member.name.split("/", 1)[1]] = stream.read()
        for name, content in package.items():
            assert (
                files.pop("lunia/" + name)
                == members.pop("src/lunia/" + name)
                == content
            ), name
        metadata = next(
            n.split("/")[0] for n in files if n.endswith(".dist-info/METADATA")
        )
        for name in ("LICENSE", "NOTICE", "WEBUI-LICENSES.md"):
            assert (
                files.pop(metadata + "/licenses/" + name)
                == members.pop(name)
                == (ROOT / name).read_bytes()
            )
        assert set(files) == {
            metadata + "/" + n
            for n in ("METADATA", "WHEEL", "RECORD", "entry_points.txt")
        }
        assert set(members) <= {
            "README.md",
            "PKG-INFO",
            "build_backend.py",
            "pyproject.toml",
            "pyproject.toml.orig",
        }
        assert b"lunia.cli:main" in files[metadata + "/entry_points.txt"]
        print(
            "Archives verified:",
            wheel.stat().st_size,
            sdist.stat().st_size,
            len(assets),
            "assets",
        )
    return assets


def verify(root: Path, wheel: Path, assets: dict[str, bytes]):
    directories = [root / name for name in ("a", "b", "profile", "bin")]
    for directory in directories:
        directory.mkdir()
    a, b, profile, bin_dir = directories
    uv = shutil.which("uv")
    assert uv
    env = dict(
        os.environ, UV_TOOL_DIR=str(root / "tools"), UV_TOOL_BIN_DIR=str(bin_dir)
    )

    def install():
        subprocess.run(
            [
                uv,
                "tool",
                "install",
                "--no-config",
                "--python",
                "3.14",
                "--force",
                str(wheel),
            ],
            cwd=b,
            env=env,
            check=True,
        )

    install()
    exe = bin_dir / ("lunia.exe" if os.name == "nt" else "lunia")
    run_env = {
        key: os.environ[key]
        for key in (
            "SystemRoot",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "WINDIR",
            "COMSPEC",
            "LANG",
        )
        if key in os.environ
    }
    run_env.update(
        HOME=str(profile),
        USERPROFILE=str(profile),
        PATH=str(bin_dir),
        PYTHONUTF8="1",
        NO_PROXY="127.0.0.1",
    )
    assert not shutil.which("node", path=str(bin_dir))
    home = profile / ".lunia"
    (a / "config.yaml").write_text("invalid: [")
    (a / "data/web").mkdir(parents=True)
    (a / "data/web/admin.sqlite3").write_bytes(b"invalid")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"

    @contextmanager
    def server(cwd, opts, environment):
        output = root / "terminal.txt"
        with output.open("wb") as stream:
            proc = subprocess.Popen(
                [str(exe), "--no-browser", *opts],
                cwd=cwd,
                env=environment,
                stdout=stream,
                stderr=subprocess.STDOUT,
            )
            try:
                for _ in range(250):
                    if proc.poll() is not None:
                        raise RuntimeError("Server exited before readiness")
                    try:
                        if client.get("system/health").is_success:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.08)
                else:
                    raise TimeoutError("Server startup timeout")
                yield output.read_text(encoding="utf8")
            finally:
                if proc.poll() is None:
                    if os.name == "nt":
                        # Windows 控制台入口可能是等待 Python 子进程的启动器。
                        subprocess.run(
                            [
                                Path(os.environ["SystemRoot"])
                                / "System32/taskkill.exe",
                                "/PID",
                                str(proc.pid),
                                "/T",
                                "/F",
                            ],
                            check=True,
                            stdout=subprocess.DEVNULL,
                        )
                    else:
                        proc.terminate()
                proc.wait(timeout=10)
                for _ in range(100):
                    with socket.socket() as test:
                        test.settimeout(0.1)
                        if test.connect_ex(("127.0.0.1", port)) != 0:
                            break
                    time.sleep(0.05)
                else:
                    raise AssertionError("Test service survived its launcher")

    def wait_for(status):
        for _ in range(160):
            state = client.get("runtime/status").raise_for_status().json()
            if state["status"] == status:
                return
            time.sleep(0.1)
        raise TimeoutError(status)

    with httpx.Client(
        base_url=url + "/api/v1/", headers={"Origin": url}, trust_env=False
    ) as client:
        with server(a, ["--port", str(port)], run_env) as terminal:
            password = next(
                line.split("：")[-1]
                for line in terminal.splitlines()
                if "仅显示一次" in line
            )
            for path, content in assets.items():
                assert (
                    client.get(url + "/" + path).raise_for_status().content == content
                )
            assert client.get(url + "/studio/editor").content == assets["index.html"]
            assert client.get(url + "/api/v1/missing").status_code == 404
            client.post(
                "auth/login", json={"password": password, "remember": True}
            ).raise_for_status()
            assert client.get("config").raise_for_status().json()["config"]["actor"]
        assert (a / "data/web/admin.sqlite3").read_bytes() == b"invalid"
        assert not (b / "data").exists()
        config = yaml.safe_load(
            (ROOT / "src/lunia/templates/default.yaml").read_bytes()
        )
        config["napcat"].update(url=f"ws://127.0.0.1:{port}", token_env="LOCAL_TOKEN")
        config["llm"]["providers"] = {
            "local": {"base_url": url, "api_key_env": "LOCAL_KEY"}
        }
        config["llm"]["models"] = {"chat": {"provider": "local", "model_id": "offline"}}
        config["actor"].update(id="offline", chat_model="chat")
        run_env.update(LOCAL_KEY="test-local-key", LOCAL_TOKEN="test-local-token")
        (home / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf8")
        (home / "data/web/server.toml").write_text(f"port = {port}")
        (home / "data/prompts/system.md").write_text("custom")
        with server(b, [], run_env) as terminal:
            assert "仅显示一次" not in terminal
            assert client.get("auth/session").json()["authenticated"]
            client.post("runtime/start").raise_for_status()
            wait_for("running")
            client.post("runtime/stop").raise_for_status()
            wait_for("stopped")
        assert (home / "data/actors/offline/history.db").exists()
        assert (home / "data/actors/offline/resources/resources.db").exists()
        assert (home / "logs/lunia.log").exists()
        before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
        install()
        assert all(p.read_bytes() == content for p, content in before.items())
        alternate = root / "env-home"
        explicit = root / "cli-home"
        alt_env = dict(run_env, LUNIA_HOME=str(alternate))
        with server(a, ["--port", str(port), "--home", str(explicit)], alt_env):
            assert (
                explicit / "data/web/admin.sqlite3"
            ).exists() and not alternate.exists()
            assert not client.get("auth/session").json()["authenticated"]
        subprocess.run(
            [str(exe), "reset-password"],
            env=alt_env,
            cwd=b,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        assert (alternate / "data/web/admin.sqlite3").exists()
        with server(b, ["--port", str(port)], alt_env) as terminal:
            assert "仅显示一次" not in terminal
        with server(a, [], run_env) as terminal:
            assert "仅显示一次" not in terminal
            assert client.get("auth/session").json()["authenticated"]
            assert (
                client.get("prompts").json()["prompts"]["system"]["content"] == "custom"
            )
        assert not (b / "data").exists()
        print(
            "Installed CLI, SPA, session, cwd, Home, worker, persistence and reinstall verified"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("wheel", type=Path)
    path = parser.parse_args().wheel.resolve()
    assets = inspect_archives(path)
    with tempfile.TemporaryDirectory(prefix="lunia-install-") as folder:
        verify(Path(folder), path, assets)
