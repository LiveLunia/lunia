"""构建 Lunia Windows x64 Portable 便携发行包。

基于 Python 3.14 官方 Windows x64 嵌入式发行版，从已构建 wheel 与 uv.lock 锁定的
生产依赖重新装配独立 runtime/，不复制开发 .venv，不捆绑 NapCat。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import urllib.request
import zipfile
from email.parser import BytesHeaderParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PYTHON_VERSION = "3.14.11"
DEFAULT_EMBED_SHA256 = (
    "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
)
DEFAULT_EMBED_URL = (
    "https://www.python.org/ftp/python/"
    f"{DEFAULT_PYTHON_VERSION}/python-{DEFAULT_PYTHON_VERSION}-embed-amd64.zip"
)

# 随包分发需要人工重点核查的强传染性许可关键字（避免误打包 GPL/AGPL 等依赖）。
DISALLOWED_LICENSE_PATTERNS = (
    re.compile(r"\bAGPL\b", re.IGNORECASE),
    re.compile(r"\bGPL\b", re.IGNORECASE),
    re.compile(r"\bLGPL\b", re.IGNORECASE),
    re.compile(r"\bSSPL\b", re.IGNORECASE),
)

WEBUI_FONT_LICENSES = (
    "ChillRound-LICENSE.txt",
    "JetBrainsMono-LICENSE.txt",
    "Nunito-LICENSE.txt",
)

FORBIDDEN_PACKAGE_NAMES = {
    "pytest",
    "ruff",
    "uv-build",
    "uv_build",
    "types-pyyaml",
    "pluggy",
    "iniconfig",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))
    version = data["project"]["version"]
    if not isinstance(version, str) or not version.strip():
        raise RuntimeError("Invalid project.version in pyproject.toml")
    return version


def ensure_embed_zip(
    *,
    cache_dir: Path,
    explicit_zip: Path | None,
    embed_url: str,
    expected_sha256: str,
    python_version: str,
) -> Path:
    if explicit_zip is not None:
        zip_path = explicit_zip.resolve()
        if not zip_path.is_file():
            raise FileNotFoundError(f"Embedded Python archive not found: {zip_path}")
    else:
        cache_dir.mkdir(parents=True, exist_ok=True)
        zip_path = cache_dir / f"python-{python_version}-embed-amd64.zip"
        if not zip_path.is_file():
            tmp_path = zip_path.with_suffix(".zip.part")
            print(f"Downloading {embed_url} ...")
            urllib.request.urlretrieve(embed_url, tmp_path)
            tmp_path.replace(zip_path)

    actual = sha256_file(zip_path)
    if expected_sha256 and actual.lower() != expected_sha256.lower():
        raise RuntimeError(
            f"Embedded Python SHA256 mismatch for {zip_path}:\n"
            f"  expected: {expected_sha256}\n"
            f"  actual:   {actual}"
        )
    return zip_path


def extract_embed_runtime(
    embed_zip: Path, runtime_dir: Path, python_version: str
) -> None:
    runtime_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(embed_zip) as archive:
        for info in archive.infolist():
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError(f"Unsafe zip entry in embedded Python: {name}")
            archive.extract(info, runtime_dir)

    major, minor, *_ = python_version.split(".")
    pth_name = f"python{major}{minor}._pth"
    pth_path = runtime_dir / pth_name
    if not pth_path.is_file():
        raise RuntimeError(f"Expected {pth_name} inside embedded Python runtime")

    pth_content = f"python{major}{minor}.zip\n.\nLib/site-packages\n\nimport site\n"
    pth_path.write_text(pth_content, encoding="utf8", newline="\n")


def install_production_packages(
    wheel: Path, site_packages: Path, work_dir: Path
) -> None:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is required on PATH to build the Portable runtime")

    site_packages.mkdir(parents=True, exist_ok=True)
    requirements = work_dir / "prod-requirements.txt"
    subprocess.run(
        [
            uv,
            "export",
            "--quiet",
            "--frozen",
            "--no-dev",
            "--no-emit-project",
            "--no-hashes",
            "--no-annotate",
            "--output-file",
            str(requirements),
        ],
        cwd=ROOT,
        check=True,
    )

    install_base = [
        uv,
        "pip",
        "install",
        "--no-config",
        "--target",
        str(site_packages),
        "--python-version",
        "3.14",
        "--python-platform",
        "x86_64-pc-windows-msvc",
        "--only-binary",
        ":all:",
        "--no-deps",
    ]
    subprocess.run([*install_base, "-r", str(requirements)], cwd=ROOT, check=True)
    subprocess.run([*install_base, str(wheel.resolve())], cwd=ROOT, check=True)

    # 移除 pip --target 可能生成的 console script shim，避免硬编码构建机路径。
    for extra in ("bin", "Scripts"):
        extra_dir = site_packages / extra
        if extra_dir.exists():
            shutil.rmtree(extra_dir)

    # 清除编译期绝对路径的 .pyc 及构建机元数据（direct_url.json / uv_cache.json）。
    for cache_dir in list(site_packages.rglob("__pycache__")):
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir)
    for dist_info in site_packages.glob("*.dist-info"):
        removed: set[str] = set()
        for meta_name in ("direct_url.json", "uv_cache.json"):
            meta_file = dist_info / meta_name
            if meta_file.is_file():
                meta_file.unlink()
                removed.add(f"{dist_info.name}/{meta_name}")
        record_file = dist_info / "RECORD"
        if removed and record_file.is_file():
            kept = [
                line
                for line in record_file.read_text(encoding="utf8").splitlines()
                if line.split(",", 1)[0] not in removed
            ]
            record_file.write_text(
                "\n".join(kept) + "\n", encoding="utf8", newline="\n"
            )


def _extract_license_summary(headers) -> str:
    expr = headers.get("License-Expression")
    if expr and expr.strip():
        return expr.strip()
    classifiers = [
        value.split("License ::", 1)[1].strip()
        for value in headers.get_all("Classifier", [])
        if value.startswith("License ::")
    ]
    if classifiers:
        return "; ".join(dict.fromkeys(classifiers))
    raw_license = (headers.get("License") or "").strip()
    if raw_license and raw_license.upper() != "UNKNOWN":
        first_line = raw_license.splitlines()[0].strip()
        return first_line[:120]
    return ""


def _read_dist_license_files(dist_info: Path) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[Path] = set()
    candidates: list[Path] = []
    licenses_subdir = dist_info / "licenses"
    if licenses_subdir.is_dir():
        candidates.extend(sorted(p for p in licenses_subdir.rglob("*") if p.is_file()))
    for item in sorted(dist_info.iterdir()):
        if not item.is_file():
            continue
        upper = item.name.upper()
        if any(
            token in upper
            for token in ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")
        ):
            candidates.append(item)
    for file_path in candidates:
        resolved = file_path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        rel = file_path.relative_to(dist_info).as_posix()
        text = file_path.read_text(encoding="utf8", errors="replace").strip()
        if text:
            found.append((rel, text))
    return found


def collect_and_verify_python_licenses(
    site_packages: Path, *, expected_version: str
) -> str:
    dist_infos = sorted(
        p
        for p in site_packages.iterdir()
        if p.is_dir() and p.name.endswith(".dist-info")
    )
    if not dist_infos:
        raise RuntimeError("No installed packages found in runtime/Lib/site-packages")

    parser = BytesHeaderParser()
    entries: list[dict[str, object]] = []
    found_lunia = False

    for dist_info in dist_infos:
        meta_path = dist_info / "METADATA"
        if not meta_path.is_file():
            raise RuntimeError(f"Missing METADATA in {dist_info.name}")
        headers = parser.parsebytes(meta_path.read_bytes())
        name = (headers.get("Name") or dist_info.name).strip()
        ver = (headers.get("Version") or "").strip()
        normalized = name.lower().replace("_", "-")
        if normalized in FORBIDDEN_PACKAGE_NAMES:
            raise RuntimeError(f"Development dependency leaked into Portable: {name}")
        if normalized == "lunia":
            if ver != expected_version:
                raise RuntimeError(
                    f"Installed lunia version {ver!r} != expected {expected_version!r}"
                )
            found_lunia = True
            continue

        summary = _extract_license_summary(headers)
        files = _read_dist_license_files(dist_info)
        if not summary and not files:
            raise RuntimeError(f"Missing license metadata and text for {name} {ver}")

        check_text = summary + "\n" + "\n".join(text[:400] for _, text in files)
        for pattern in DISALLOWED_LICENSE_PATTERNS:
            if pattern.search(summary):
                raise RuntimeError(
                    f"Disallowed copyleft license detected in {name} {ver}: {summary}"
                )
        # 检查完整许可证首行，防止 summary 为空时漏检。
        if not summary and any(
            p.search(check_text) for p in DISALLOWED_LICENSE_PATTERNS
        ):
            raise RuntimeError(
                f"Disallowed copyleft license text detected in {name} {ver}"
            )

        urls = [
            value.strip()
            for value in headers.get_all("Project-URL", [])
            if value.strip()
        ]
        homepage = (headers.get("Home-page") or "").strip()
        if not homepage and urls:
            homepage = urls[0]

        entries.append(
            {
                "name": name,
                "version": ver,
                "summary": summary or "See bundled license text",
                "homepage": homepage,
                "files": files,
            }
        )

    if not found_lunia:
        raise RuntimeError("lunia package was not installed into Portable runtime")

    lines = [
        "# Third-Party Python Package Licenses",
        "",
        "This Portable distribution bundles the following third-party Python packages",
        "under `runtime/Lib/site-packages/`. Each package remains licensed under its",
        "respective open-source license.",
        "",
        "## Summary",
        "",
        "| Package | Version | License |",
        "| --- | --- | --- |",
    ]
    for item in entries:
        lines.append(f"| {item['name']} | {item['version']} | {item['summary']} |")
    lines.append("")

    for item in entries:
        lines.append(f"## {item['name']} - {item['version']}")
        lines.append("")
        lines.append(f"- License: {item['summary']}")
        if item["homepage"]:
            lines.append(f"- Project: {item['homepage']}")
        lines.append("")
        files = item["files"]
        assert isinstance(files, list)
        if files:
            for rel, text in files:
                lines.append(f"### {rel}")
                lines.append("")
                lines.append(text)
                lines.append("")
        else:
            lines.append(
                "License metadata declared in package METADATA (no separate license file shipped in upstream wheel)."
            )
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_launcher(version: str) -> str:
    # 保持纯 ASCII 批处理正文并切换 UTF-8 代码页，规避不同系统区域下的中文路径与编码解析问题。
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        "chcp 65001 >nul\r\n"
        f"title Lunia v{version} Portable\r\n"
        "\r\n"
        'set "APP_DIR=%~dp0"\r\n'
        'if "%APP_DIR:~-1%"=="\\" set "APP_DIR=%APP_DIR:~0,-1%"\r\n'
        'set "RUNTIME_DIR=%APP_DIR%\\runtime"\r\n'
        'set "PYTHON_EXE=%RUNTIME_DIR%\\python.exe"\r\n'
        'set "WORKSPACE_DIR=%APP_DIR%\\workspace"\r\n'
        "\r\n"
        'if not exist "%PYTHON_EXE%" goto :missing_python\r\n'
        "\r\n"
        'set "PYTHONHOME="\r\n'
        'set "PYTHONPATH="\r\n'
        'set "PYTHONUSERBASE="\r\n'
        'set "VIRTUAL_ENV="\r\n'
        'set "PYTHONUTF8=1"\r\n'
        'set "PYTHONIOENCODING=utf-8"\r\n'
        'set "LUNIA_HOME=%WORKSPACE_DIR%"\r\n'
        'set "PATH=%RUNTIME_DIR%;%PATH%"\r\n'
        "\r\n"
        '"%PYTHON_EXE%" -I -X utf8 -m lunia %*\r\n'
        'set "EXIT_CODE=%ERRORLEVEL%"\r\n'
        'if not "%EXIT_CODE%"=="0" goto :failed\r\n'
        "exit /b 0\r\n"
        "\r\n"
        ":missing_python\r\n"
        'echo [Lunia] Missing embedded Python runtime: "%PYTHON_EXE%"\r\n'
        "if not defined LUNIA_NO_PAUSE pause\r\n"
        "exit /b 1\r\n"
        "\r\n"
        ":failed\r\n"
        "echo.\r\n"
        "echo [Lunia] Exited with code %EXIT_CODE%. Please review the output above.\r\n"
        "if not defined LUNIA_NO_PAUSE pause\r\n"
        "exit /b %EXIT_CODE%\r\n"
    )


def render_portable_readme(version: str, python_version: str) -> str:
    return f"""Lunia v{version} Windows x64 便携版（Portable）
