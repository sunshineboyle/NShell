"""一键打包脚本：生成独立无黑框 Windows 桌面可执行程序（远程连接助手.exe）。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import PySide6
from app.ui.icon_factory import generate_ico_file
from installer.build_helpers import resolve_build_repo, resolve_build_version, write_build_meta, write_windows_version_file


def main() -> int:
    version = resolve_build_version()
    repo = resolve_build_repo(PROJECT_ROOT)
    write_build_meta(PROJECT_ROOT, version, repo)
    print(f"构建版本：v{version} | 自动更新仓库：{repo or '未预设（可于系统设置或 CI 中指定）'}")

    icon_path = PROJECT_ROOT / "assets" / "app_icon.ico"
    if not icon_path.exists():
        icon_path = generate_ico_file(icon_path)
    print(f"使用程序图标：{icon_path}")

    dist_dir = PROJECT_ROOT / "发布程序"
    build_dir = PROJECT_ROOT / "build"
    dist_dir.mkdir(parents=True, exist_ok=True)
    ver_file = write_windows_version_file(
        build_dir / "nshell_version_info.txt",
        version=version,
        file_desc="NShell 旗舰 SSH 与 SFTP 桌面客户端",
        internal_name="NShell",
        original_filename="NShell.exe",
    )

    # 排除未使用的重型图形扩展模块，显著减小单文件体积并提升启动速度
    excluded_modules = [
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtWebChannel",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DExtras",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQml",
        "PySide6.QtCharts",
        "PySide6.QtGraphs",
        "PySide6.QtDataVisualization",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtLocation",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtSql",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtSvg",
        "PySide6.QtTest",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtNetwork",
        "PySide6.QtOpenGL",
        "PySide6.QtOpenGLWidgets",
        "PySide6.QtPrintSupport",
        "PySide6.QtDBus",
        "PySide6.QtXml",
        "PIL",
        "tkinter",
        "unittest",
        "pydoc",
        "doctest",
        "pdb",
    ]

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "NShell",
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
        "--collect-submodules",
        "paramiko",
        "--collect-submodules",
        "pyte",
        "--hidden-import",
        "cryptography.fernet",
        "--hidden-import",
        "bcrypt",
        "--hidden-import",
        "nacl",
    ]

    for mod in excluded_modules:
        cmd.extend(["--exclude-module", mod])

    # 打包离线内嵌现代字体（Inter + HarmonyOS Sans SC + JetBrains Mono），确保断网离线 100% 生效
    fonts_dir = PROJECT_ROOT / "assets" / "fonts"
    if fonts_dir.exists():
        for font_file in sorted(fonts_dir.glob("*.ttf")) + sorted(fonts_dir.glob("*.otf")):
            cmd.extend(["--add-data", f"{font_file};assets/fonts"])

    # 打包内置简体中文翻译文件，确保文本框右键等系统控件也是全中文（兼容 .venv 与 GitHub Actions）
    qt_trans_dir = Path(PySide6.__file__).resolve().parent / "translations"
    for qm_name in ("qtbase_zh_CN.qm", "qt_zh_CN.qm"):
        qm_file = qt_trans_dir / qm_name
        if qm_file.exists():
            cmd.extend(["--add-data", f"{qm_file};qt_translations"])

    cmd.append(str(PROJECT_ROOT / "app" / "main.py"))

    print("开始执行桌面可执行程序打包...")
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if res.returncode != 0:
        print("打包失败，请检查上方输出信息。")
        return res.returncode

    exe_path = dist_dir / "NShell.exe"
    if not exe_path.exists():
        print("未找到生成的可执行程序文件。")
        return 1

    size_mb = exe_path.stat().st_size / (1024 * 1024)
    print(f"打包成功！可执行程序位于：{exe_path}（体积：{size_mb:.2f} 兆字节）")

    # 清理临时中间目录
    if build_dir.exists():
        shutil.rmtree(build_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
