"""NShell 纯离线 Web 版启动入口（支持源码运行与打包为独立免 Python 服务端 NShell-Web.exe）。"""

from __future__ import annotations

import argparse
import ctypes
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn
from web.server import create_app


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _find_available_port(host: str, preferred: int) -> int:
    bind_host = "0.0.0.0" if host == "0.0.0.0" else "127.0.0.1"
    for port in range(preferred, min(65535, preferred + 40)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((bind_host, port))
                return port
            except OSError:
                continue
    return preferred


def main() -> int:
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetConsoleTitleW("NShell 网页版服务（纯离线）")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="NShell 纯离线 Web 版独立服务端")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1；局域网访问可传 0.0.0.0 或 --lan）")
    parser.add_argument("--lan", action="store_true", help="快捷开启局域网/内网监听（等效 --host 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765，占用时自动顺延）")
    parser.add_argument("--password", default=os.environ.get("NSHELL_WEB_PASSWORD", ""), help="可选访问口令（局域网部署建议设置）")
    parser.add_argument("--data-dir", default="", help="可选配置数据目录（默认使用同目录 配置数据）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args()

    host = "0.0.0.0" if args.lan else args.host
    port = _find_available_port(host, args.port)
    data_dir = Path(args.data_dir) if args.data_dir else None
    app = create_app(data_dir=data_dir, access_password=args.password)

    local_url = f"http://127.0.0.1:{port}"
    print("=" * 60)
    print("  NShell 纯离线网页版服务已启动（免 Python 独立运行）")
    print(f"  本机访问：{local_url}")
    if host == "0.0.0.0":
        print(f"  内网访问：http://{_get_lan_ip()}:{port}")
    else:
        print("  内网提示：如需局域网访问，可加参数 --lan --password 你的口令")
    print(f"  访问保护：{'已开启口令验证' if args.password else '本机免密直连'}")
    print(f"  配置目录：{app.state.store.data_dir}")
    print("  停止服务：直接关闭本窗口或按 Ctrl+C")
    print("=" * 60)

    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.9)
            webbrowser.open(local_url)
        threading.Thread(target=_open, daemon=True).start()

    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
