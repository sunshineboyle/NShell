"""版本管理与 GitHub Releases 自动更新引擎全链路测试。"""

from __future__ import annotations

import hashlib
import http.server
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.updater import (
    ReleaseInfo,
    _select_release_asset,
    check_for_updates,
    download_release_asset,
    parse_sha256_manifest,
)
from app.core.version import compare_versions, normalize_repo_slug


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class UpdaterTestCase(unittest.TestCase):
    def test_version_compare_and_repo_slug(self) -> None:
        self.assertEqual(compare_versions("1.0.0", "v1.0.0"), 0)
        self.assertEqual(compare_versions("v1.0.1", "1.0.0"), 1)
        self.assertEqual(compare_versions("1.2.0", "1.10.0"), -1)
        self.assertEqual(compare_versions("2.0.0", "1.9.9"), 1)

        self.assertEqual(normalize_repo_slug("alice/NShell"), "alice/NShell")
        self.assertEqual(normalize_repo_slug("https://github.com/alice/NShell.git"), "alice/NShell")
        self.assertEqual(normalize_repo_slug("git@github.com:alice/NShell.git"), "alice/NShell")
        self.assertEqual(normalize_repo_slug("invalid repo"), "")

    def test_asset_selection_msi_vs_portable(self) -> None:
        assets = [
            {"name": "NShell-v1.1.0-win64.exe", "browser_download_url": "https://example.test/exe", "size": 48000000},
            {"name": "NShell-v1.1.0-win64.msi", "browser_download_url": "https://example.test/msi", "size": 50000000},
            {"name": "NShell-Web-v1.1.0-win64.exe", "browser_download_url": "https://example.test/web", "size": 16000000},
            {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.test/sha", "size": 256},
        ]
        name_m, url_m, _, kind_m, sha_m = _select_release_asset(assets, prefer_msi=True)
        self.assertEqual(name_m, "NShell-v1.1.0-win64.msi")
        self.assertEqual(kind_m, "msi")
        self.assertEqual(sha_m, "https://example.test/sha")

        name_e, url_e, _, kind_e, sha_e = _select_release_asset(assets, prefer_msi=False)
        self.assertEqual(name_e, "NShell-v1.1.0-win64.exe")
        self.assertEqual(kind_e, "exe")
        self.assertEqual(sha_e, "https://example.test/sha")

    def test_check_for_updates_mocked_github_api(self) -> None:
        payload = {
            "tag_name": "v1.2.0",
            "name": "NShell v1.2.0",
            "body": "新增自动更新与 MSI 支持",
            "html_url": "https://github.com/demo/NShell/releases/tag/v1.2.0",
            "published_at": "2026-12-31T10:00:00Z",
            "draft": False,
            "prerelease": False,
            "assets": [
                {"name": "NShell-v1.2.0-win64.exe", "browser_download_url": "https://github.com/demo/NShell/releases/download/v1.2.0/NShell-v1.2.0-win64.exe", "size": 1024},
                {"name": "NShell-v1.2.0-win64.msi", "browser_download_url": "https://github.com/demo/NShell/releases/download/v1.2.0/NShell-v1.2.0-win64.msi", "size": 2048},
            ],
        }

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(payload).encode("utf-8")

        with mock.patch("app.core.updater._urlopen", return_value=_FakeResp()):
            newer = check_for_updates("demo/NShell", current_version="1.0.0", prefer_msi=True)
            self.assertIsNotNone(newer)
            self.assertEqual(newer.version, "1.2.0")
            self.assertEqual(newer.asset_kind, "msi")

            same = check_for_updates("demo/NShell", current_version="1.2.0", prefer_msi=False)
            self.assertIsNone(same)

    def test_download_and_sha256_verification(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            serve_dir = Path(td) / "serve"
            out_dir = Path(td) / "out"
            serve_dir.mkdir()
            payload_bytes = b"NShell release binary test payload" * 1024
            (serve_dir / "NShell-v1.1.0-win64.exe").write_bytes(payload_bytes)
            good_hash = hashlib.sha256(payload_bytes).hexdigest()
            (serve_dir / "SHA256SUMS.txt").write_text(f"{good_hash}  NShell-v1.1.0-win64.exe\n", encoding="utf-8")
            (serve_dir / "BAD_SHA256SUMS.txt").write_text(f"{'0' * 64}  NShell-v1.1.0-win64.exe\n", encoding="utf-8")

            self.assertEqual(parse_sha256_manifest(f"{good_hash}  NShell-v1.1.0-win64.exe", "NShell-v1.1.0-win64.exe"), good_hash)

            handler = lambda *a, **kw: _QuietHandler(*a, directory=str(serve_dir), **kw)
            httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                base_url = f"http://127.0.0.1:{port}"
                info_ok = ReleaseInfo(
                    version="1.1.0",
                    tag_name="v1.1.0",
                    title="NShell v1.1.0",
                    notes="测试发布",
                    html_url=base_url,
                    published_at="2026-12-31",
                    asset_name="NShell-v1.1.0-win64.exe",
                    asset_url=f"{base_url}/NShell-v1.1.0-win64.exe",
                    asset_size=len(payload_bytes),
                    asset_kind="exe",
                    sha256_url=f"{base_url}/SHA256SUMS.txt",
                )
                downloaded = download_release_asset(info_ok, dest_dir=out_dir)
                self.assertTrue(downloaded.exists())
                self.assertEqual(downloaded.read_bytes(), payload_bytes)

                # 验证篡改哈希被拦截并清理文件
                info_bad = ReleaseInfo(**{**info_ok.__dict__, "sha256_url": f"{base_url}/BAD_SHA256SUMS.txt"})
                with self.assertRaises(RuntimeError):
                    download_release_asset(info_bad, dest_dir=out_dir / "bad")
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
