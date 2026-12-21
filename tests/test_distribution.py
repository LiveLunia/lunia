import runpy
from pathlib import Path

import pytest

backend = runpy.run_path(str(Path(__file__).resolve().parents[1] / "build_backend.py"))


def test_formal_build_requires_complete_assets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dist = tmp_path / "frontend/dist"
    dist.mkdir(parents=True)
    for hook in ("build_sdist", "build_wheel"):
        with pytest.raises(RuntimeError, match="pnpm build"):
            backend[hook](str(tmp_path))
    (dist / "index.html").write_text('<script src="/assets/missing.js"></script>')
    with pytest.raises(RuntimeError, match="Incomplete"):
        backend["build_wheel"](str(tmp_path))


def test_reject_private_file_in_dist(tmp_path):
    dist = tmp_path / "frontend/dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "fonts").mkdir()
    for font in ("ChillRound", "JetBrainsMono", "Nunito"):
        (dist / "fonts" / f"{font}-LICENSE.txt").touch()
    (dist / "assets/index.js").touch()
    (dist / "index.html").write_text('<script src="/assets/index.js"></script>')
    (dist / "assets/secrets.json").write_text("{}")
    with pytest.raises(ValueError, match="Unexpected"):
        backend["copy_ui"](dist, tmp_path / "package")
