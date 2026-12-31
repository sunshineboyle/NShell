"""NShell 纯离线 Web 版全链路自动化测试套件（离线审计 + 口令鉴权 + REST API + SFTP + WebSocket PTY）。"""

from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.local_ssh_server import LocalTestSSHServer
from web.server import STATIC_DIR, create_app


class NShellWebFullTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.remote_root = self.base / "remote_fs"
        self.data_dir = self.base / "web_cfg"
        self.remote_root.mkdir()
        (self.remote_root / "说明.txt").write_text("这是远程测试文本内容", encoding="utf-8")
        (self.remote_root / "子目录").mkdir()
        (self.remote_root / "子目录" / "数据.txt").write_text("子目录测试内容", encoding="utf-8")

        self.ssh_server = LocalTestSSHServer(self.remote_root, username="webops", password="webpassword")
        self.ssh_server.start()

    def tearDown(self) -> None:
        self.ssh_server.stop()
        self._tmp.cleanup()

    def test_pure_offline_static_assets_audit(self) -> None:
        """严格校验纯离线：所有前端资产零外部 CDN 链接，xterm 离线文件完整存在。"""
        for req in ("vendor/xterm.min.js", "vendor/xterm.css", "vendor/addon-fit.min.js", "vendor/addon-search.min.js"):
            p = STATIC_DIR / req
            self.assertTrue(p.exists() and p.stat().st_size > 1000, f"缺少离线资源：{p}")

        for asset in ("index.html", "style.css", "app.js"):
            txt = (STATIC_DIR / asset).read_text(encoding="utf-8")
            urls = re.findall(r"https?://[^\s'\"<>)]+", txt)
            self.assertEqual(urls, [], f"{asset} 包含外部联网链接，不符合纯离线要求：{urls}")

    def test_optional_password_guard(self) -> None:
        app = create_app(data_dir=self.data_dir / "auth_test", access_password="my-lan-secret")
        with TestClient(app) as client:
            r_stat = client.get("/api/auth/status")
            self.assertEqual(r_stat.status_code, 200)
            self.assertTrue(r_stat.json()["auth_required"])
            self.assertFalse(r_stat.json()["authenticated"])

            # 未登录拦截
            self.assertEqual(client.get("/api/bootstrap").status_code, 401)
            # 错误口令拒绝
            self.assertEqual(client.post("/api/auth/login", json={"password": "wrong"}).status_code, 403)
            # 正确口令放行
            r_ok = client.post("/api/auth/login", json={"password": "my-lan-secret"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(client.get("/api/bootstrap").status_code, 200)

    def test_full_web_ssh_sftp_websocket_workflow(self) -> None:
        app = create_app(data_dir=self.data_dir / "main_test", access_password="")
        with TestClient(app) as client:
            # 1. 首页与引导数据
            self.assertEqual(client.get("/").status_code, 200)
            boot = client.get("/api/bootstrap").json()
            self.assertGreaterEqual(len(boot["ui_themes"]), 6)
            self.assertGreaterEqual(len(boot["terminal_themes"]), 10)

            # 2. 新建主机（名称留空自动同步为服务器地址）+ 测试连通性
            created = client.post(
                "/api/connections",
                json={
                    "name": "",
                    "group": "网页测试组",
                    "host": "127.0.0.1",
                    "port": self.ssh_server.port,
                    "username": "webops",
                    "auth_type": "password",
                    "password": "webpassword",
                },
            ).json()
            self.assertEqual(created["name"], "127.0.0.1")
            self.assertTrue(created["has_password"])
            self.assertEqual(created["password"], "")  # 绝不明文下发密码

            r_test = client.post(
                "/api/connections/test",
                json={
                    "id": created["id"],
                    "host": "127.0.0.1",
                    "port": self.ssh_server.port,
                    "username": "webops",
                    "auth_type": "password",
                    "password": "",
                },
            )
            self.assertEqual(r_test.status_code, 200)

            # 3. 打开会话 + WebSocket 交互终端实测
            opened = client.post("/api/sessions/open", json={"profile_id": created["id"]}).json()
            sid = opened["session_id"]
            self.assertTrue(opened["connected"])

            with client.websocket_connect(f"/ws/terminal/{sid}/main") as ws:
                welcome = ws.receive_json()
                self.assertEqual(welcome["type"], "output")
                self.assertIn("欢迎登录远程测试主机", welcome["data"])

                ws.send_json({"type": "resize", "cols": 100, "rows": 30})
                ws.send_json({"type": "input", "data": "echo 网页版终端收发正常\r"})
                got = ""
                for _ in range(60):
                    msg = ws.receive_json()
                    if msg.get("type") == "output":
                        got += msg.get("data", "")
                        if "网页版终端收发正常" in got:
                            break
                self.assertIn("网页版终端收发正常", got)

            # 4. 实时体检条 + 安全护盾 + 多机并发巡检
            health = client.get(f"/api/sessions/{sid}/health").json()
            self.assertTrue(health["available"])
            self.assertEqual(health["disk_percent"], 40.0)

            chk = client.post("/api/safety/check", json={"command": "rm -rf /"}).json()
            self.assertTrue(chk["dangerous"])

            batch = client.post("/api/sessions/batch-exec", json={"session_ids": [sid], "command": "uptime"}).json()
            self.assertEqual(len(batch["results"]), 1)
            self.assertTrue(batch["results"][0]["ok"])

            # 5. SFTP 文件列表、嵌套目录上传、单文件下载、文件夹 ZIP 下载、在线编辑与权限修改
            ls_res = client.get(f"/api/sessions/{sid}/files?path=/").json()
            names = [e["name"] for e in ls_res["entries"]]
            self.assertIn("说明.txt", names)

            up_res = client.post(
                f"/api/sessions/{sid}/files/upload",
                data={"remote_dir": "/", "conflict_mode": "overwrite", "relative_paths": "上传目录/测试文件.txt"},
                files=[("files", ("测试文件.txt", "网页拖拽上传成功！".encode("utf-8"), "text/plain"))],
            )
            self.assertEqual(up_res.status_code, 200)
            self.assertEqual((self.remote_root / "上传目录" / "测试文件.txt").read_text(encoding="utf-8"), "网页拖拽上传成功！")

            dl_file = client.get(f"/api/sessions/{sid}/files/download?path=/说明.txt")
            self.assertEqual(dl_file.status_code, 200)
            self.assertIn("远程测试文本内容", dl_file.content.decode("utf-8"))

            dl_zip = client.get(f"/api/sessions/{sid}/files/download?path=/子目录")
            self.assertEqual(dl_zip.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(dl_zip.content)) as zf:
                self.assertTrue(any(n.endswith("数据.txt") for n in zf.namelist()))

            txt_r = client.get(f"/api/sessions/{sid}/files/text?path=/说明.txt").json()
            self.assertIn("远程测试文本内容", txt_r["content"])
            self.assertEqual(
                client.put(f"/api/sessions/{sid}/files/text", json={"path": "/说明.txt", "content": "在线保存的新内容", "encoding": "utf-8"}).status_code,
                200,
            )
            self.assertEqual((self.remote_root / "说明.txt").read_text(encoding="utf-8"), "在线保存的新内容")

            # 6. 加密备份导出 + SSH Config 导入 + 会话重连 + 关闭
            bundle = client.post("/api/backup/export", json={"passphrase": "backup-pwd-2026"}).json()
            self.assertEqual(bundle["format"], "nshell-encrypted-backup")

            imp_cfg = client.post(
                "/api/import/ssh-config",
                json={"use_local": False, "content": "Host web-jump\n  HostName 10.2.0.1\n  User ops\n"},
            ).json()
            self.assertEqual(imp_cfg["imported"], 1)

            reconn = client.post(f"/api/sessions/{sid}/reconnect")
            self.assertEqual(reconn.status_code, 200)

            self.assertEqual(client.delete(f"/api/sessions/{sid}").status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
