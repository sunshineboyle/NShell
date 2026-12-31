"""NShell 极速会话工作区：秒开终端异步SFTP、轻量体检条、同页双终端分屏、端口隧道与目录自动跟随。"""

from __future__ import annotations

import shlex
import time
from datetime import datetime
from typing import Optional, Tuple

from PySide6.QtCore import QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n_utils import format_duration_cn, format_size_cn, translate_error
from app.core.memory_utils import trim_process_memory
from app.core.session_logger import SessionArchiveLogger
from app.core.smart_features import DangerMatch, ServerHealthSnapshot, collect_server_health
from app.core.ssh_engine import RemoteSession
from app.core.store import AppSettings, ConfigStore, ConnectionProfile
from app.core.tunnel import TunnelManager
from app.ui.dialogs import DangerCommandDialog, show_error, show_info, show_warning
from app.ui.file_manager_widget import FileManagerWidget
from app.ui.icon_factory import create_line_icon
from app.ui.terminal_widget import FONT_STYLES, TerminalWidget
from app.ui.theme import TERMINAL_THEMES, get_theme_tokens
from app.ui.transfer_panel import TransferPanel
from app.ui.tunnel_dialog import TunnelDialog


class _MiniHealthGauge(QWidget):
    """极简微进度条式体检指标（CPU / MEM / DSK）：标签 + 34px 细彩条 + 数值。"""

    def __init__(self, name: str, bar_color: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._base_color = bar_color
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        self.lbl_name = QLabel(name, self)
        self.lbl_name.setObjectName("HealthMetricLabel")

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(34, 5)
        self._apply_bar_color(bar_color)

        self.lbl_val = QLabel("--", self)
        self.lbl_val.setObjectName("HealthMetricVal")
        self.lbl_val.setMinimumWidth(28)

        lay.addWidget(self.lbl_name)
        lay.addWidget(self.bar, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.lbl_val)

    def _apply_bar_color(self, color: str) -> None:
        self.bar.setStyleSheet(
            "QProgressBar { border: none; border-radius: 2px; min-height: 5px; max-height: 5px; }"
            f"QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}"
        )

    def set_percent(self, percent: float, tooltip: str = "") -> None:
        val = max(0, min(100, int(round(percent))))
        self.bar.setValue(val)
        self.lbl_val.setText(f"{val}%")
        if percent >= 85.0:
            self._apply_bar_color("#F87171")
        elif percent >= 65.0:
            self._apply_bar_color("#FBBF24")
        else:
            self._apply_bar_color(self._base_color)
        if tooltip:
            self.setToolTip(tooltip)


class _ConnectWorker(QThread):
    """极速连接线程：仅完成 SSH 握手与交互 Shell 启动，让终端画面毫秒级呈现。"""

    connected = Signal(object, object)
    failed = Signal(str)

    def __init__(self, profile: ConnectionProfile, store: ConfigStore, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._profile = profile
        self._store = store

    def run(self) -> None:
        session = RemoteSession(self._profile, self._store)
        try:
            session.connect(init_sftp=False)
            channel = session.open_shell(cols=110, rows=32)
            self.connected.emit(session, channel)
        except Exception as exc:
            session.close()
            self.failed.emit(translate_error(exc))


class _SFTPInitWorker(QThread):
    """后台异步初始化文件传输通道，完全不阻塞进入终端。"""

    ready = Signal(bool)

    def __init__(self, session: RemoteSession, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._session = session

    def run(self) -> None:
        ok = self._session.init_sftp_async()
        self.ready.emit(ok)


class _HealthProbeWorker(QThread):
    """后台极轻量化采集服务器 CPU、内存、磁盘与系统负载。"""

    sampled = Signal(object, object)

    def __init__(self, session: RemoteSession, prev_cpu: Optional[Tuple[int, int]], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._session = session
        self._prev_cpu = prev_cpu

    def run(self) -> None:
        snap, next_cpu = collect_server_health(self._session, self._prev_cpu, timeout=3.0)
        self.sampled.emit(snap, next_cpu)


class SessionTabWidget(QWidget):
    """单个服务器工作区：左侧文件栏 + 右侧终端（支持同页一键双终端分屏）+ 轻量体检条 + 隧道管理。"""

    connection_state_changed = Signal(str, bool)
    status_notice = Signal(str)
    metrics_changed = Signal(str)
    terminal_input_broadcast = Signal(object, str)

    def __init__(
        self,
        profile: ConnectionProfile,
        store: ConfigStore,
        transfer_panel: TransferPanel,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.profile = profile
        self._store = store
        self._transfer_panel = transfer_panel
        self._session: Optional[RemoteSession] = None
        self._connect_worker: Optional[_ConnectWorker] = None
        self._sftp_worker: Optional[_SFTPInitWorker] = None
        self._health_worker: Optional[_HealthProbeWorker] = None
        self._tunnel_mgr = TunnelManager()
        self._prev_cpu: Optional[Tuple[int, int]] = None
        self._connected_at: float = 0.0
        self._term_cols = 110
        self._term_rows = 32
        self._files_visible = True
        self._split_terminal: Optional[TerminalWidget] = None
        self._ui_theme: str = store.get_settings().ui_theme or "dark"
        self._shield_on: bool = store.get_settings().enable_safety_shield

        settings = store.get_settings()
        self._layout_mode = settings.default_layout or "split_h"
        self._health_enabled = settings.enable_health_bar
        self._auto_archive = settings.auto_archive_logs
        self._auto_reconnect = settings.auto_reconnect
        self._archive_logger: Optional[SessionArchiveLogger] = None

        # 断线自动重连状态管理
        self._manual_disconnect: bool = False
        self._closing: bool = False
        self._is_auto_reconnecting: bool = False
        self._reconnect_attempts: int = 0
        self._reconnect_countdown: int = 0
        self._reconnect_delays: Tuple[int, ...] = (3, 5, 8, 12, 20)
        self._last_remote_dir: str = ""
        self._restore_dir_after_reconnect: str = ""

        self._build_ui()
        self.apply_settings(settings)

        self._duration_timer = QTimer(self)
        self._duration_timer.timeout.connect(self._on_duration_tick)
        self._duration_timer.start(1000)

        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.timeout.connect(self._on_reconnect_tick)

        # 轻量化体检轮询：8 秒一次，彻底告别频繁建通道导致的卡顿
        self._health_timer = QTimer(self)
        self._health_timer.timeout.connect(self._poll_health)
        self._health_timer.start(8000)

        self.start_connect()

    def _effective_term_theme(self, settings: Optional[AppSettings] = None) -> str:
        st = settings or self._store.get_settings()
        if self.profile.terminal_theme and self.profile.terminal_theme in TERMINAL_THEMES:
            return self.profile.terminal_theme
        return st.default_term_theme if st.default_term_theme in TERMINAL_THEMES else "night"

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(4)

        self.file_manager = FileManagerWidget(self._store, self._transfer_panel, self)
        self.file_manager.sync_terminal_dir_requested.connect(self._sync_terminal_to_dir)
        self.file_manager.status_message.connect(self.status_notice.emit)
        self.file_manager.current_dir_changed.connect(self._on_remote_dir_changed)

        # 右侧终端区：与左侧面包屑文件栏严丝合缝对齐的 36px 极简图标化顶栏 + 终端分屏容器
        self.term_container = QWidget(self)
        t_layout = QVBoxLayout(self.term_container)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.setSpacing(0)

        mini_bar = QFrame(self.term_container)
        mini_bar.setObjectName("SessionMiniBar")
        mini_bar.setFixedHeight(36)
        mb = QHBoxLayout(mini_bar)
        mb.setContentsMargins(14, 0, 10, 0)
        mb.setSpacing(8)

        self.lbl_state_dot = QLabel(mini_bar)
        self.lbl_state_dot.setFixedSize(8, 8)
        self.lbl_state_dot.setStyleSheet("background-color: #FBBF24; border-radius: 4px;")
        self.lbl_state_dot.setToolTip("连接中...")
        mb.addWidget(self.lbl_state_dot)

        self.lbl_state = QLabel("连接中...", mini_bar)
        self.lbl_state.setObjectName("StatusConnecting")
        self.lbl_state.setVisible(False)

        addr_full = f"{self.profile.username}@{self.profile.host}:{self.profile.port}"
        self.lbl_addr = QLabel(addr_full, mini_bar)
        self.lbl_addr.setObjectName("MonoStrong")
        self.lbl_addr.setToolTip(addr_full)
        mb.addWidget(self.lbl_addr)

        # 极简微进度条实时体检组（CPU / MEM / DSK）
        self.health_bar = QWidget(mini_bar)
        self.health_bar.setStyleSheet("background: transparent;")
        hb = QHBoxLayout(self.health_bar)
        hb.setContentsMargins(4, 0, 0, 0)
        hb.setSpacing(12)

        h_div = QFrame(self.health_bar)
        h_div.setObjectName("BarDivider")
        hb.addWidget(h_div)

        self.gauge_cpu = _MiniHealthGauge("CPU", "#34D399", self.health_bar)
        self.gauge_mem = _MiniHealthGauge("MEM", "#38BDF8", self.health_bar)
        self.gauge_disk = _MiniHealthGauge("DSK", "#FBBF24", self.health_bar)
        # 兼容外部属性访问（如自动化测试检查 tab.lbl_disk.text()）
        self.lbl_cpu = self.gauge_cpu.lbl_val
        self.lbl_mem = self.gauge_mem.lbl_val
        self.lbl_disk = self.gauge_disk.lbl_val
        self.lbl_load = QLabel("LOAD --", self.health_bar)
        self.lbl_load.setVisible(False)
        self.lbl_uptime = QLabel("", self.health_bar)
        self.lbl_uptime.setVisible(False)

        hb.addWidget(self.gauge_cpu)
        hb.addWidget(self.gauge_mem)
        hb.addWidget(self.gauge_disk)
        self.health_bar.setVisible(self._health_enabled)
        mb.addWidget(self.health_bar)
        mb.addStretch(1)

        # 右侧：纯线性矢量图标组（告别满排汉字按钮汤，干净高级有呼吸感）
        def _icon_btn(tip: str) -> QPushButton:
            b = QPushButton(mini_bar)
            b.setObjectName("IconBtn")
            b.setIconSize(QSize(15, 15))
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            return b

        self.btn_toggle_files = _icon_btn("显示或收起左侧 SFTP 文件管理栏 (Ctrl+B)")
        self.btn_toggle_files.setProperty("active", "true")
        self.btn_toggle_files.clicked.connect(self.toggle_file_panel)

        self.btn_split = _icon_btn("同页双终端分屏 (Ctrl+\\)")
        split_menu = QMenu(self)
        act_sp_h = split_menu.addAction("左右双终端分屏 (Ctrl+\\)")
        act_sp_h.triggered.connect(lambda: self.open_split_terminal(Qt.Orientation.Horizontal))
        act_sp_v = split_menu.addAction("上下双终端分屏")
        act_sp_v.triggered.connect(lambda: self.open_split_terminal(Qt.Orientation.Vertical))
        split_menu.addSeparator()
        act_sp_close = split_menu.addAction("关闭分屏终端")
        act_sp_close.triggered.connect(self.close_split_terminal)
        self.btn_split.setMenu(split_menu)

        self.btn_tunnel = _icon_btn("SSH 端口转发隧道管理")
        self.btn_tunnel.clicked.connect(self.open_tunnel_dialog)

        self.btn_search = _icon_btn("搜索终端完整历史输出 (Ctrl+F)")
        self.btn_search.clicked.connect(self.open_search)

        self.btn_shield = _icon_btn("高危命令安全护盾（点击切换开关）")
        self.btn_shield.clicked.connect(self._toggle_shield_quick)
        self.lbl_shield_badge = self.btn_shield

        r_div = QFrame(mini_bar)
        r_div.setObjectName("BarDivider")

        # 更多终端选项与连接控制菜单（收纳低频操作，保持顶栏极致纯粹）
        self.btn_term_opts = _icon_btn("终端配色、字体、归档、重连与断开")
        opts_menu = QMenu(self)

        theme_sub = opts_menu.addMenu("终端配色")
        for key, item in TERMINAL_THEMES.items():
            act = theme_sub.addAction(item["label"])
            act.triggered.connect(lambda _=False, k=key: self.set_terminal_theme(k))

        font_sub = opts_menu.addMenu("终端字体")
        for fkey, (flabel, _) in FONT_STYLES.items():
            fa = font_sub.addAction(flabel)
            fa.triggered.connect(lambda _=False, fk=fkey: self._set_all_font_style(fk))

        cursor_sub = opts_menu.addMenu("光标样式")
        self._cursor_actions = {}
        cur_cursor = self._store.get_settings().cursor_style
        for ckey, clabel in (("bar", "竖线（默认）"), ("block", "方块")):
            ca = cursor_sub.addAction(clabel)
            ca.setCheckable(True)
            ca.setChecked(cur_cursor == ckey)
            ca.triggered.connect(lambda _=False, ck=ckey: self._set_all_cursor_style(ck, persist=True))
            self._cursor_actions[ckey] = ca

        opts_menu.addSeparator()
        act_zin = opts_menu.addAction("放大字号")
        act_zin.triggered.connect(lambda: self._set_all_font_size(self.terminal.font_size() + 1))
        act_zout = opts_menu.addAction("缩小字号")
        act_zout.triggered.connect(lambda: self._set_all_font_size(self.terminal.font_size() - 1))
        act_zrst = opts_menu.addAction("默认字号")
        act_zrst.triggered.connect(lambda: self._set_all_font_size(self._store.get_settings().terminal_font_size))

        opts_menu.addSeparator()
        self.act_smart_hl = opts_menu.addAction("智能日志高亮")
        self.act_smart_hl.setCheckable(True)
        self.act_smart_hl.setChecked(True)
        self.act_smart_hl.toggled.connect(lambda on: self._set_all_smart_hl(on))

        self.act_shield = opts_menu.addAction("高危命令安全护盾")
        self.act_shield.setCheckable(True)
        self.act_shield.setChecked(True)
        self.act_shield.toggled.connect(lambda on: self._set_all_shield(on))

        self.act_show_health = opts_menu.addAction("显示顶部实时体检指标")
        self.act_show_health.setCheckable(True)
        self.act_show_health.setChecked(self._health_enabled)
        self.act_show_health.toggled.connect(self._set_health_visible)

        act_refresh_health = opts_menu.addAction("立即刷新服务器体检")
        act_refresh_health.triggered.connect(self._poll_health)

        opts_menu.addSeparator()
        self.act_quick_upload = opts_menu.addAction("上传本地文件到当前目录...")
        self.act_quick_upload.setEnabled(False)
        self.act_quick_upload.triggered.connect(self.file_manager.upload_files_dialog)

        self.act_auto_archive = opts_menu.addAction("会话日志自动归档")
        self.act_auto_archive.setCheckable(True)
        self.act_auto_archive.setChecked(self._auto_archive)
        self.act_auto_archive.toggled.connect(self._toggle_session_archive)

        self.act_auto_reconnect = opts_menu.addAction("断线自动重连")
        self.act_auto_reconnect.setCheckable(True)
        self.act_auto_reconnect.setChecked(self._auto_reconnect)
        self.act_auto_reconnect.toggled.connect(self._toggle_auto_reconnect)

        act_open_logs = opts_menu.addAction("打开归档日志目录")
        act_open_logs.triggered.connect(self.open_archive_log_dir)

        act_export = opts_menu.addAction("导出终端历史记录")
        act_export.triggered.connect(self.export_terminal_log)

        act_cls = opts_menu.addAction("清空屏幕")
        act_cls.triggered.connect(lambda: self.terminal.clear_screen())

        opts_menu.addSeparator()
        self.act_reconnect = opts_menu.addAction("重新连接服务器")
        self.act_reconnect.triggered.connect(self.reconnect)
        self.act_disconnect = opts_menu.addAction("断开当前连接")
        self.act_disconnect.triggered.connect(self.disconnect_session)
        self.btn_reconnect = self.act_reconnect
        self.btn_disconnect = self.act_disconnect

        self.btn_term_opts.setMenu(opts_menu)

        mb.addWidget(self.btn_toggle_files)
        mb.addWidget(self.btn_split)
        mb.addWidget(self.btn_tunnel)
        mb.addWidget(self.btn_search)
        mb.addWidget(self.btn_shield)
        mb.addWidget(r_div)
        mb.addWidget(self.btn_term_opts)
        t_layout.addWidget(mini_bar)

        # 断线自动重连倒计时微横幅（默认隐藏，仅在异常掉线时优雅浮现）
        self.reconnect_banner = QFrame(self.term_container)
        self.reconnect_banner.setObjectName("ReconnectBanner")
        self.reconnect_banner.setFixedHeight(34)
        rb = QHBoxLayout(self.reconnect_banner)
        rb.setContentsMargins(12, 0, 10, 0)
        rb.setSpacing(8)
        self.lbl_reconnect_msg = QLabel("", self.reconnect_banner)
        self.btn_reconnect_now = QPushButton("立即重连", self.reconnect_banner)
        self.btn_reconnect_now.setObjectName("MiniPrimary")
        self.btn_reconnect_now.clicked.connect(self.reconnect)
        self.btn_reconnect_cancel = QPushButton("取消重连", self.reconnect_banner)
        self.btn_reconnect_cancel.setObjectName("MiniAction")
        self.btn_reconnect_cancel.clicked.connect(self._cancel_auto_reconnect)
        rb.addWidget(self.lbl_reconnect_msg, 1)
        rb.addWidget(self.btn_reconnect_now)
        rb.addWidget(self.btn_reconnect_cancel)
        self.reconnect_banner.setVisible(False)
        t_layout.addWidget(self.reconnect_banner)

        # 终端分屏容器（默认仅包含主终端，点击「分屏」或按 Ctrl+\ 自动拆分第二个独立终端）
        self.term_splitter = QSplitter(Qt.Orientation.Horizontal, self.term_container)
        self.term_splitter.setHandleWidth(4)

        self.terminal = self._create_terminal_widget()
        self.term_splitter.addWidget(self.terminal)
        t_layout.addWidget(self.term_splitter, 1)

        self.splitter.addWidget(self.file_manager)
        self.splitter.addWidget(self.term_container)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([264, 1040])
        root.addWidget(self.splitter, 1)

        self.apply_layout_mode(self._layout_mode)
        self.apply_ui_theme(self._ui_theme)

    def apply_ui_theme(self, theme_name: str) -> None:
        self._ui_theme = theme_name
        t = get_theme_tokens(theme_name)
        ic = t["icon_color"]
        act = t["icon_active"]
        self.btn_toggle_files.setIcon(create_line_icon("sftp", act if self.file_manager.isVisible() else ic, 15))
        self.btn_split.setIcon(create_line_icon("split", act if self._split_terminal is not None else ic, 15))
        self.btn_tunnel.setIcon(create_line_icon("tunnel", t["online"] if self._tunnel_mgr.active_count() > 0 else ic, 15))
        self.btn_search.setIcon(create_line_icon("search", ic, 15))
        self.btn_shield.setIcon(create_line_icon("shield", t["online"] if self._shield_on else ic, 15))
        self.btn_term_opts.setIcon(create_line_icon("more", ic, 15))
        self.file_manager.apply_ui_theme(theme_name)

    def _toggle_shield_quick(self) -> None:
        self.act_shield.setChecked(not self._shield_on)

    def _create_terminal_widget(self) -> TerminalWidget:
        st = self._store.get_settings()
        tw = TerminalWidget(self.term_splitter)
        tw.set_theme(self._effective_term_theme(st))
        tw.set_font_size(st.terminal_font_size)
        tw.apply_interaction_settings(
            st,
            confirm_cb=self._confirm_dangerous_command,
            custom_rules=self._store.list_highlight_rules(),
        )
        tw.files_dropped.connect(self.file_manager._on_files_dropped)
        tw.copied_notice.connect(self.status_notice.emit)
        tw.canvas.cd_command_executed.connect(self.file_manager.follow_terminal_dir)
        tw.canvas.user_input_sent.connect(lambda txt: self.terminal_input_broadcast.emit(self, txt))
        if not hasattr(self, "terminal"):
            tw.disconnected.connect(self._on_terminal_disconnected)
            tw.canvas.size_cells_changed.connect(self._on_cells_changed)
        return tw

    def _all_terminals(self):
        items = [self.terminal]
        if self._split_terminal is not None:
            items.append(self._split_terminal)
        return items

    def set_terminal_theme(self, theme_key: str) -> None:
        for tw in self._all_terminals():
            tw.set_theme(theme_key)

    def _set_all_font_style(self, style_key: str) -> None:
        for tw in self._all_terminals():
            tw.set_font_style(style_key)

    def _set_all_cursor_style(self, style_key: str, persist: bool = False) -> None:
        style = "block" if style_key == "block" else "bar"
        for k, act in getattr(self, "_cursor_actions", {}).items():
            act.blockSignals(True)
            act.setChecked(k == style)
            act.blockSignals(False)
        for tw in self._all_terminals():
            tw.set_cursor_style(style)
        if persist:
            st = self._store.get_settings()
            st.cursor_style = style
            self._store.save_settings(st)
            self.status_notice.emit("已切换光标样式：方块" if style == "block" else "已切换光标样式：竖线")

    def _set_all_font_size(self, size: int) -> None:
        for tw in self._all_terminals():
            tw.set_font_size(size)

    def _set_all_smart_hl(self, on: bool) -> None:
        for tw in self._all_terminals():
            tw.canvas.set_smart_highlight(on)

    def _set_all_shield(self, on: bool) -> None:
        self._shield_on = bool(on)
        t = get_theme_tokens(self._ui_theme)
        self.btn_shield.setIcon(create_line_icon("shield", t["online"] if self._shield_on else t["icon_color"], 15))
        self.btn_shield.setToolTip("高危命令安全护盾已开启（点击关闭）" if self._shield_on else "高危命令安全护盾已关闭（点击开启）")
        for tw in self._all_terminals():
            tw.canvas.set_safety_shield(on, self._confirm_dangerous_command)

    def apply_settings(self, settings: AppSettings) -> None:
        self._health_enabled = settings.enable_health_bar
        self.health_bar.setVisible(self._health_enabled)
        self.act_show_health.blockSignals(True)
        self.act_show_health.setChecked(self._health_enabled)
        self.act_show_health.blockSignals(False)
        self.act_smart_hl.setChecked(settings.enable_smart_highlight)
        self.act_shield.setChecked(settings.enable_safety_shield)
        self._set_all_shield(settings.enable_safety_shield)
        self._set_archive_enabled(settings.auto_archive_logs)
        self._auto_reconnect = settings.auto_reconnect
        self.act_auto_reconnect.blockSignals(True)
        self.act_auto_reconnect.setChecked(self._auto_reconnect)
        self.act_auto_reconnect.blockSignals(False)
        if not self._auto_reconnect:
            self._cancel_auto_reconnect()
        eff_theme = self._effective_term_theme(settings)
        custom_rules = self._store.list_highlight_rules()
        for k, act in getattr(self, "_cursor_actions", {}).items():
            act.blockSignals(True)
            act.setChecked(k == settings.cursor_style)
            act.blockSignals(False)
        for tw in self._all_terminals():
            tw.set_theme(eff_theme)
            tw.set_font_size(settings.terminal_font_size)
            tw.apply_interaction_settings(
                settings,
                confirm_cb=self._confirm_dangerous_command,
                custom_rules=custom_rules,
            )

    # ---------- 单标签内一键双终端分屏 ----------

    def open_split_terminal(self, orientation: Qt.Orientation = Qt.Orientation.Horizontal) -> None:
        if self._session is None or not self._session.is_connected:
            show_warning(self, "尚未连接", "请等待服务器连接成功后再开启同页分屏终端")
            return
        self.term_splitter.setOrientation(orientation)
        if self._split_terminal is not None:
            self.term_splitter.setSizes([500, 500])
            return
        try:
            chan2 = self._session.open_shell(cols=80, rows=28)
        except Exception as exc:
            show_error(self, "开启分屏失败", translate_error(exc))
            return
        self._split_terminal = self._create_terminal_widget()
        self._split_terminal.set_drop_target_dir(self.file_manager.current_dir())
        if self._archive_logger is not None:
            self._split_terminal.set_archive_logger(self._archive_logger)
        self.term_splitter.addWidget(self._split_terminal)
        self.term_splitter.setSizes([500, 500])
        self._split_terminal.attach_channel(chan2)
        self.btn_split.setProperty("active", "true")
        self.btn_split.style().unpolish(self.btn_split)
        self.btn_split.style().polish(self.btn_split)
        self.apply_ui_theme(self._ui_theme)
        self.status_notice.emit("已在当前标签页开启双终端分屏（复用现有安全连接）")

    def close_split_terminal(self) -> None:
        if self._split_terminal is None:
            return
        self._split_terminal.release_memory()
        self._split_terminal.setParent(None)
        self._split_terminal.deleteLater()
        self._split_terminal = None
        self.btn_split.setProperty("active", "false")
        self.btn_split.style().unpolish(self.btn_split)
        self.btn_split.style().polish(self.btn_split)
        self.apply_ui_theme(self._ui_theme)
        self.status_notice.emit("已关闭分屏终端")
        trim_process_memory(clear_pixmap_cache=False, run_gc=True)

    def toggle_split_terminal(self) -> None:
        if self._split_terminal is not None:
            self.close_split_terminal()
        else:
            self.open_split_terminal(Qt.Orientation.Horizontal)

    # ---------- 端口转发（SSH 隧道） ----------

    def open_tunnel_dialog(self) -> None:
        scope_id = self.profile.id or f"{self.profile.username}@{self.profile.host}:{self.profile.port}"
        dlg = TunnelDialog(self, self._store, scope_id, self.profile.name or self.profile.host, self._session, self._tunnel_mgr)
        dlg.exec()
        cnt = self._tunnel_mgr.active_count()
        self.btn_tunnel.setToolTip(f"SSH 端口转发隧道（当前运行 {cnt} 条）" if cnt > 0 else "SSH 端口转发隧道管理")
        self.apply_ui_theme(self._ui_theme)

    def _confirm_dangerous_command(self, match: DangerMatch) -> bool:
        host_label = f"{self.profile.name}（{self.profile.username}@{self.profile.host}:{self.profile.port}）"
        dlg = DangerCommandDialog(self, match, host_label)
        confirmed = dlg.exec() == dlg.DialogCode.Accepted
        if self._archive_logger is not None:
            action = "用户确认放行" if confirmed else "已拦截取消"
            self._archive_logger.write_event("安全护盾", f"{action}高危命令：{match.command}")
        return confirmed

    # ---------- Ctrl+F 终端搜索与会话日志自动归档 ----------

    def open_search(self) -> None:
        target = self._split_terminal if (self._split_terminal is not None and self._split_terminal.canvas.hasFocus()) else self.terminal
        target.open_search()

    def _start_archive_logger(self) -> None:
        if self._archive_logger is not None:
            return
        try:
            log_dir = self._store.get_effective_log_dir()
            addr = f"{self.profile.username}@{self.profile.host}:{self.profile.port}"
            self._archive_logger = SessionArchiveLogger(log_dir, self.profile.name or self.profile.host, addr)
            for tw in self._all_terminals():
                tw.set_archive_logger(self._archive_logger)
        except Exception:
            self._archive_logger = None

    def _stop_archive_logger(self) -> None:
        for tw in self._all_terminals():
            tw.set_archive_logger(None)
        if self._archive_logger is not None:
            self._archive_logger.close()
            self._archive_logger = None

    def _set_archive_enabled(self, enabled: bool) -> None:
        self._auto_archive = bool(enabled)
        self.act_auto_archive.blockSignals(True)
        self.act_auto_archive.setChecked(self._auto_archive)
        self.act_auto_archive.blockSignals(False)
        if self._auto_archive:
            if self._session is not None and self._session.is_connected:
                self._start_archive_logger()
        else:
            self._stop_archive_logger()

    def _toggle_session_archive(self, enabled: bool) -> None:
        self._set_archive_enabled(enabled)
        if enabled and self._archive_logger is not None:
            self.status_notice.emit(f"已开启本会话日志自动归档：{self._archive_logger.file_path.name}")
        elif not enabled:
            self.status_notice.emit("已停止本会话日志自动归档")

    def open_archive_log_dir(self) -> None:
        log_dir = self._store.get_effective_log_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir)))

    def _set_health_visible(self, visible: bool) -> None:
        self._health_enabled = bool(visible)
        self.health_bar.setVisible(self._health_enabled)
        self.act_show_health.blockSignals(True)
        self.act_show_health.setChecked(self._health_enabled)
        self.act_show_health.blockSignals(False)
        if self._health_enabled:
            self._poll_health()

    def _toggle_health_bar(self) -> None:
        self._set_health_visible(not self.health_bar.isVisible())

    def _poll_health(self) -> None:
        if not self._health_enabled or self._session is None or not self._session.is_connected:
            return
        if self._health_worker is not None and self._health_worker.isRunning():
            return
        self._health_worker = _HealthProbeWorker(self._session, self._prev_cpu, self)
        self._health_worker.sampled.connect(self._on_health_sampled)
        self._health_worker.start()

    @staticmethod
    def _style_health_pill(lbl: QLabel, percent: float) -> None:
        if percent >= 85.0:
            name = "HealthPillDanger"
        elif percent >= 65.0:
            name = "HealthPillWarn"
        else:
            name = "HealthPill"
        if lbl.objectName() != name:
            lbl.setObjectName(name)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    def _on_health_sampled(self, snap: ServerHealthSnapshot, next_cpu: Optional[Tuple[int, int]]) -> None:
        self._prev_cpu = next_cpu
        if not snap.available:
            return
        cpu_tip = f"CPU 占用 {snap.cpu_percent:.1f}% · 1分钟负载 {snap.load_avg}"
        if snap.uptime_text:
            self.lbl_uptime.setText(snap.uptime_text)
            cpu_tip += f" · {snap.uptime_text}"
        self.gauge_cpu.set_percent(snap.cpu_percent, cpu_tip)

        if snap.mem_total_bytes > 0:
            used_txt = format_size_cn(snap.mem_used_bytes)
            total_txt = format_size_cn(snap.mem_total_bytes)
            self.gauge_mem.set_percent(snap.mem_percent, f"内存已用 {used_txt} / 总计 {total_txt}")

        if snap.disk_total_text:
            self.gauge_disk.set_percent(snap.disk_percent, f"根分区已用 {snap.disk_used_text} / 总计 {snap.disk_total_text}")

        self.lbl_load.setText(f"LOAD {snap.load_avg}")

    def export_terminal_log(self) -> None:
        content = self.terminal.export_history_text()
        if not content.strip():
            show_info(self, "暂无记录", "当前终端暂无可导出的历史输出内容。")
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"终端记录_{self.profile.name}_{stamp}.txt"
        save_path, _ = QFileDialog.getSaveFileName(self, "导出终端历史记录", default_name, "文本文件 (*.txt);;所有文件 (*)")
        if not save_path:
            return
        try:
            with open(save_path, "w", encoding="utf-8") as fp:
                fp.write(content)
            self.status_notice.emit(f"已导出终端记录：{save_path}")
            show_info(self, "导出成功", f"终端历史记录已保存至：\n{save_path}")
        except Exception as exc:
            show_error(self, "导出失败", translate_error(exc))

    def _sync_files_toggle_btn(self, visible: bool) -> None:
        self.btn_toggle_files.setProperty("active", "true" if visible else "false")
        self.btn_toggle_files.style().unpolish(self.btn_toggle_files)
        self.btn_toggle_files.style().polish(self.btn_toggle_files)
        t = get_theme_tokens(self._ui_theme)
        self.btn_toggle_files.setIcon(create_line_icon("sftp", t["icon_active"] if visible else t["icon_color"], 15))

    def toggle_file_panel(self) -> None:
        self.set_file_panel_visible(not self.file_manager.isVisible())

    def set_file_panel_visible(self, visible: bool) -> None:
        self._files_visible = visible
        self.file_manager.setVisible(visible)
        self._sync_files_toggle_btn(visible)

    def apply_layout_mode(self, mode: str) -> None:
        self._layout_mode = mode
        if mode == "split_v":
            # 上下分屏：上方终端（主视野 68%）+ 下方 SFTP 文件栏（32%）
            self.splitter.setOrientation(Qt.Orientation.Vertical)
            if self.splitter.indexOf(self.term_container) != 0:
                self.splitter.insertWidget(0, self.term_container)
                self.splitter.insertWidget(1, self.file_manager)
            self.splitter.setStretchFactor(0, 1)
            self.splitter.setStretchFactor(1, 0)
            self.term_container.setVisible(True)
            self.file_manager.setVisible(True)
            self.splitter.setSizes([540, 250])
            self._sync_files_toggle_btn(True)
        elif mode == "terminal_only":
            self.file_manager.setVisible(False)
            self.term_container.setVisible(True)
            self._sync_files_toggle_btn(False)
        elif mode == "files_only":
            self.file_manager.setVisible(True)
            self.term_container.setVisible(False)
            self._sync_files_toggle_btn(True)
        else:
            # 左右分屏：左侧 SFTP 文件栏 + 右侧终端
            self.splitter.setOrientation(Qt.Orientation.Horizontal)
            if self.splitter.indexOf(self.file_manager) != 0:
                self.splitter.insertWidget(0, self.file_manager)
                self.splitter.insertWidget(1, self.term_container)
            self.splitter.setStretchFactor(0, 0)
            self.splitter.setStretchFactor(1, 1)
            self.file_manager.setVisible(self._files_visible)
            self.term_container.setVisible(True)
            self.splitter.setSizes([264, 1040])
            self._sync_files_toggle_btn(self._files_visible)

    def _on_remote_dir_changed(self, remote_dir: str) -> None:
        if remote_dir:
            self._last_remote_dir = remote_dir
        for tw in self._all_terminals():
            tw.set_drop_target_dir(remote_dir)

    def _on_cells_changed(self, cols: int, rows: int) -> None:
        self._term_cols = cols
        self._term_rows = rows
        self._emit_metrics()

    def _set_state_badge(self, text: str, obj_name: str) -> None:
        self.lbl_state.setText(text)
        self.lbl_state.setObjectName(obj_name)
        dot_color = "#34D399" if obj_name == "StatusOnline" else ("#FBBF24" if obj_name == "StatusConnecting" else "#F87171")
        self.lbl_state_dot.setStyleSheet(f"background-color: {dot_color}; border-radius: 4px;")
        self.lbl_state_dot.setToolTip(text)

    def _toggle_auto_reconnect(self, enabled: bool) -> None:
        self._auto_reconnect = bool(enabled)
        if not self._auto_reconnect:
            self._cancel_auto_reconnect()
        self.status_notice.emit("已开启本会话断线自动重连" if self._auto_reconnect else "已关闭本会话断线自动重连")

    def _on_duration_tick(self) -> None:
        self._emit_metrics()
        # 检测休眠唤醒或静默丢包导致的连接失效，及时触发断线自动重连
        if (
            self._session is not None
            and not self._session.is_connected
            and not self._manual_disconnect
            and not self._closing
            and not self._reconnect_timer.isActive()
            and not (self._connect_worker is not None and self._connect_worker.isRunning())
        ):
            self._on_terminal_disconnected()

    def _cancel_auto_reconnect(self) -> None:
        self._reconnect_timer.stop()
        self._is_auto_reconnecting = False
        self._reconnect_attempts = 0
        self._reconnect_countdown = 0
        self.reconnect_banner.setVisible(False)

    def _schedule_auto_reconnect(self, last_err: str = "") -> None:
        if self._closing or self._manual_disconnect or not self._auto_reconnect:
            return
        max_attempts = len(self._reconnect_delays)
        if self._reconnect_attempts >= max_attempts:
            self._reconnect_timer.stop()
            self._is_auto_reconnecting = False
            tip = f"自动重连已尝试 {max_attempts} 次未成功"
            if last_err:
                tip += f"（{last_err}）"
            tip += "，待网络恢复后可点击“立即重连”"
            self.lbl_reconnect_msg.setText(tip)
            self.btn_reconnect_cancel.setVisible(False)
            self.reconnect_banner.setVisible(True)
            return

        delay = self._reconnect_delays[self._reconnect_attempts]
        self._reconnect_attempts += 1
        self._reconnect_countdown = delay
        self._is_auto_reconnecting = True
        self.btn_reconnect_cancel.setVisible(True)
        self._update_reconnect_banner_text()
        self.reconnect_banner.setVisible(True)
        self._reconnect_timer.start(1000)

    def _update_reconnect_banner_text(self) -> None:
        max_attempts = len(self._reconnect_delays)
        self.lbl_reconnect_msg.setText(
            f"连接已意外断开，将在 {self._reconnect_countdown} 秒后自动重连（第 {self._reconnect_attempts}/{max_attempts} 次）..."
        )

    def _on_reconnect_tick(self) -> None:
        if self._closing or self._manual_disconnect or not self._auto_reconnect:
            self._cancel_auto_reconnect()
            return
        self._reconnect_countdown -= 1
        if self._reconnect_countdown > 0:
            self._update_reconnect_banner_text()
            return
        self._reconnect_timer.stop()
        max_attempts = len(self._reconnect_delays)
        self.lbl_reconnect_msg.setText(f"正在自动重连服务器（第 {self._reconnect_attempts}/{max_attempts} 次）...")
        self._restore_dir_after_reconnect = self._last_remote_dir
        self._cleanup_stale_session()
        self.start_connect(is_auto_reconnect=True)

    def _cleanup_stale_session(self) -> None:
        self._tunnel_mgr.stop_all()
        self.btn_tunnel.setToolTip("SSH 端口转发隧道管理")
        self.close_split_terminal()
        self.terminal.detach_channel()
        self._stop_archive_logger()
        self.file_manager.detach_session()
        if self._session is not None:
            self._session.close()
            self._session = None

    def start_connect(self, is_auto_reconnect: bool = False) -> None:
        if self._connect_worker is not None and self._connect_worker.isRunning():
            return
        self._is_auto_reconnecting = is_auto_reconnect
        if not is_auto_reconnect:
            self._manual_disconnect = False
            self._reconnect_timer.stop()
            self.reconnect_banner.setVisible(False)
        self._set_state_badge("重连中..." if is_auto_reconnect else "连接中...", "StatusConnecting")
        self.btn_reconnect.setEnabled(False)
        self.btn_disconnect.setEnabled(False)
        self.act_quick_upload.setEnabled(False)
        prefix = f"正在自动重连（第 {self._reconnect_attempts}/{len(self._reconnect_delays)} 次）" if is_auto_reconnect else "正在连接"
        self.terminal.write_notice(f"{prefix} {self.profile.host}:{self.profile.port} ...\n")

        self._connect_worker = _ConnectWorker(self.profile, self._store, self)
        self._connect_worker.connected.connect(self._on_connected)
        self._connect_worker.failed.connect(self._on_connect_failed)
        self._connect_worker.start()

    def _on_connected(self, session: RemoteSession, channel) -> None:
        was_reconnecting = self._is_auto_reconnecting
        self._cancel_auto_reconnect()
        self._manual_disconnect = False
        self._session = session
        self._connected_at = time.time()
        self._prev_cpu = None
        self._set_state_badge("● 已连接", "StatusOnline")
        self.btn_reconnect.setEnabled(True)
        self.btn_disconnect.setEnabled(True)

        # 第一优先级：终端秒开，立刻可交互（如开启了自动归档则同步开启落盘记录）
        if self._auto_archive:
            self._start_archive_logger()
        if not was_reconnecting:
            self.terminal.clear_screen()
        else:
            self.terminal.write_notice("【系统提示】网络已恢复，自动重连成功！\n")
        self.terminal.attach_channel(channel)
        self._emit_metrics()
        self.connection_state_changed.emit(self.profile.id, True)
        self.status_notice.emit(f"自动重连成功：{self.profile.name}" if was_reconnecting else f"已连接：{self.profile.name}")

        # 第二优先级：后台异步初始化 SFTP，完全不阻塞终端启动
        self._sftp_worker = _SFTPInitWorker(session, self)
        self._sftp_worker.ready.connect(self._on_sftp_ready)
        self._sftp_worker.start()

        # 第三优先级：延后 2.2 秒再执行首次体检采样，避免与登录初始化争抢通道
        if self._health_enabled:
            QTimer.singleShot(2200, self._poll_health)

    def _on_sftp_ready(self, ok: bool) -> None:
        if self._session is None or not self._session.is_connected:
            return
        self.act_quick_upload.setEnabled(ok)
        if ok and self._restore_dir_after_reconnect:
            self._session.initial_dir = self._restore_dir_after_reconnect
            self._restore_dir_after_reconnect = ""
        self.file_manager.attach_session(self._session)
        # 回收 SSH 握手与 SFTP 初始化阶段的临时内存页
        QTimer.singleShot(2600, lambda: trim_process_memory(clear_pixmap_cache=False, run_gc=True))

    def _on_connect_failed(self, err_msg: str) -> None:
        self._set_state_badge("● 连接失败", "StatusOffline")
        self.btn_reconnect.setEnabled(True)
        self.btn_disconnect.setEnabled(False)
        self.act_quick_upload.setEnabled(False)
        self.connection_state_changed.emit(self.profile.id, False)

        # 自动重连期间不弹阻塞式错误窗，平滑进入下一次退避倒计时
        if self._is_auto_reconnecting and not self._manual_disconnect and not self._closing:
            self.terminal.write_notice(f"自动重连失败：{err_msg}\n")
            self._schedule_auto_reconnect(last_err=err_msg)
            return

        self.terminal.write_notice(f"连接失败：{err_msg}\n可点击右上角“重连”重试。\n")
        show_error(self, "连接服务器失败", err_msg)

    def _on_terminal_disconnected(self) -> None:
        if self._closing or self._manual_disconnect:
            return
        if self._reconnect_timer.isActive() or (self._connect_worker is not None and self._connect_worker.isRunning()):
            return
        self._set_state_badge("● 已断开", "StatusOffline")
        self.btn_reconnect.setEnabled(True)
        self.btn_disconnect.setEnabled(False)
        self.act_quick_upload.setEnabled(False)
        self._cleanup_stale_session()
        self.connection_state_changed.emit(self.profile.id, False)
        if self._auto_reconnect:
            self._reconnect_attempts = 0
            self._schedule_auto_reconnect()
            self.status_notice.emit(f"连接已意外断开，即将自动重连：{self.profile.name}")

    def reconnect(self) -> None:
        self._cancel_auto_reconnect()
        self._manual_disconnect = False
        self._restore_dir_after_reconnect = self._last_remote_dir
        self.disconnect_session(silent=True, manual=False)
        self.start_connect(is_auto_reconnect=False)

    def disconnect_session(self, silent: bool = False, manual: bool = True) -> None:
        if manual:
            self._manual_disconnect = True
            self._cancel_auto_reconnect()
        self._cleanup_stale_session()
        self._connected_at = 0.0
        self._prev_cpu = None
        self._set_state_badge("● 已断开", "StatusOffline")
        self.btn_disconnect.setEnabled(False)
        self.act_quick_upload.setEnabled(False)
        self.btn_reconnect.setEnabled(True)
        self.connection_state_changed.emit(self.profile.id, False)
        self._emit_metrics()
        if not silent:
            self.terminal.write_notice("\n已断开与服务器的连接。\n")
            self.status_notice.emit(f"已断开：{self.profile.name}")

    def send_command(self, cmd: str, auto_run: bool = True) -> bool:
        if self._session is None or not self._session.is_connected:
            return False
        target = self._split_terminal if (self._split_terminal is not None and self._split_terminal.canvas.hasFocus()) else self.terminal
        return target.send_command(cmd, auto_run=auto_run)

    def receive_broadcast_input(self, raw_text: str) -> None:
        if self._session is not None and self._session.is_connected:
            self.terminal.send_raw_broadcast(raw_text)

    def _sync_terminal_to_dir(self, remote_dir: str) -> None:
        if not self.send_command(f"cd {shlex.quote(remote_dir)}", auto_run=True):
            show_error(self, "同步失败", "当前终端未连接，无法切换远程目录")
        else:
            self.status_notice.emit(f"终端已进入目录：{remote_dir}")

    def current_metrics_text(self) -> str:
        if self._connected_at > 0 and self._session is not None and self._session.is_connected:
            dur = format_duration_cn(time.time() - self._connected_at)
            return f"窗口 {self._term_cols}×{self._term_rows}  |  时长 {dur}"
        return f"窗口 {self._term_cols}×{self._term_rows}  |  未连接"

    def _emit_metrics(self) -> None:
        self.metrics_changed.emit(self.current_metrics_text())

    def compact_memory(self) -> None:
        """压缩本会话终端历史缓冲，供切换标签或空闲回收时调用。"""
        for tw in self._all_terminals():
            tw.compact_memory()

    def close_session(self) -> None:
        self._closing = True
        self._cancel_auto_reconnect()
        self._duration_timer.stop()
        self._health_timer.stop()
        if self._health_worker is not None and self._health_worker.isRunning():
            self._health_worker.wait(400)
        if self._sftp_worker is not None and self._sftp_worker.isRunning():
            self._sftp_worker.wait(400)
        if self._connect_worker is not None and self._connect_worker.isRunning():
            self._connect_worker.wait(800)
        self.disconnect_session(silent=True, manual=True)
        self.terminal.release_memory()