============================================================

一、快速开始
1. 将本压缩包完整解压到任意普通用户可写目录（例如 D:\\Apps\\Lunia\\）。
   支持目录整体移动、中文路径与含空格路径；请勿放在需要管理员权限的
   C:\\Program Files 等只读目录中。
2. 双击目录中的 Lunia.cmd 启动管理服务。
   - 终端窗口会保持打开，用于显示首次一次性管理密码与日志，请勿直接关闭。
   - 默认监听本机回环 http://127.0.0.1:8765/ 并自动打开默认浏览器。
3. 首次启动会自动在同级 workspace\\ 目录初始化数据文件，并在终端打印一次
   随机管理密码。进入 WebUI 登录后，先完成模型服务商、NapCat 与角色配置，
   再点击左下角状态卡片中的「启动」按钮拉起角色进程。
4. 停止运行：在终端窗口按一次 Ctrl+C 即可优雅停止运行中的角色与管理服务
   （收尾期间再次按 Ctrl+C 可强制退出）。

二、目录说明
- Lunia.cmd    主启动脚本（可双击运行，也可在终端传参）
- runtime\\     内置官方 Python {python_version} (Windows x64 嵌入式版)、
               Lunia 生产依赖与已编译离线 WebUI
- workspace\\   用户数据目录（首次启动自动初始化，保存 config.yaml、
               提示词、本地密钥、历史库、媒体资源与运行日志）
