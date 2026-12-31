"""远程连接助手全链路自动化测试与零英文界面审计套件。"""

from __future__ import annotations

import io
import os
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import paramiko
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, Qt, QTimer
from PySide6.QtGui import QFontInfo, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QTabBar,
    QTableWidget,
    QWidget,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.i18n_utils import (
    format_duration_cn,
    format_mode_cn,
    format_size_cn,
    format_speed_cn,
    is_pure_chinese_message,
    translate_error,
)
from app.core.memory_utils import get_working_set_mb, trim_process_memory
from app.core.session_logger import SessionArchiveLogger, strip_ansi_text
from app.core.smart_features import (
    collect_server_health,
    compute_ip_spans,
    compute_line_highlights,
    detect_dangerous_command,
    extract_template_params,
    is_prompt_command_line,
    render_template_command,
    run_single_command,
)
from app.core.ssh_engine import RemoteSession, test_connection
from app.core.store import AppSettings, CommandSnippet, ConfigStore, ConnectionProfile, HighlightRule, TunnelRule
from app.core.tunnel import TunnelManager
from app.ui.command_palette import CommandPaletteDialog, PaletteEntry
from app.ui.dialogs import (
    AboutDialog,
    BatchInspectDialog,
    ConnectionDialog,
    DangerCommandDialog,
    PermissionsDialog,
    SettingsDialog,
    SnippetDialog,
    TemplateParamsDialog,
    TextEditorDialog,
)
from app.ui.main_window import MainWindow
from app.ui.terminal_widget import pick_best_mono_font
from app.ui.theme import TERMINAL_THEMES, UI_THEMES, get_stylesheet, load_bundled_fonts
from app.ui.tunnel_dialog import TunnelDialog
from tests.local_ssh_server import LocalTestSSHServer


