"""构建辅助模块：自动解析版本号/GitHub 仓库、生成 _build_meta.py 与 Windows VSVersionInfo。"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Tuple

from app.core.version import APP_VERSION, DEFAULT_GITHUB_REPO, normalize_repo_slug, parse_version_tuple


def resolve_build_version() -> str:
    raw = os.environ.get("NSHELL_VERSION", "").strip().lstrip("vV")
    if raw:
        return raw
    return APP_VERSION


def resolve_build_repo(project_root: Path) -> str:
    env_repo = normalize_repo_slug(os.environ.get("NSHELL_GITHUB_REPO", ""))
    if env_repo:
        return env_repo
    try:
        out = subprocess.check_output(
            ["git", "remote", "get-url", "origin"],
            cwd=str(project_root),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        slug = normalize_repo_slug(out)
        if slug:
            return slug
    except Exception:
        pass
    return normalize_repo_slug(DEFAULT_GITHUB_REPO)


def write_build_meta(project_root: Path, version: str, repo: str) -> Path:
    meta_path = project_root / "app" / "core" / "_build_meta.py"
    meta_path.write_text(
        '"""由打包脚本自动生成的构建元数据（已加入 .gitignore）。"""\n\n'
        f'APP_VERSION = "{version}"\n'
        f'GITHUB_REPO = "{repo}"\n',
        encoding="utf-8",
    )
    return meta_path


def _version_quad(version: str) -> Tuple[int, int, int, int]:
    t = parse_version_tuple(version)
    return (t[0], t[1], t[2], 0)


def write_windows_version_file(
    out_path: Path,
    version: str,
    file_desc: str,
    internal_name: str,
    original_filename: str,
) -> Path:
    """生成 PyInstaller 可用的 Windows 版本信息资源文件（右键属性可见版本号）。"""
    q = _version_quad(version)
    ver_str = f"{q[0]}.{q[1]}.{q[2]}.{q[3]}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={q},
    prodvers={q},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '080404B0',
          [
            StringStruct('CompanyName', 'NShell'),
            StringStruct('FileDescription', '{file_desc}'),
            StringStruct('FileVersion', '{ver_str}'),
            StringStruct('InternalName', '{internal_name}'),
            StringStruct('LegalCopyright', 'Copyright (c) NShell Contributors'),
            StringStruct('OriginalFilename', '{original_filename}'),
            StringStruct('ProductName', 'NShell'),
            StringStruct('ProductVersion', '{version}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
    out_path.write_text(content, encoding="utf-8")
    return out_path


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            buf = fp.read(128 * 1024)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest().lower()