- licenses\\    Python、全部随包第三方 Python 依赖、WebUI 与字体许可声明
- LICENSE      Lunia Apache-2.0 许可证
- NOTICE       第三方资源与组件归属声明

三、常用命令（在便携版目录打开终端执行）
- 指定临时端口：         .\\Lunia.cmd --port 8766
- 仅启动不自动开浏览器： .\\Lunia.cmd --no-browser
- 重置管理密码：         .\\Lunia.cmd reset-password
- 纯命令行运行单角色：   .\\Lunia.cmd run

四、升级、迁移与卸载
- 目录迁移：先完全停止 Lunia，再将整个 Lunia-{version}-Windows-x64 目录
  移动到目标位置，重新双击 Lunia.cmd 即可保留全部配置与聊天历史。
- 升级新版：先停止旧版并备份 workspace\\，解压新版便携包后，将旧版
  workspace\\ 完整复制到新版根目录，再双击新版 Lunia.cmd。
- 卸载：先停止 Lunia，再删除整个便携版目录即可（如需保留个人数据，
  删除前请先备份 workspace\\）。

五、注意事项与边界
- 无需预装 Python、uv、Node.js 或 pnpm。
- 本便携版不捆绑 NapCat，也不提供自动更新功能；请另行准备并配置开启
  正向 WebSocket（Array 上报格式与非空 ASCII Token）的 NapCat 实例。