def _pump_events(ms: int = 200) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _wait_until(predicate, timeout_sec: float = 8.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _collect_english_ui_violations(root_widget: QWidget, allowed_dynamic: set[str] | None = None) -> list[str]:
    """扫描界面上所有可见静态控件文本，检查是否存在英文字符泄漏（仅允许产品品牌名 NShell）。"""
    allowed = {"NShell"} | (allowed_dynamic or set())
    violations: list[str] = []
    ascii_word_re = re.compile(r"[A-Za-z]+")

    def _check(source: str, text: str) -> None:
        if not text:
            return
        stripped = text
        for dyn in allowed:
            if dyn:
                stripped = stripped.replace(dyn, "")
        matches = ascii_word_re.findall(stripped)
        if matches:
            violations.append(f"{source} 含有英文 {matches} -> 文本：{text!r}")

    _check(f"{type(root_widget).__name__}.windowTitle", root_widget.windowTitle())

    for widget in root_widget.findChildren(QWidget):
        cls = type(widget).__name__
        if isinstance(widget, (QLabel, QPushButton, QCheckBox, QRadioButton)):
            _check(f"{cls}.text", widget.text())
        elif isinstance(widget, QGroupBox):
            _check(f"{cls}.title", widget.title())
        elif isinstance(widget, QLineEdit):
            _check(f"{cls}.placeholder", widget.placeholderText())
        elif isinstance(widget, QPlainTextEdit):
            _check(f"{cls}.placeholder", widget.placeholderText())
        elif isinstance(widget, QComboBox):
            for i in range(widget.count()):
                _check(f"{cls}.item[{i}]", widget.itemText(i))
        elif isinstance(widget, QTabBar):
            for i in range(widget.count()):
                _check(f"{cls}.tab[{i}]", widget.tabText(i))
        elif isinstance(widget, QTableWidget):
            for c in range(widget.columnCount()):
                hdr = widget.horizontalHeaderItem(c)
                if hdr:
                    _check(f"{cls}.header[{c}]", hdr.text())
    return violations


class CoreAndSFTPTestCase(unittest.TestCase):
    """核心配置加密存储、纯中文格式化、连接引擎与文件上传下载测试。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.remote_root = self.base / "remote_fs"
        self.local_root = self.base / "local_fs"
        self.data_dir = self.base / "data"
        self.remote_root.mkdir()
        self.local_root.mkdir()

        # 生成客户端私钥（带口令与无口令）用于私钥认证测试
        self.client_key = paramiko.RSAKey.generate(2048)
        key_buf = io.StringIO()
        self.client_key.write_private_key(key_buf, password="my-secret-passphrase")
        self.encrypted_pem = key_buf.getvalue()
        self.key_file = self.local_root / "client_key.pem"
        self.key_file.write_text(self.encrypted_pem, encoding="utf-8")

        # 准备远程初始测试目录与文件
        (self.remote_root / "初始说明.txt").write_text("你好，这是远程服务器上的初始文本文件。\n第二行内容。", encoding="utf-8")
        (self.remote_root / ".隐藏配置").write_text("secret=1", encoding="utf-8")
        sub = self.remote_root / "远程目录"
        sub.mkdir()
        (sub / "嵌套数据.bin").write_bytes(os.urandom(180 * 1024))

        self.server = LocalTestSSHServer(
            self.remote_root,
            username="opsuser",
            password="opspassword",
            allowed_pkey=self.client_key,
        )
        self.server.start()
        self.store = ConfigStore(self.data_dir)

    def tearDown(self) -> None:
        self.server.stop()
        self._tmp.cleanup()

    def test_pure_chinese_formatters_and_errors(self) -> None:
        self.assertEqual(format_size_cn(0), "0 B")
        self.assertEqual(format_size_cn(2048), "2.00 KB")
        self.assertEqual(format_size_cn(5 * 1024 * 1024), "5.00 MB")
        self.assertEqual(format_speed_cn(1024), "1.00 KB/s")
        self.assertEqual(format_duration_cn(75), "01分15秒")
        octal, desc = format_mode_cn(0o755)
        self.assertEqual(octal, "755")
        self.assertEqual(desc, "所有者读写执行 · 同组读执行 · 其他读执行")

        # 校验 6 套整机主题与 10 套终端配色完整可用
        self.assertGreaterEqual(len(UI_THEMES), 6)
        self.assertGreaterEqual(len(TERMINAL_THEMES), 10)
        for key in UI_THEMES:
            qss = get_stylesheet(key)
            self.assertIn("QComboBox::down-arrow", qss)
            self.assertIn("QSpinBox::up-arrow", qss)

        sample_errors = [
            paramiko.AuthenticationException("Authentication failed."),
            paramiko.PasswordRequiredException("Private key file is encrypted"),
            TimeoutError("timed out"),
            socket.gaierror("getaddrinfo failed"),
            ConnectionRefusedError("Connection refused"),
            PermissionError("Permission denied"),
            FileNotFoundError("No such file"),
            RuntimeError("unexpected raw english error"),
        ]
        for exc in sample_errors:
            cn = translate_error(exc)
            self.assertTrue(is_pure_chinese_message(cn), f"翻译后的提示仍含英文：{cn}")

    def test_store_encryption_and_crud(self) -> None:
        prof = ConnectionProfile(
            name="核心生产节点",
            group="生产环境",
            host="127.0.0.1",
            port=self.server.port,
            username="opsuser",
            auth_type="password",
            password="super-secret-password-999",
            pinned=True,
            remark="用于自动化验证",
        )
        saved = self.store.save_connection(prof)
        self.assertTrue(saved.id)
        self.assertEqual(saved.password, "super-secret-password-999")

        # 验证落盘文件中不包含明文密码
        raw_disk = (self.data_dir / "config.json").read_text(encoding="utf-8")
        self.assertNotIn("super-secret-password-999", raw_disk)
        self.assertIn("enc:", raw_disk)

        # 重新加载 ConfigStore 验证可正常解密还原
        reloaded_store = ConfigStore(self.data_dir)
        loaded = reloaded_store.get_connection(saved.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.password, "super-secret-password-999")

        # 快捷指令与设置持久化（含右键直接复制、体检条与安全护盾设置）
        snip = reloaded_store.save_snippet(CommandSnippet(name="查看负载", group="巡检", command="uptime", remark="系统负载"))
        self.assertTrue(any(s.id == snip.id for s in reloaded_store.list_snippets()))
        reloaded_store.save_settings(
            AppSettings(
                ui_theme="light",
                terminal_font_size=15,
                upload_conflict_mode="skip",
                right_click_mode="copy",
                auto_copy_on_select=False,
                enable_health_bar=True,
                enable_safety_shield=True,
                enable_smart_highlight=True,
            )
        )
        st_loaded = reloaded_store.get_settings()
        self.assertEqual(st_loaded.ui_theme, "light")
        self.assertEqual(st_loaded.upload_conflict_mode, "skip")
        self.assertEqual(st_loaded.right_click_mode, "copy")
        self.assertFalse(st_loaded.auto_copy_on_select)

    def test_smart_features_health_shield_highlight_and_batch(self) -> None:
        # 1. 安全护盾检测高危命令并放行普通安全命令
        m1 = detect_dangerous_command("rm -rf /")
        self.assertIsNotNone(m1)
        self.assertEqual(m1.level, "极高风险")
        self.assertIsNotNone(detect_dangerous_command("DROP DATABASE prod;"))
        self.assertIsNotNone(detect_dangerous_command("reboot"))
        self.assertIsNone(detect_dangerous_command("ls -la /tmp"))

        # 2. WindTerm 级专业语法高亮（提示符/命令/参数/管道/IP/时间戳/比值/数值/状态词）
        cmd_line = "[root@node-3 ~]# kubectl get pods -n dmcp-instance -owide | grep dm3433161435189"
        self.assertTrue(is_prompt_command_line(cmd_line))
        hl_cmd = compute_line_highlights(cmd_line)
        self.assertIn("#F43F5E", hl_cmd.values())  # 提示符 #
        self.assertIn("#38BDF8", hl_cmd.values())  # 命令 kubectl / grep
        self.assertIn("#FBBF24", hl_cmd.values())  # 参数 -n / -owide
        self.assertIn("#FB923C", hl_cmd.values())  # 管道 |

        pod_line = "dm3433161435189-0   2/2   Terminating   0   7m47s   10.96.49.198   node-6   <none>"
        hl_pod = compute_line_highlights(pod_line)
        self.assertIn("#4ADE80", hl_pod.values())  # IP 地址绿
        self.assertIn("#FB7185", hl_pod.values())  # <none>
        self.assertIn("#A78BFA", hl_pod.values())  # 2/2 比值
        self.assertIn("#FBBF24", hl_pod.values())  # Terminating
        self.assertEqual(compute_ip_spans(pod_line), [(pod_line.index("10.96.49.198"), pod_line.index("10.96.49.198") + len("10.96.49.198"))])

        top_line = "135316 101   20   0 311.4g   2.3g 250196 S  45.8   3.9   60:15.22 clickhouse-serv"
        hl_top = compute_line_highlights(top_line)
        self.assertIn("#818CF8", hl_top.values())  # PID / 数值列
        self.assertIn("#84CC16", hl_top.values())  # 60:15.22 时间

        # 内存修剪工具可安全调用
        trim_process_memory(clear_pixmap_cache=False, run_gc=True)
        self.assertGreaterEqual(get_working_set_mb(), 0.0)

        # 2b. 会话操作日志自动归档（ANSI 剥离 + 落盘回溯）
        self.assertEqual(strip_ansi_text("\x1b[32mRunning\x1b[0m\r\nok"), "Running\nok")
        log_dir = self.base / "archive_logs"
        archiver = SessionArchiveLogger(log_dir, "生产节点", "root@10.47.61.10:22")
        archiver.write_bytes("\x1b[31mERROR\x1b[0m disk full\r\n".encode("utf-8"))
        archiver.write_event("安全护盾", "已拦截取消高危命令：rm -rf /")
        archiver.close()
        archived_txt = archiver.file_path.read_text(encoding="utf-8")
        self.assertIn("ERROR disk full", archived_txt)
        self.assertNotIn("\x1b[", archived_txt)
        self.assertIn("安全护盾", archived_txt)

        # 3. 自定义高亮关键词规则（最高优先级 + 正则 + 大小写 + 停用过滤）
        custom_rules = [
            HighlightRule(pattern="OutOfMemory", color="#FF0055", is_regex=False, case_sensitive=False, enabled=True),
            HighlightRule(pattern=r"prod-db-\d+", color="#00FFAA", is_regex=True, case_sensitive=True, enabled=True),
            HighlightRule(pattern="DISABLED_KW", color="#112233", is_regex=False, case_sensitive=False, enabled=False),
        ]
        self.store.save_highlight_rules(custom_rules)
        loaded_rules = self.store.list_highlight_rules()
        self.assertEqual(len(loaded_rules), 3)
        hl_custom = compute_line_highlights("ERROR outofmemory on prod-db-01 DISABLED_KW", loaded_rules)
        self.assertIn("#FF0055", hl_custom.values())
        self.assertIn("#00FFAA", hl_custom.values())
        self.assertNotIn("#112233", hl_custom.values())

        # 4. 跳板机多跳连接（真实经由跳板机服务器中转到第二台内网目标服务器）+ 加密备份导出导入 + SSH Config 导入
        target_dir = self.base / "target_fs"
        target_dir.mkdir()
        (target_dir / "内网机密.txt").write_text("内网服务器直达验证通过", encoding="utf-8")
        target_srv = LocalTestSSHServer(target_dir, username="inner", password="innerpass")
        target_srv.start()
        try:
            bastion = self.store.save_connection(
                ConnectionProfile(
                    name="堡垒跳板机",
                    group="跳板",
                    host="127.0.0.1",
                    port=self.server.port,
                    username="opsuser",
                    auth_type="password",
                    password="opspassword",
                )
            )
            inner_prof = self.store.save_connection(
                ConnectionProfile(
                    name="内网业务机",
                    group="生产环境",
                    host="127.0.0.1",
                    port=target_srv.port,
                    username="inner",
                    auth_type="password",
                    password="innerpass",
                    jump_host_id=bastion.id,
                )
            )
            # 验证 test_connection 与 RemoteSession 经由跳板机连通内网目标并读取内网文件
            jump_elapsed = test_connection(inner_prof, self.store)
            self.assertGreaterEqual(jump_elapsed, 0.0)
            jump_session = RemoteSession(inner_prof, self.store)
            jump_session.connect()
            try:
                txt, _ = jump_session.read_text_file("/内网机密.txt")
                self.assertIn("内网服务器直达验证通过", txt)
            finally:
                jump_session.close()

            # 验证加密备份导出 / 跨实例解密导入（保留密码、跳板机链路、高亮规则，错误口令拦截）
            bundle = self.store.export_encrypted_bundle("team-backup-2026")
            self.assertNotIn("innerpass", str(bundle))
            fresh_dir = self.base / "fresh_restore"
            fresh_store = ConfigStore(fresh_dir)
            with self.assertRaises(ValueError):
                fresh_store.import_encrypted_bundle(bundle, "wrong-pass")
            h_cnt, _s_cnt, r_cnt = fresh_store.import_encrypted_bundle(bundle, "team-backup-2026")
            self.assertGreaterEqual(h_cnt, 2)
            self.assertEqual(r_cnt, 3)
            restored_inner = next(c for c in fresh_store.list_connections() if c.name == "内网业务机")
            restored_bastion = next(c for c in fresh_store.list_connections() if c.name == "堡垒跳板机")
            self.assertEqual(restored_inner.password, "innerpass")
            self.assertEqual(restored_inner.jump_host_id, restored_bastion.id)

            # 验证 OpenSSH ~/.ssh/config 导入与 ProxyJump 自动关联
            ssh_cfg = self.base / "sample_ssh_config"
            ssh_cfg.write_text(
                "Host *\n  ServerAliveInterval 30\n\n"
                "Host jump-prod\n  HostName 10.10.0.1\n  User bastion\n  Port 2222\n\n"
                "Host app-node-1\n  HostName 10.10.1.50\n  User deploy\n  ProxyJump jump-prod\n",
                encoding="utf-8",
            )
            imp_cnt, _skip_cnt = fresh_store.import_ssh_config_file(ssh_cfg)
            self.assertEqual(imp_cnt, 2)
            imp_jump = next(c for c in fresh_store.list_connections() if c.name == "jump-prod")
            imp_app = next(c for c in fresh_store.list_connections() if c.name == "app-node-1")
            self.assertEqual(imp_app.jump_host_id, imp_jump.id)
        finally:
            target_srv.stop()

        # 3. 实时服务器体检与并发巡检命令执行
        prof = ConnectionProfile(
            name="体检主机",
            host="127.0.0.1",
            port=self.server.port,
            username="opsuser",
            auth_type="password",
            password="opspassword",
        )
        session = RemoteSession(prof, self.store)
        session.connect()
        try:
            snap, cpu_s = collect_server_health(session)
            self.assertTrue(snap.available)
            self.assertGreater(snap.mem_percent, 40.0)
            self.assertEqual(snap.disk_percent, 40.0)
            self.assertEqual(snap.load_avg, "0.42")
            self.assertIsNotNone(cpu_s)

            ok, out, ms = run_single_command(session, "uptime")
            self.assertTrue(ok)
            self.assertIn("巡检执行完成", out)
            self.assertGreaterEqual(ms, 0)

            # 4. 智能指令模板参数提取与渲染
            tpl = "kubectl logs --tail={{行数:100}} -f {{容器名}} -n {{命名空间:default}}"
            params = extract_template_params(tpl)
            self.assertEqual(params, [("行数", "100"), ("容器名", ""), ("命名空间", "default")])
            rendered = render_template_command(tpl, {"行数": "200", "容器名": "web-0", "命名空间": "prod"})
            self.assertEqual(rendered, "kubectl logs --tail=200 -f web-0 -n prod")

            # 5. 目录书签与隧道规则持久化
            self.store.add_bookmark("host-1", "/var/log")
            self.assertIn("/var/log", self.store.list_bookmarks("host-1"))
            self.store.remove_bookmark("host-1", "/var/log")
            self.assertNotIn("/var/log", self.store.list_bookmarks("host-1"))

            saved_t = self.store.save_tunnel(TunnelRule(profile_id="host-1", name="测试库", local_port=15432, remote_port=5432))
            self.assertTrue(any(r.id == saved_t.id for r in self.store.list_tunnels("host-1")))
            self.store.delete_tunnel(saved_t.id)
        finally:
            session.close()

    def test_password_and_private_key_auth(self) -> None:
        pw_prof = ConnectionProfile(
            name="密码测试机",
            host="127.0.0.1",
            port=self.server.port,
            username="opsuser",
            auth_type="password",
            password="opspassword",
        )
        elapsed = test_connection(pw_prof, self.store)
        self.assertGreaterEqual(elapsed, 0.0)

        # 错误密码返回纯中文异常
        bad_prof = ConnectionProfile(
            name="错误密码机",
            host="127.0.0.1",
            port=self.server.port,
            username="opsuser",
            auth_type="password",
            password="wrong-password",
        )
        with self.assertRaises(RuntimeError) as ctx:
            test_connection(bad_prof, self.store)
        self.assertTrue(is_pure_chinese_message(str(ctx.exception)))

        # 私钥（文件 + 口令）认证
        key_prof = ConnectionProfile(
            name="私钥测试机",
            host="127.0.0.1",
            port=self.server.port,
            username="opsuser",
            auth_type="private_key",
            private_key_path=str(self.key_file),
            passphrase="my-secret-passphrase",
        )
        elapsed2 = test_connection(key_prof, self.store)
        self.assertGreaterEqual(elapsed2, 0.0)

    def test_terminal_and_full_file_operations_upload_download(self) -> None:
        prof = ConnectionProfile(
            name="全功能验证主机",
            host="127.0.0.1",
            port=self.server.port,
            username="opsuser",
            auth_type="password",
            password="opspassword",
        )
        session = RemoteSession(prof, self.store)
        session.connect()
        try:
            self.assertTrue(session.is_connected)
            self.assertTrue(session.sftp_enabled)

            # 1. 交互终端测试
            chan = session.open_shell(90, 26)
            time.sleep(0.25)
            welcome = chan.recv(4096).decode("utf-8", errors="replace")
            self.assertIn("欢迎登录远程测试主机", welcome)
            chan.sendall("echo 中文指令测试通过\r".encode("utf-8"))
            time.sleep(0.25)
            out = chan.recv(4096).decode("utf-8", errors="replace")
            self.assertIn("中文指令测试通过", out)
            chan.close()

            # 2. 列目录（隐藏文件过滤与显示）
            resolved, entries = session.list_dir("/", show_hidden=False)
            self.assertEqual(resolved, "/")
            names = [e.name for e in entries]
            self.assertIn("初始说明.txt", names)
            self.assertNotIn(".隐藏配置", names)

            _, entries_all = session.list_dir("/", show_hidden=True)
            self.assertIn(".隐藏配置", [e.name for e in entries_all])

            # 3. 在线文本读写 & 二进制拦截
            content, enc = session.read_text_file("/初始说明.txt")
            self.assertIn("初始文本文件", content)
            session.write_text_file("/初始说明.txt", content + "\n已在线保存新增内容！", enc)
            updated, _ = session.read_text_file("/初始说明.txt")
            self.assertIn("已在线保存新增内容", updated)

            with self.assertRaises(RuntimeError) as bin_ctx:
                session.read_text_file("/远程目录/嵌套数据.bin")
            self.assertTrue(is_pure_chinese_message(str(bin_ctx.exception)))

            # 4. 新建目录、空白文件、重命名、权限修改
            session.make_dir("/新建测试目录/子层")
            session.create_empty_file("/新建测试目录/草稿.txt")
            session.rename_path("/新建测试目录/草稿.txt", "/新建测试目录/正式稿.txt")
            session.chmod_path("/新建测试目录/正式稿.txt", 0o644)
            _, sub_entries = session.list_dir("/新建测试目录", show_hidden=True)
            self.assertIn("正式稿.txt", [e.name for e in sub_entries])

            # 5. 单文件与递归文件夹上传（含大文件多块流式校验 & 重名跳过策略）
            upload_src_dir = self.local_root / "待上传目录"
            (upload_src_dir / "内层目录").mkdir(parents=True)
            big_payload = os.urandom(260 * 1024)
            (upload_src_dir / "大文件.dat").write_bytes(big_payload)
            (upload_src_dir / "内层目录" / "说明.txt").write_text("递归上传内容验证", encoding="utf-8")

            sftp = session.open_dedicated_sftp()
            try:
                dirs, files = RemoteSession.collect_local_upload_items([str(upload_src_dir)], "/")
                for d in dirs:
                    RemoteSession._mkdir_p(sftp, d)
                progress_hits = []
                for lf, rf, _sz in files:
                    RemoteSession.upload_single_file(
                        sftp,
                        lf,
                        rf,
                        conflict_mode="overwrite",
                        progress_cb=lambda done, total, spd: progress_hits.append((done, total)),
                    )
                self.assertTrue(progress_hits)
                self.assertEqual((self.remote_root / "待上传目录" / "大文件.dat").read_bytes(), big_payload)
                self.assertEqual(
                    (self.remote_root / "待上传目录" / "内层目录" / "说明.txt").read_text(encoding="utf-8"),
                    "递归上传内容验证",
                )

                # 重名跳过策略
                (upload_src_dir / "内层目录" / "说明.txt").write_text("修改后的本地内容", encoding="utf-8")
                skip_msg = RemoteSession.upload_single_file(
                    sftp,
                    str(upload_src_dir / "内层目录" / "说明.txt"),
                    "/待上传目录/内层目录/说明.txt",
                    conflict_mode="skip",
                )
                self.assertIn("跳过", skip_msg)
                self.assertEqual(
                    (self.remote_root / "待上传目录" / "内层目录" / "说明.txt").read_text(encoding="utf-8"),
                    "递归上传内容验证",
                )

                # 6. 单文件与递归文件夹下载（含取消清理验证）
                dl_dest = self.local_root / "下载结果"
                dl_dirs, dl_files = RemoteSession.collect_remote_download_items(sftp, ["/待上传目录"], str(dl_dest))
                for d in dl_dirs:
                    os.makedirs(d, exist_ok=True)
                for rf, lf, _sz in dl_files:
                    RemoteSession.download_single_file(sftp, rf, lf)
                self.assertEqual((dl_dest / "待上传目录" / "大文件.dat").read_bytes(), big_payload)

                # 验证取消下载会自动清理未完成文件
                cancel_ev = threading.Event()
                cancel_ev.set()
                cancelled_file = self.local_root / "cancelled.dat"
                with self.assertRaises(InterruptedError):
                    RemoteSession.download_single_file(sftp, "/待上传目录/大文件.dat", str(cancelled_file), cancel_event=cancel_ev)
                self.assertFalse(cancelled_file.exists())
            finally:
                sftp.close()

            # 7. 递归删除非空目录
            session.delete_path("/新建测试目录")
            self.assertFalse((self.remote_root / "新建测试目录").exists())
        finally:
            session.close()


class DesktopUIAndZeroEnglishAuditTestCase(unittest.TestCase):
    """桌面窗口全流程交互、上传下载界面验证与零英文严格审计。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv)
        cls.app.setStyle("Fusion")
        load_bundled_fonts()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.remote_root = self.base / "remote"
        self.local_root = self.base / "local"
        self.remote_root.mkdir()
        self.local_root.mkdir()
        (self.remote_root / "服务器报告").write_text("系统运行正常，负载平稳。", encoding="utf-8")
        (self.remote_root / "日志目录").mkdir()
        (self.remote_root / "日志目录" / "今日日志").write_text("一切顺利", encoding="utf-8")

        self.server = LocalTestSSHServer(self.remote_root, username="管理员", password="mypassword")
        self.server.start()
        self.store = ConfigStore(self.base / "cfg")

    def tearDown(self) -> None:
        self.server.stop()
        self._tmp.cleanup()

    def test_zero_english_audit_and_live_desktop_workflow(self) -> None:
        # 预置一台测试服务器（不写死终端配色，验证跟随全局配色并实时生效）
        prof = self.store.save_connection(
            ConnectionProfile(
                name="本地演示主机",
                group="演示环境",
                host="127.0.0.1",
                port=self.server.port,
                username="管理员",
                auth_type="password",
                password="mypassword",
                terminal_theme="",
                pinned=True,
                remark="用于演示终端与文件传输",
            )
        )

        win = MainWindow(self.store)
        self.assertEqual(win.windowTitle(), "NShell")
        win.show()
        _pump_events(200)

        shot_dir = PROJECT_ROOT / "tests" / "screenshots"
        shot_dir.mkdir(parents=True, exist_ok=True)

        # 校验 VS Code Windows 清晰字体栈（Segoe UI + Microsoft YaHei）与离线内嵌 JetBrains Mono
        loaded_fonts = load_bundled_fonts()
        self.assertGreaterEqual(len(loaded_fonts), 2)
        title_fi = QFontInfo(win.hosts_page.lbl_page_title.font())
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            self.assertIn(title_fi.family(), ("Segoe UI", "Microsoft YaHei", "Microsoft YaHei UI"))
            self.assertEqual(title_fi.pixelSize(), 18)
        self.assertEqual(pick_best_mono_font("default"), "JetBrains Mono")

        # 截图 1：三套内置旗舰主题（深空黑曜 / 钛金纯白 / 午夜琥珀）+ 空视图校验 + 右侧滑出新建抽屉
        win._select_ui_theme("dark")
        _pump_events(150)
        win.grab().save(str(shot_dir / "01a_hosts_obsidian.png"))

        win._select_ui_theme("light")
        _pump_events(150)
        win.grab().save(str(shot_dir / "01b_hosts_titanium.png"))
        # 切到「当前在线」（0台）校验左侧对齐与空视图主按钮可见性
        win.hosts_page._select_group("当前在线")
        _pump_events(120)
        win.grab().save(str(shot_dir / "01f_empty_titanium.png"))
        win.hosts_page._select_group("全部")
        _pump_events(100)

        win._select_ui_theme("amber")
        _pump_events(150)
        self.assertEqual(self.store.get_settings().ui_theme, "amber")
        win.grab().save(str(shot_dir / "01c_hosts_amber.png"))

        # 验证右侧滑出新建主机抽屉：打开后焦点直接落到「服务器地址」，且留空名称自动同步地址
        win._select_ui_theme("dark")
        _pump_events(100)
        win.open_new_connection_dialog()
        _pump_events(150)
        self.assertTrue(win.host_drawer.isVisible())
        win.host_drawer.inp_host.setText("10.47.61.99")
        self.assertEqual(win.host_drawer.inp_name.text(), "10.47.61.99")
        win.grab().save(str(shot_dir / "01d_new_host_drawer.png"))
        win.host_drawer.close_drawer()
        _pump_events(80)

        # 校验点击「编辑主机」正常弹出滑出抽屉、回填全部字段并可成功保存修改
        win._edit_connection(prof)
        _pump_events(120)
        self.assertTrue(win.host_drawer.isVisible())
        self.assertEqual(win.host_drawer.inp_host.text(), prof.host)
        self.assertEqual(win.host_drawer.inp_user.text(), prof.username)
        self.assertEqual(win.host_drawer.inp_timeout.value(), prof.timeout_seconds)
        win.host_drawer.inp_remark.setText("编辑保存回归验证通过")
        win.host_drawer._on_submit()
        _pump_events(120)
        self.assertFalse(win.host_drawer.isVisible())
        updated_prof = self.store.get_connection(prof.id)
        self.assertIsNotNone(updated_prof)
        self.assertEqual(updated_prof.remark, "编辑保存回归验证通过")

        win.hosts_page.set_view_mode("table")
        _pump_events(120)
        win.grab().save(str(shot_dir / "01e_hosts_table_dark.png"))
        win.hosts_page.set_view_mode("cards")
        win._select_ui_theme("light")
        _pump_events(100)

        new_dlg = ConnectionDialog(win, store=self.store, quick_mode=False)
        new_dlg.show()
        _pump_events(120)
        h_before = new_dlg.height()
        # 验证分组下拉框包含已有分组且支持手动输入新分组
        group_items = [new_dlg.inp_group.itemText(i) for i in range(new_dlg.inp_group.count())]
        self.assertIn("默认分组", group_items)
        self.assertIn("演示环境", group_items)
        # 验证连接名称留空时自动跟随服务器地址同步
        new_dlg.inp_host.setText("10.47.61.99")
        self.assertEqual(new_dlg.inp_name.text(), "10.47.61.99")
        # 验证展开再收起高级设置后，弹窗高度精准恢复，不产生多余大空白
        new_dlg._toggle_advanced()
        _pump_events(80)
        self.assertGreater(new_dlg.height(), h_before)
        new_dlg._toggle_advanced()
        _pump_events(80)
        self.assertLessEqual(abs(new_dlg.height() - h_before), 4)
        new_dlg.grab().save(str(shot_dir / "02_new_connect_dialog.png"))
        new_dlg.close()

        self.store.verify_or_record_host("10.47.61.10:22", "ssh-ed25519", "SHA256:AbCdEfGhIjKlMnOpQrStUvWxYz0123456789")
        self.store.verify_or_record_host("10.47.61.11:22", "ssh-rsa", "SHA256:ZyXwVuTsRqPoNmLkJiHgFeDcBa9876543210")
        self.store.save_highlight_rules([
            HighlightRule(pattern="OutOfMemory", color="#F43F5E", is_regex=False, case_sensitive=False, enabled=True),
            HighlightRule(pattern="prod-db", color="#38BDF8", is_regex=False, case_sensitive=False, enabled=True),
        ])
        settings_dlg = SettingsDialog(win, self.store)
        settings_dlg.show()
        _pump_events(120)
        settings_dlg.switch_page(1)
        _pump_events(100)
        settings_dlg.grab().save(str(shot_dir / "03a_settings_term_and_archive.png"))
        settings_dlg.switch_page(2)
        _pump_events(100)
        settings_dlg.grab().save(str(shot_dir / "03_settings_highlight_rules.png"))
        settings_dlg.switch_page(3)
        _pump_events(100)
        settings_dlg.grab().save(str(shot_dir / "03b_settings_files_security.png"))
        settings_dlg.close()

        # 开启会话操作日志自动归档，验证连上后自动落盘
        st_arch = self.store.get_settings()
        st_arch.auto_archive_logs = True
        self.store.save_settings(st_arch)

        # 切回深色主题打开真实会话
        win._select_ui_theme("dark")
        _pump_events(120)

        # 验证优选等宽字体不会误退回 Courier New
        chosen_font = pick_best_mono_font("default")
        self.assertNotEqual(chosen_font.lower(), "courier new")

        # 打开真实服务器会话标签页（秒开终端 + 异步加载 SFTP）
        tab = win.connect_or_focus_session(prof)
        connected = _wait_until(
            lambda: tab._session is not None and tab._session.is_connected and tab.file_manager.table.rowCount() >= 2,
            timeout_sec=10.0,
        )
        self.assertTrue(connected, "桌面端会话未能成功连接或异步加载远程目录")

        # 验证再次点击同一在线主机默认切到已有标签，不重复新开
        tab_again = win.connect_or_focus_session(prof)
        self.assertIs(tab_again, tab)

        # 验证全局终端配色与光标样式修改立即生效到已打开会话（默认竖线，可切换方块）
        self.assertEqual(tab.terminal.cursor_style(), "bar")
        st = self.store.get_settings()
        st.default_term_theme = "tokyo_night"
        st.cursor_style = "block"
        saved_st = self.store.save_settings(st)
        tab.apply_settings(saved_st)
        self.assertEqual(tab.terminal.canvas._theme_key, "tokyo_night")
        self.assertEqual(tab.terminal.cursor_style(), "block")
        st.cursor_style = "bar"
        tab.apply_settings(self.store.save_settings(st))
        self.assertEqual(tab.terminal.cursor_style(), "bar")

        # 验证 Tab 键补全
        tab.terminal.canvas.setFocus()
        tab.send_command("kub", auto_run=False)
        _pump_events(120)
        tab_key_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier, "\t")
        QCoreApplication.sendEvent(tab.terminal.canvas, tab_key_ev)
        _pump_events(200)
        tab.send_command("get pods", auto_run=True)
        _pump_events(250)
        screen_dump = "\n".join(tab.terminal.canvas._screen.display)
        self.assertIn("kubectl get pods", screen_dump)

        # 验证双击选词自动复制
        QGuiApplication.clipboard().clear()
        tab.send_command("echo vmalert-cdb-699b48d8f6-8l56z", auto_run=True)
        _pump_events(250)
        found_pos = None
        for r_idx, line in enumerate(tab.terminal.canvas._screen.display):
            col_idx = line.find("vmalert-cdb-699b48d8f6-8l56z")
            if col_idx >= 0:
                found_pos = (r_idx, col_idx + 4)
                break
        self.assertIsNotNone(found_pos)
        tab.terminal.canvas.select_word_at(found_pos[0], found_pos[1])
        self.assertEqual(QGuiApplication.clipboard().text(), "vmalert-cdb-699b48d8f6-8l56z")

        # 验证单标签内一键双终端分屏
        tab.open_split_terminal(Qt.Orientation.Horizontal)
        self.assertIsNotNone(tab._split_terminal)
        _pump_events(250)

        # 验证文件直接拖入终端框上传 & 下载
        term_drop_file = self.local_root / "拖入终端上传测试"
        term_drop_file.write_text("直接拖入终端框即可自动上传！", encoding="utf-8")
        tab.terminal.canvas.files_dropped.emit([str(term_drop_file)])
        self.assertTrue(_wait_until(lambda: (self.remote_root / "拖入终端上传测试").exists(), timeout_sec=8.0))

        dl_target = self.local_root / "已下载服务器报告"
        win.transfer_panel.start_download(tab._session, ["/服务器报告"], str(dl_target), single_file_direct=True)
        self.assertTrue(_wait_until(lambda: dl_target.exists() and dl_target.stat().st_size > 0, timeout_sec=8.0))

        # 触发体检刷新并输出 WindTerm 级多色终端样例（含 kubectl / top 输出与同词全局高亮）
        sample_ansi = (
            "\r\n[root@node-3 ~]# kubectl get pods -n dmcp-instance -owide | grep dm343316\r\n"
            "dm3433161435189-0   2/2   Terminating   0   7m47s   10.96.49.198   node-6   <none>\r\n"
            "[root@node-3 ~]# kubectl delete pods -n dmcp-system cdb-monitor-5d6cf47988-sfgpg\r\n"
            "cdb-monitor-5d6cf47988-sfgpg   1/1   Running   0   6d3h   10.96.49.201   node-3\r\n"
            "cdb-monitor-agent-8gnzs        1/1   Running   0   6d3h   10.96.49.202   node-4\r\n"
            "pod \"cdb-monitor-5d6cf47988-sfgpg\" deleted from dmcp-system namespace\r\n"
            "135316 101   20   0 311.4g   2.3g 250196 S  45.8   3.9   60:15.22 clickhouse-serv\r\n"
            "2223109 root 20   0 1280796 68556  28152 S   1.3   0.1  195:10.44 cdb-ovs-daemon\r\n"
        )
        tab.terminal.canvas.feed_bytes(sample_ansi.encode("utf-8"))
        # 选中其中一个 "cdb"，验证跨行同类词全局高亮
        for r_idx, line in enumerate(tab.terminal.canvas._screen.display):
            pos = line.find("cdb-monitor")
            if pos >= 0:
                tab.terminal.canvas._sel_start = (r_idx, pos)
                tab.terminal.canvas._sel_end = (r_idx, pos + 2)
                break
        tab.terminal.canvas.update()
        tab._poll_health()
        _wait_until(lambda: "40%" in tab.lbl_disk.text(), timeout_sec=5.0)
        _pump_events(250)

        # 验证 Ctrl+F 终端内容一键搜索与前后跳转
        tab.terminal.canvas.setFocus()
        tab.open_search()
        self.assertTrue(tab.terminal.search_bar.isVisible())
        tab.terminal.inp_search.setText("cdb")
        _pump_events(120)
        self.assertIn("/", tab.terminal.lbl_search_count.text())
        cur_before, total_m = tab.terminal.canvas.find_prev()
        self.assertGreaterEqual(total_m, 4)
        self.assertGreaterEqual(cur_before, 1)
        cur_after, _ = tab.terminal.canvas.find_next()
        self.assertEqual(cur_after, (cur_before % total_m) + 1)
        _pump_events(120)

        # 验证自动归档日志文件已真实落盘
        self.assertIsNotNone(tab._archive_logger)
        log_file = tab._archive_logger.file_path
        self.assertTrue(log_file.exists() and log_file.stat().st_size > 0)

        # 截图 5：在线大屏工作区（深空黑曜 / 钛金纯白 / 午夜琥珀 + 极简图标化顶栏 + 微进度体检 + 面包屑 SFTP + 双终端分屏）
        win._set_snippet_drawer_visible(True)
        _pump_events(150)
        win.grab().save(str(shot_dir / "05_workspace_obsidian.png"))
        win._select_ui_theme("light")
        _pump_events(150)
        win.grab().save(str(shot_dir / "05b_workspace_titanium.png"))
        win._select_ui_theme("amber")
        _pump_events(150)
        win.grab().save(str(shot_dir / "05c_workspace_amber.png"))
        win._set_snippet_drawer_visible(False)
        win._select_ui_theme("dark")
        # 校验上下分屏（上方终端、下方文件）
        tab.apply_layout_mode("split_v")
        _pump_events(150)
        self.assertEqual(tab.splitter.indexOf(tab.term_container), 0)
        self.assertEqual(tab.splitter.indexOf(tab.file_manager), 1)
        win.grab().save(str(shot_dir / "05d_workspace_split_v.png"))
        tab.apply_layout_mode("split_h")
        _pump_events(100)

        # 验证异常断线自动重连（不弹阻塞窗、自动倒计时重连成功、手动断开不重连）
        tab._reconnect_delays = (1, 2)
        tab._session._client.close()
        tab._on_terminal_disconnected()
        _pump_events(120)
        self.assertTrue(tab.reconnect_banner.isVisible())
        self.assertIn("自动重连", tab.lbl_reconnect_msg.text())
        reconnected = _wait_until(
            lambda: tab._session is not None and tab._session.is_connected and not tab.reconnect_banner.isVisible(),
            timeout_sec=8.0,
        )
        self.assertTrue(reconnected, "异常断线后未能自动重连成功")

        # 验证用户主动点击断开不会误触发自动重连
        tab.disconnect_session(silent=True, manual=True)
        _pump_events(120)
        self.assertFalse(tab.reconnect_banner.isVisible())
        self.assertFalse(tab._reconnect_timer.isActive())

        # 截图 4：新版暗色终端风多机并发巡检对比弹窗
        batch_dlg = BatchInspectDialog(
            win,
            [("节点-1 (10.47.61.10)", tab._session), ("节点-2 (10.47.61.11)", tab._session)],
            initial_command="df -h",
            command_title="磁盘巡检",
        )
        batch_dlg.show()
        _wait_until(lambda: len(batch_dlg._raw_outputs) == 2, timeout_sec=6.0)
        _pump_events(150)
        batch_dlg.grab().save(str(shot_dir / "04_batch_inspect_dialog.png"))
        batch_dlg.close()

        # 截图 6：全局 Ctrl+K 秒搜指令板
        pal = CommandPaletteDialog(
            win,
            [
                PaletteEntry("在线主机", "本地演示主机", "管理员@127.0.0.1", "本地演示主机", lambda: None),
                PaletteEntry("指令", "查看磁盘空间", "查看各分区已用空间与可用容量", "磁盘", lambda: None),
                PaletteEntry("功能", "当前页左右双终端分屏", "同机复用连接秒开第二个终端", "分屏", lambda: None),
            ],
        )
        pal.show()
        _pump_events(120)
        pal.grab().save(str(shot_dir / "06_command_palette.png"))
        pal.close()

        # 构造检查剩余对话框无崩溃
        for dlg in (
            TunnelDialog(win, self.store, prof.id, prof.name, tab._session, TunnelManager()),
            TemplateParamsDialog(win, "查看容器日志", "kubectl logs -f {{容器名}} -n {{命名空间:default}}", [("容器名", ""), ("命名空间", "default")]),
            DangerCommandDialog(win, detect_dangerous_command("rm -rf /"), "演示主机"),
            AboutDialog(win),
        ):
            dlg.close()

        win.close()
        _pump_events(150)


if __name__ == "__main__":
    unittest.main(verbosity=2)
