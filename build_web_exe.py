"""一键打包脚本：生成纯离线免 Python 单文件服务端程序（NShell-Web.exe）。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


from installer.build_helpers import resolve_build_repo, resolve_build_version, write_build_meta, write_windows_version_file


def main() -> int:
    version = resolve_build_version()
    repo = resolve_build_repo(PROJECT_ROOT)
    write_build_meta(PROJECT_ROOT, version, repo)
    print(f"构建 Web 版：v{version} | 更新仓库：{repo or '未预设'}")

    icon_path = PROJECT_ROOT / "assets" / "app_icon.ico"
    if not icon_path.exists():
        from app.ui.icon_factory import generate_ico_file
        generate_ico_file(icon_path)

    dist_dir = PROJECT_ROOT / "发布程序"
    build_dir = PROJECT_ROOT / "build_web"
    dist_dir.mkdir(parents=True, exist_ok=True)
    ver_file = write_windows_version_file(
        build_dir / "nshell_web_version_info.txt",
        version=version,
        file_desc="NShell 纯离线 Web SSH 与 SFTP 服务端",
        internal_name="NShell-Web",
        original_filename="NShell-Web.exe",
    )

    # 彻底排除 PySide6 / Qt / pyte 等桌面端重型库，让 Web 服务端极其小巧轻快
    excluded_modules = [
        "PySide6",
        "shiboken6",
        "PyQt5",
        "PyQt6",
        "pyte",
        "PIL",
        "tkinter",
        "unittest",
        "pydoc",
        "doctest",
        "pdb",
    ]

    hidden_imports = [
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "uvicorn.lifespan.off",
        "websockets",
        "websockets.legacy",
        "websockets.legacy.server",
        "multipart",
        "python_multipart",
        "cryptography.fernet",
        "bcrypt",
        "nacl",
    ]

    static_src = PROJECT_ROOT / "web" / "static"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        "NShell-Web",
        "--icon",
        str(icon_path),
        "--version-file",
        str(ver_file),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(build_dir),
        "--specpath",
        str(build_dir),
        "--add-data",
        f"{static_src};web/static",
        "--collect-submodules",
        "paramiko",
    ]

    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])
    for mod in excluded_modules:
        cmd.extend(["--exclude-module", mod])

    cmd.append(str(PROJECT_ROOT / "start_web.py"))

    print("开始打包纯离线免 Python 服务端 NShell-Web.exe ...")
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if res.returncode != 0:
        print("打包失败，请检查上方日志。")
        return res.returncode

    exe_path = dist_dir / "NShell-Web.exe"
    if not exe_path.exists():
        print("未找到生成的可执行程序文件。")
        return 1

    size_mb = exe_path.stat().st_size / (1024 * 1024)
    print(f"打包成功！纯离线 Web 服务端位于：{exe_path}（体积：{size_mb:.2f} MB）")

    if build_dir.exists():
        shutil.rmtree(build_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
