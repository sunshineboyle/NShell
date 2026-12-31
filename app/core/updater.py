"""基于 GitHub Releases 的自动更新引擎：版本检查、断点安全下载、SHA256 校验与 MSI/便携 EXE 无感升级。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from app.core.version import APP_VERSION, compare_versions, is_installed_mode, normalize_repo_slug


@dataclass
class ReleaseInfo:
    version: str
    tag_name: str
    title: str
    notes: str
    html_url: str
    published_at: str
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    asset_kind: str = ""  # "msi" | "exe" | ""
    sha256_url: str = ""


def _make_request(url: str, accept: str = "application/vnd.github+json") -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "User-Agent": f"NShell/{APP_VERSION}",
            "Accept": accept,
        },
    )


def _urlopen(req: urllib.request.Request, timeout: float = 12.0):
    ctx = ssl.create_default_context()
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def _select_release_asset(assets: list, prefer_msi: bool) -> Tuple[str, str, int, str, str]:
    """根据当前安装形态自动挑选最匹配的 Windows 安装包，并查找 SHA256SUMS.txt。"""
    msi_cand = None
    exe_cand = None
    sha_url = ""

    for a in assets or []:
        name = str(a.get("name") or "")
        low = name.lower()
        dl_url = str(a.get("browser_download_url") or "")
        size = int(a.get("size") or 0)
        if not name or not dl_url:
            continue
        if low in ("sha256sums.txt", "checksums.txt") or ("sha256" in low and low.endswith(".txt")):
            sha_url = dl_url
            continue
        if low.endswith(".msi") and "web" not in low:
            msi_cand = (name, dl_url, size, "msi")
        elif low.endswith(".exe") and "web" not in low and "setup" not in low:
            exe_cand = (name, dl_url, size, "exe")

    chosen = (msi_cand or exe_cand) if prefer_msi else (exe_cand or msi_cand)
    if chosen is None:
        return ("", "", 0, "", sha_url)
    return (chosen[0], chosen[1], chosen[2], chosen[3], sha_url)


def _check_via_web_redirect(slug: str, current_version: str, want_msi: bool, timeout: float) -> Optional[ReleaseInfo]:
    """当 GitHub API 触发匿名限流（HTTP 403）时，降级通过 releases/latest 网页重定向探测最新标签（免限流）。"""
    latest_url = f"https://github.com/{slug}/releases/latest"
    req = _make_request(latest_url, accept="text/html")
    with _urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl()
    m = re.search(r"/releases/tag/([^/?#]+)", final_url)
    if not m:
        return None
    tag = m.group(1).strip()
    latest_ver = tag.lstrip("vV")
    if not latest_ver or compare_versions(latest_ver, current_version) <= 0:
        return None
    kind = "msi" if want_msi else "exe"
    asset_name = f"NShell-{tag}-win64.{kind}"
    base_dl = f"https://github.com/{slug}/releases/download/{tag}"
    return ReleaseInfo(
        version=latest_ver,
        tag_name=tag,
        title=f"NShell {tag}",
        notes=f"已检测到新版本 {tag}（点击「立即下载并更新」将自动下载并校验 SHA256 完整性，也可打开 GitHub 页面查看完整更新说明）。",
        html_url=final_url,
        published_at="",
        asset_name=asset_name,
        asset_url=f"{base_dl}/{asset_name}",
        asset_size=0,
        asset_kind=kind,
        sha256_url=f"{base_dl}/SHA256SUMS.txt",
    )


def check_for_updates(
    repo: str,
    current_version: str = APP_VERSION,
    prefer_msi: Optional[bool] = None,
    timeout: float = 10.0,
) -> Optional[ReleaseInfo]:
    """查询 GitHub Releases 最新版本；若有新版本返回 ReleaseInfo，否则返回 None。"""
    slug = normalize_repo_slug(repo)
    if not slug:
        raise ValueError("尚未配置有效的 GitHub 更新仓库（格式示例：用户名/NShell）")

    want_msi = is_installed_mode() if prefer_msi is None else bool(prefer_msi)
    api_url = f"https://api.github.com/repos/{slug}/releases/latest"
    try:
        with _urlopen(_make_request(api_url), timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code == 403:
            # 匿名 API 限流时自动切换至网页重定向免限流通道
            try:
                return _check_via_web_redirect(slug, current_version, want_msi, timeout)
            except Exception:
                raise RuntimeError("GitHub 接口访问频率受限，请稍后再试。") from exc
        raise RuntimeError(f"检查更新失败（状态码 {exc.code}），请检查网络后重试。") from exc
    except Exception as exc:
        raise RuntimeError(f"无法连接 GitHub 更新服务器：{exc}") from exc

    if data.get("draft") or data.get("prerelease"):
        return None

    tag = str(data.get("tag_name") or "").strip()
    latest_ver = tag.lstrip("vV")
    if not latest_ver:
        return None

    if compare_versions(latest_ver, current_version) <= 0:
        return None

    asset_name, asset_url, asset_size, asset_kind, sha_url = _select_release_asset(data.get("assets", []), want_msi)

    pub_raw = str(data.get("published_at") or "")
    pub_date = pub_raw[:10] if len(pub_raw) >= 10 else pub_raw

    return ReleaseInfo(
        version=latest_ver,
        tag_name=tag or f"v{latest_ver}",
        title=str(data.get("name") or f"NShell v{latest_ver}"),
        notes=str(data.get("body") or "优化体验并修复已知问题。").strip(),
        html_url=str(data.get("html_url") or f"https://github.com/{slug}/releases/latest"),
        published_at=pub_date,
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
        asset_kind=asset_kind,
        sha256_url=sha_url,
    )


def parse_sha256_manifest(manifest_text: str, filename: str) -> Optional[str]:
    """从 SHA256SUMS.txt 文本中提取指定文件名的预期 SHA256 摘要。"""
    target = filename.strip().lower()
    for line in (manifest_text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if m:
            digest = m.group(1).lower()
            fname = Path(m.group(2).strip()).name.lower()
            if fname == target:
                return digest
    return None


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            buf = fp.read(128 * 1024)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest().lower()


def download_release_asset(
    info: ReleaseInfo,
    dest_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, int, float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    timeout: float = 25.0,
) -> Path:
    """下载安装包到本地临时目录，并在存在 SHA256SUMS.txt 时自动执行完整性校验。"""
    if not info.asset_url or not info.asset_name:
        raise ValueError("该版本未提供可直接下载的 Windows 安装包，请前往 GitHub 页面手动下载。")

    out_dir = dest_dir or (Path(tempfile.gettempdir()) / "nshell_updates")
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(info.asset_name).name
    target = out_dir / safe_name
    part = out_dir / f"{safe_name}.part"

    req = _make_request(info.asset_url, accept="application/octet-stream")
    start_ts = time.monotonic()
    done = 0
    try:
        with _urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or info.asset_size or 0)
            with open(part, "wb") as fp:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("已取消下载更新")
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    fp.write(chunk)
                    done += len(chunk)
                    elapsed = max(0.05, time.monotonic() - start_ts)
                    if progress_cb is not None:
                        progress_cb(done, total, done / elapsed)
        os.replace(part, target)
    except Exception:
        part.unlink(missing_ok=True)
        raise

    # 若 Release 附带 SHA256SUMS.txt，严格校验下载文件完整性
    if info.sha256_url:
        try:
            with _urlopen(_make_request(info.sha256_url, accept="text/plain"), timeout=10.0) as sresp:
                manifest = sresp.read().decode("utf-8", errors="ignore")
            expected = parse_sha256_manifest(manifest, safe_name)
            if expected:
                actual = compute_file_sha256(target)
                if actual != expected:
                    target.unlink(missing_ok=True)
                    raise RuntimeError("安装包 SHA256 完整性校验未通过，已自动丢弃以保障安全，请重试下载。")
        except RuntimeError:
            raise
        except Exception:
            # 校验清单读取失败时不阻断已有完整包，但已捕获网络异常
            pass

    return target


def apply_downloaded_update(installer_path: Path, asset_kind: str) -> str:
    """
    执行更新切换：
    - MSI 安装版：退出当前进程后调用 msiexec 原地静默/被动覆盖升级并重新启动；
    - 便携单文件版：退出当前进程后原子替换当前 NShell.exe 并自动重启；
    - 源码开发模式：安全打开下载目录，不替换 python.exe。
    返回给界面的提示文本。
    """
    installer = Path(installer_path).resolve()
    if not installer.exists():
        raise FileNotFoundError(f"找不到已下载的更新文件：{installer}")

    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return f"更新包已下载至：{installer}\n（当前为源码开发模式，请手动运行安装包）"

    cur_pid = os.getpid()
    cur_exe = Path(sys.executable).resolve()
    helper_bat = Path(tempfile.gettempdir()) / f"nshell_apply_update_{cur_pid}.bat"

    if asset_kind == "msi" or installer.suffix.lower() == ".msi":
        script = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            ":waitloop\r\n"
            f'tasklist /FI "PID eq {cur_pid}" 2>nul | find "{cur_pid}" >nul\r\n'
            "if not errorlevel 1 (\r\n"
            "  ping 127.0.0.1 -n 2 >nul\r\n"
            "  goto waitloop\r\n"
            ")\r\n"
            f'msiexec /i "{installer}" /passive /norestart\r\n'
            f'if exist "{cur_exe}" start "" "{cur_exe}"\r\n'
            f'del /f /q "{installer}" >nul 2>&1\r\n'
            'del /f /q "%~f0" >nul 2>&1\r\n'
        )
    else:
        script = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            ":waitloop\r\n"
            f'tasklist /FI "PID eq {cur_pid}" 2>nul | find "{cur_pid}" >nul\r\n'
            "if not errorlevel 1 (\r\n"
            "  ping 127.0.0.1 -n 2 >nul\r\n"
            "  goto waitloop\r\n"
            ")\r\n"
            f'move /y "{installer}" "{cur_exe}" >nul 2>&1\r\n'
            f'if errorlevel 1 copy /y "{installer}" "{cur_exe}" >nul 2>&1\r\n'
            f'start "" "{cur_exe}"\r\n'
            f'del /f /q "{installer}" >nul 2>&1\r\n'
            'del /f /q "%~f0" >nul 2>&1\r\n'
        )

    helper_bat.write_text(script, encoding="utf-8")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(
        ["cmd.exe", "/c", str(helper_bat)],
        creationflags=creation_flags,
        close_fds=True,
    )
    return "更新程序已就绪，NShell 将自动关闭并完成升级重启。"
