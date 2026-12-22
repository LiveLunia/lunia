"""程序资源与可写用户数据分别定位，不从工作目录发现配置。"""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
TEMPLATES = PACKAGE / "templates"


def web_assets() -> Path:
    bundled = PACKAGE / "static"
    if (
        PACKAGE.parent.name == "src"
        and (PACKAGE.parent.parent / "pyproject.toml").is_file()
        and not bundled.exists()
    ):
        return PACKAGE.parent.parent / "frontend/dist"
    return bundled


@dataclass(frozen=True, slots=True)
class Home:
    root: Path

    @classmethod
    def resolve(cls, explicit: Path | None = None) -> Home:
        value = explicit or os.environ.get("LUNIA_HOME") or "~/.lunia"
        return cls(Path(value).expanduser().resolve())

    @property
    def config(self) -> Path:
        return self.root / "config.yaml"

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def web(self) -> Path:
        return self.data / "web"

    @property
    def admin(self) -> Path:
        return self.web / "admin.sqlite3"

    @property
    def server(self) -> Path:
        return self.web / "server.toml"

    @property
    def secrets(self) -> Path:
        return self.data / "private/secrets.json"

    @property
    def prompts(self) -> Path:
        return self.data / "prompts"

    @property
    def actor_id(self) -> Path:
        return self.data / "actor.id"

    @property
    def actors(self) -> Path:
        return self.data / "actors"

    @property
    def lock(self) -> Path:
        return self.data / "runtime.lock"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def initialize(self) -> None:
        for directory in (
            self.root,
            self.data,
            self.web,
            self.secrets.parent,
            self.prompts,
            self.actors,
            self.logs,
        ):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            with self.server.open("x", encoding="utf8") as file:
                file.write("port = 8765\n")
        except FileExistsError:
            pass

    def port(self) -> int:
        with self.server.open("rb") as file:
            port = tomllib.load(file).get("port", 8765)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("port 必须是 1 至 65535 的整数")
        return port
