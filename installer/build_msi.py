"""WiX v4/v5 一键打包脚本：将发布程序/NShell.exe 封装为标准 Windows MSI 安装包。"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from installer.build_helpers import compute_sha256, resolve_build_repo, resolve_build_version


def main() -> int:
    wix_bin = shutil.which("wix")
    if not wix_bin:
        print("未检测到 WiX Toolset (wix CLI)。可运行 `dotnet tool install --global wix` 安装，或推送 Git Tag 由 GitHub Actions 自动生成 MSI。")
        return 1

    version = resolve_build_version()
    repo = resolve_build_repo(PROJECT_ROOT)
    project_url = f"https://github.com/{repo}" if repo else "https://github.com"

    exe_path = PROJECT_ROOT / "发布程序" / "NShell.exe"
    icon_path = PROJECT_ROOT / "assets" / "app_icon.ico"
    wxs_path = PROJECT_ROOT / "installer" / "nshell.wxs"
    if not exe_path.exists():
        print(f"未找到桌面可执行程序：{exe_path}，请先运行 build_exe.py。")
        return 1
    if not icon_path.exists():
        from app.ui.icon_factory import generate_ico_file

        generate_ico_file(icon_path)

    out_dir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else (PROJECT_ROOT / "发布程序")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_msi = out_dir / f"NShell-v{version}-win64.msi"

    with tempfile.TemporaryDirectory() as td:
        marker = Path(td) / ".nshell_installed"
        marker.write_text(f"installed_version={version}\n", encoding="utf-8")

        cmd = [
            wix_bin,
            "build",
            str(wxs_path),
            "-arch",
            "x64",
            "-d",
            f"ProductVersion={version}",
            "-d",
            f"SourceExe={exe_path}",
            "-d",
            f"IconPath={icon_path}",
            "-d",
            f"MarkerFile={marker}",
            "-d",
            f"ProjectUrl={project_url}",
            "-o",
            str(out_msi),
        ]
        print(f"开始构建标准 Windows MSI 安装包：{out_msi.name} ...")
        res = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
        if res.returncode != 0:
            print("MSI 构建失败，请查看上方 WiX 输出。")
            return res.returncode

    size_mb = out_msi.stat().st_size / (1024 * 1024)
    digest = compute_sha256(out_msi)
    print(f"MSI 构建成功：{out_msi}（体积：{size_mb:.2f} MB，SHA256：{digest}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
