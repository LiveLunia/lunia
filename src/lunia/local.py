"""Lunia Home 内的提示词副本和目标绑定密钥。"""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from lunia.paths import TEMPLATES, Home

PROMPTS = ("system", "personality", "perception", "xmlite")


def initialize_prompts(root: Path) -> None:
    directory = Home(root).prompts
    directory.mkdir(parents=True, exist_ok=True)
    for name in PROMPTS:
        path = directory / f"{name}.md"
        try:
            with path.open("xb") as f:
                f.write((TEMPLATES / path.name).read_bytes())
        except FileExistsError:
            continue


def restrict_access(path: Path) -> None:
    if os.name != "nt":
        path.chmod(0o600)
        return
    system = Path(os.environ["SystemRoot"]) / "System32"
    import csv
    import subprocess

    sid = next(
        csv.reader(
            [
                subprocess.check_output(
                    [system / "whoami.exe", "/user", "/fo", "csv", "/nh"]
                ).decode(errors="replace")
            ]
        )
    )[-1]
    subprocess.run(
        [system / "icacls.exe", str(path), "/inheritance:r", "/grant:r", f"*{sid}:F"],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def atomic(path: Path, text: str, *, private: bool = False) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        if private:
            restrict_access(temp)
        temp.write_bytes(text.encode())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def vault(root: Path) -> Path:
    return Home(root).secrets


def entries(root: Path) -> dict[str, dict[str, str]]:
    path = vault(root)
    return json.loads(path.read_bytes()) if path.exists() else {}


def key_for(provider: str | None) -> str:
    return "napcat" if provider is None else "llm:" + provider


def local_secret(root: Path, provider: str | None, target: str) -> str | None:
    entry = entries(root).get(key_for(provider))
    if entry and entry["target"] == target:
        return entry["value"]
    return None


def prompt(root: Path, actor: dict, name: str) -> str:
    key = name + "_prompt"
    if key in actor:
        return actor[key]
    if name in ("personality", "perception") and "system_prompt" in actor:
        return ""
    path = Home(root).prompts / f"{name}.md"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8-sig")


def revision(root: Path) -> str:
    digest = hashlib.sha256()
    for p in (
        Home(root).config,
        vault(root),
        *(Home(root).prompts / (name + ".md") for name in PROMPTS),
    ):
        digest.update(hashlib.sha256(p.read_bytes()).digest() if p.exists() else b"-")
    return digest.hexdigest()