- workspace\\data\\private\\secrets.json 与 workspace\\data\\web\\admin.sqlite3
  含本地密钥与管理凭据，切勿分享或上传到公开仓库。
- 详细配置说明与版本变更请参见项目仓库文档：
  https://github.com/LiveLunia/lunia
""".replace("\n", "\r\n")


def render_portable_notice(base_notice: str, python_version: str) -> str:
    addendum = f"""

========================================================================
Windows Portable Distribution Notices
========================================================================

This Windows Portable archive additionally bundles:

1. CPython {python_version} (Official Windows x64 Embeddable Package)
   - Source: https://www.python.org/ftp/python/{python_version}/python-{python_version}-embed-amd64.zip
   - License: Python Software Foundation License Version 2 (PSF-2.0) and
     licenses of libraries bundled in the official CPython Windows build
     (including OpenSSL, SQLite, libffi, zlib-ng, zstd, xz, expat, bzip2,
     mpdecimal).
   - Full license text: licenses/PYTHON-LICENSE.txt

2. Third-Party Python Production Dependencies
   - Installed under runtime/Lib/site-packages/ from locked release versions.
   - Includes unmodified certifi (Mozilla Public License 2.0, source included
     under runtime/Lib/site-packages/certifi/, upstream repository
     https://github.com/certifi/python-certifi).
   - Complete package inventory and license texts:
     licenses/THIRD-PARTY-PYTHON-LICENSES.md

3. Bundled WebUI Dependencies and Offline Fonts
   - Complete notices: licenses/WEBUI-LICENSES.md and licenses/fonts/
"""
    return base_notice.rstrip() + addendum


def write_zip_deterministic(root_dir: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    base_parent = root_dir.parent
    fixed_time = (2026, 12, 22, 0, 0, 0)

    with zipfile.ZipFile(
        zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        # 显式写入空的 workspace/ 目录项，让用户解压后即见清晰结构。
        ws_info = zipfile.ZipInfo(f"{root_dir.name}/workspace/", date_time=fixed_time)
        ws_info.external_attr = 0o40755 << 16 | 0x10
        archive.writestr(ws_info, b"")

        for path in sorted(root_dir.rglob("*")):
            if path.is_dir():
                continue
            rel = path.relative_to(base_parent).as_posix()
            info = zipfile.ZipInfo(rel, date_time=fixed_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())


def build_portable(
    *,
    wheel: Path,
    output_dir: Path,
    python_version: str,
    embed_url: str,
    embed_sha256: str,
    embed_zip: Path | None,
    cache_dir: Path,
) -> Path:
    version = project_version()
    expected_wheel_prefix = f"lunia-{version}-"
    if not wheel.name.startswith(expected_wheel_prefix):
        raise RuntimeError(
            f"Wheel {wheel.name} does not match pyproject.toml version {version}"
        )

    embed_archive = ensure_embed_zip(
        cache_dir=cache_dir,
        explicit_zip=embed_zip,
        embed_url=embed_url,
        expected_sha256=embed_sha256,
        python_version=python_version,
    )

    folder_name = f"Lunia-{version}-Windows-x64"
    zip_path = output_dir.resolve() / f"{folder_name}-Portable.zip"

    with tempfile.TemporaryDirectory(prefix="lunia-portable-build-") as tmp:
        work_dir = Path(tmp)
        bundle_root = work_dir / folder_name
        runtime_dir = bundle_root / "runtime"
        site_packages = runtime_dir / "Lib" / "site-packages"
        licenses_dir = bundle_root / "licenses"
        fonts_license_dir = licenses_dir / "fonts"
        (bundle_root / "workspace").mkdir(parents=True)
        fonts_license_dir.mkdir(parents=True)

        extract_embed_runtime(embed_archive, runtime_dir, python_version)
        install_production_packages(wheel, site_packages, work_dir)

        # 校验已安装的 WebUI 静态资源与字体许可齐全。
        static_dir = site_packages / "lunia" / "static"
        if not (static_dir / "index.html").is_file():
            raise RuntimeError("Bundled WebUI index.html missing from installed wheel")
        for font_license in WEBUI_FONT_LICENSES:
            src_font_license = static_dir / "fonts" / font_license
            if not src_font_license.is_file():
                raise RuntimeError(f"Missing WebUI font license: {font_license}")
            shutil.copyfile(src_font_license, fonts_license_dir / font_license)

        # 收集并校验 Python 本体及所有第三方 Python 依赖许可。
        py_license = runtime_dir / "LICENSE.txt"
        if not py_license.is_file():
            raise RuntimeError(
                "Missing LICENSE.txt inside official Python embeddable zip"
            )
        shutil.copyfile(py_license, licenses_dir / "PYTHON-LICENSE.txt")
        shutil.copyfile(ROOT / "WEBUI-LICENSES.md", licenses_dir / "WEBUI-LICENSES.md")

        third_party_md = collect_and_verify_python_licenses(
            site_packages, expected_version=version
        )
        (licenses_dir / "THIRD-PARTY-PYTHON-LICENSES.md").write_text(
            third_party_md, encoding="utf8", newline="\n"
        )

        # 写入顶层文件：Lunia.cmd、LICENSE、NOTICE、README.txt。
        (bundle_root / "Lunia.cmd").write_bytes(
            render_launcher(version).encode("ascii")
        )
        shutil.copyfile(ROOT / "LICENSE", bundle_root / "LICENSE")
        base_notice = (ROOT / "NOTICE").read_text(encoding="utf8")
        (bundle_root / "NOTICE").write_text(
            render_portable_notice(base_notice, python_version),
            encoding="utf8",
            newline="\n",
        )
        (bundle_root / "README.txt").write_bytes(
            render_portable_readme(version, python_version).encode("utf8")
        )

        write_zip_deterministic(bundle_root, zip_path)

    return zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wheel",
        type=Path,
        required=True,
        help="Path to the built lunia-<version>-py3-none-any.whl",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "dist",
        help="Directory to write Lunia-<version>-Windows-x64-Portable.zip",
    )
    parser.add_argument(
        "--python-version",
        default=DEFAULT_PYTHON_VERSION,
        help=f"Official CPython 3.14 version (default: {DEFAULT_PYTHON_VERSION})",
    )
    parser.add_argument(
        "--embed-url",
        default=DEFAULT_EMBED_URL,
        help="Download URL for official Windows x64 embeddable zip",
    )
    parser.add_argument(
        "--embed-sha256",
        default=DEFAULT_EMBED_SHA256,
        help="Expected SHA256 of the official Windows x64 embeddable zip",
    )
    parser.add_argument(
        "--python-embed-zip",
        type=Path,
        help="Optional pre-downloaded python-3.14.x-embed-amd64.zip (still SHA256-verified)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()))
        / "lunia-build-cache",
        help="Cache directory for downloaded Python embeddable archive",
    )
    args = parser.parse_args()

    zip_path = build_portable(
        wheel=args.wheel,
        output_dir=args.output_dir,
        python_version=args.python_version,
        embed_url=args.embed_url,
        embed_sha256=args.embed_sha256,
        embed_zip=args.python_embed_zip,
        cache_dir=args.cache_dir,
    )
    size = zip_path.stat().st_size
    digest = sha256_file(zip_path)
    print(f"Built Portable archive: {zip_path}")
    print(f"Size:   {size} bytes")
    print(f"SHA256: {digest}")


if __name__ == "__main__":
    main()
