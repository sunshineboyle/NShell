"""NShell 统一版本号、发行仓库元数据与安装形态识别。"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Tuple

APP_NAME = "NShell"
APP_VERSION = "1.0.2"
DEFAULT_GITHUB_REPO = "sunshineboyle/NShell"  # 默认 GitHub 更新仓库，可由构建元数据或系统设置覆盖

# 尝试加载由 build_exe.py / GitHub Actions 自动生成的构建元数据
try:
    from app.core import _build_meta  # type: ignore

    if getattr(_build_meta, "APP_VERSION", ""):
        APP_VERSION = str(_build_meta.APP_VERSION).lstrip("vV")
    if getattr(_build_meta, "GITHUB_REPO", ""):
        DEFAULT_GITHUB_REPO = str(_build_meta.GITHUB_REPO).strip()
except Exception:
    pass


def normalize_repo_slug(raw: str) -> str:
    """将完整 GitHub URL 或 owner/repo 规范化为 owner/repo 字符串。"""
    val = (raw or "").strip()
    if not val:
        return ""
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", val, re.IGNORECASE)
    if m:
        return m.group(1).strip("/")
    val = val.strip("/")
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", val):
        return val
    return ""


def get_effective_github_repo(settings_repo: str = "") -> str:
    """按优先级返回生效的 GitHub 仓库：用户设置 > 环境变量 > 构建内置仓库。"""
    for cand in (settings_repo, os.environ.get("NSHELL_GITHUB_REPO", ""), DEFAULT_GITHUB_REPO):
        slug = normalize_repo_slug(cand)
        if slug:
            return slug
    return ""


def _dir_is_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".nshell_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def is_installed_mode() -> bool:
    """判断当前是否以标准安装版（MSI / Program Files）运行；便携版返回 False。"""
    if not getattr(sys, "frozen", False):
        return False
    exe_dir = Path(sys.executable).resolve().parent
    # MSI 安装包会在安装目录放置 .nshell_installed 标记文件
    if (exe_dir / ".nshell_installed").exists():
        return True
    low = str(exe_dir).lower()
    if "\\program files\\" in low or "\\program files (x86)\\" in low:
        return True
    if not _dir_is_writable(exe_dir):
        return True
    return False


def get_install_mode_label() -> str:
    if not getattr(sys, "frozen", False):
        return "源码开发模式"
    return "MSI 标准安装版" if is_installed_mode() else "绿色便携单文件版"


def parse_version_tuple(version_str: str) -> Tuple[int, ...]:
    """解析语义化版本号（如 'v1.2.3' -> (1, 2, 3)）。"""
    cleaned = (version_str or "").strip().lstrip("vV")
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts = []
    for seg in core.split("."):
        m = re.match(r"^\d+", seg.strip())
        parts.append(int(m.group(0)) if m else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def compare_versions(v1: str, v2: str) -> int:
    """比较两个版本号：v1 > v2 返回 1，相等返回 0，v1 < v2 返回 -1。"""
    t1 = parse_version_tuple(v1)
    t2 = parse_version_tuple(v2)
    n = max(len(t1), len(t2))
    p1 = t1 + (0,) * (n - len(t1))
    p2 = t2 + (0,) * (n - len(t2))
    if p1 > p2:
        return 1
    if p1 < p2:
        return -1
    return 0
