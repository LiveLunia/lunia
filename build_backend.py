"""PEP 517 正式构建在隔离副本中加入 WebUI，editable 仍由 uv_build 直接处理。"""

import re
from contextlib import chdir, contextmanager
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import uv_build

build_editable = uv_build.build_editable
prepare_metadata_for_build_editable = uv_build.prepare_metadata_for_build_editable
prepare_metadata_for_build_wheel = uv_build.prepare_metadata_for_build_wheel

PACKAGE = Path("src/lunia")
METADATA = (
    "pyproject.toml",
    "README.md",
    "LICENSE",
    "NOTICE",
    "WEBUI-LICENSES.md",
    "build_backend.py",
)


def copy_ui(source: Path, target: Path) -> None:
    index = source / "index.html"
    if not index.is_file():
        raise RuntimeError("Missing WebUI: run pnpm build in frontend/ before uv build")
    required = set(
        re.findall(r'(?:src|href)="/([^"]+)"', index.read_text(encoding="utf8"))
    )
    required.update(
        f"fonts/{name}-LICENSE.txt"
        for name in ("ChillRound", "JetBrainsMono", "Nunito")
    )
    if not any(p.endswith(".js") for p in required) or not all(
        (source / p).is_file() for p in required
    ):
        raise RuntimeError("Incomplete WebUI: rerun pnpm build in frontend/")
    for file in source.rglob("*"):
        name = file.relative_to(source)
        if file.is_symlink() or file.is_junction():
            raise ValueError(f"Linked WebUI asset: {name}")
        if file.is_dir():
            continue
        if file != index and not (
            name.parts[0] == "assets"
            and file.suffix in {".js", ".css", ".svg", ".png", ".webp", ".woff2"}
            or name.parts[0] == "fonts"
            and (file.suffix == ".woff2" or file.name.endswith("-LICENSE.txt"))
        ):
            raise ValueError(f"Unexpected WebUI file: {name}")
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        copyfile(file, target / name)


@contextmanager
def staged():
    with TemporaryDirectory(prefix="lunia-build-") as folder:
        root = Path(folder)
        source = (
            Path("frontend/dist") if Path("frontend").is_dir() else PACKAGE / "static"
        )
        copy_ui(source, root / PACKAGE / "static")
        for name in METADATA:
            copyfile(name, root / name)
        files = [
            *PACKAGE.rglob("*.py"),
            *(
                PACKAGE / "templates" / n
                for n in (
                    "default.yaml",
                    "system.md",
                    "personality.md",
                    "perception.md",
                    "xmlite.md",
                )
            ),
        ]
        for file in files:
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            copyfile(file, root / file)
        with chdir(root):
            yield


def build_sdist(sdist_directory, config_settings=None):
    output = str(Path(sdist_directory).resolve())
    with staged():
        return uv_build.build_sdist(output, config_settings)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    output = str(Path(wheel_directory).resolve())
    metadata = str(Path(metadata_directory).resolve()) if metadata_directory else None
    with staged():
        return uv_build.build_wheel(output, config_settings, metadata)
