"""NShell 旗舰主窗口：一体化无边框 40px 顶栏、线性矢量图标工具组、右侧滑出新建主机抽屉与 6 套内置主题。"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Set, Tuple

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QGuiApplication, QKeySequence, QMouseEvent, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from app.core.memory_utils import trim_process_memory
from app.core.store import CommandSnippet, ConfigStore, ConnectionProfile
from app.ui.hosts_page import HostsHomePage
from app.ui.icon_factory import clear_icon_caches, create_app_icon, create_badge_icon, create_line_icon
from app.ui.theme import UI_THEMES, get_stylesheet, get_theme_tokens

if TYPE_CHECKING:
    from app.core.ssh_engine import RemoteSession
    from app.ui.host_drawer import HostEditorDrawer
    from app.ui.session_tab import SessionTabWidget
    from app.ui.snippet_drawer import SnippetDrawerWidget
    from app.ui.transfer_panel import TransferPanel

if sys.platform == "win32":
    class _WIN_MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p),
            ("message", ctypes.c_uint),
            ("wParam", ctypes.c_size_t),
            ("lParam", ctypes.c_ssize_t),
            ("time", ctypes.c_uint),
            ("pt_x", ctypes.c_long),
            ("pt_y", ctypes.c_long),
        ]


class MainWindow(QMainWindow):
    """NShell 一体化无边框旗舰桌面主窗口。"""

    def __init__(self, store: ConfigStore) -> None:
        super().__init__()
        self._store = store
        self._active_profile_ids: Set[str] = set()
        self._session_tabs: List[SessionTabWidget] = []
        self._broadcast_enabled: bool = False
        self._syncing_move: bool = False
        self._current_theme: str = store.get_settings().ui_theme or "dark"
        self._drag_pos: Optional[QPoint] = None
        self._last_activity_ts: float = time.monotonic()

        # 懒加载重型子面板，大幅削减冷启动内存（首次使用时自动实例化）
        self._host_drawer: Optional[HostEditorDrawer] = None
        self._snippet_drawer: Optional[SnippetDrawerWidget] = None
        self._transfer_panel: Optional[TransferPanel] = None

        self._icon_online = create_badge_icon("server_online", 14)
        self._icon_idle = create_badge_icon("server_idle", 14)

        self.setWindowTitle("NShell")
        self.setWindowIcon(create_app_icon())
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1380, 860)
        self.setMinimumSize(980, 620)

        self._build_ui()
        self._apply_ui_theme(self._current_theme)
        self.reload_connections()
        self._sync_nav_state()

        # 智能空闲内存定时回收（每 25 秒检测：无活跃传输且用户静默时压缩后台终端历史并归还冷页）
        self._idle_mem_timer = QTimer(self)
        self._idle_mem_timer.setInterval(25000)
        self._idle_mem_timer.timeout.connect(self._on_idle_memory_trim)
        self._idle_mem_timer.start()

        # 启动 3.5 秒后静默检查 GitHub Releases 新版本（纯离线/未配置仓库时零开销跳过）
        self._pending_update = None
        self._bg_update_thread = None
        self._update_check_timer = QTimer(self)
        self._update_check_timer.setSingleShot(True)
        self._update_check_timer.timeout.connect(self._maybe_check_updates_silently)
        self._update_check_timer.start(3500)

        # 全局工程快捷键
        self._shortcut_palette = QShortcut(QKeySequence("Ctrl+K"), self)
        self._shortcut_palette.activated.connect(self.open_command_palette)
        self._shortcut_find = QShortcut(QKeySequence("Ctrl+F"), self)
        self._shortcut_find.activated.connect(self._open_current_search)
        self._shortcut_files = QShortcut(QKeySequence("Ctrl+B"), self)
        self._shortcut_files.activated.connect(self._toggle_current_files)
        self._shortcut_split = QShortcut(QKeySequence("Ctrl+\\"), self)
        self._shortcut_split.activated.connect(self._toggle_current_split)
        self._shortcut_close_tab = QShortcut(QKeySequence("Ctrl+W"), self)
        self._shortcut_close_tab.activated.connect(self._close_current_tab)
        self._tab_shortcuts: List[QShortcut] = []
        for idx in range(1, 10):
            sc = QShortcut(QKeySequence(f"Ctrl+{idx}"), self)
            sc.activated.connect(lambda i=idx - 1: self._switch_tab_index(i))
            self._tab_shortcuts.append(sc)

    def _make_bar_divider(self, parent: QWidget) -> QFrame:
        div = QFrame(parent)
        div.setObjectName("BarDivider")
        return div

    def _make_icon_btn(self, tooltip: str, parent: QWidget, obj_name: str = "IconBtn") -> QPushButton:
        btn = QPushButton(parent)
        btn.setObjectName(obj_name)
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIconSize(QSize(15, 15))
        return btn

    def _build_ui(self) -> None:
        self.window_shell = QFrame(self)
        self.window_shell.setObjectName("WindowShell")
        self.setCentralWidget(self.window_shell)
        self._root_layout = QVBoxLayout(self.window_shell)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)
        root_v = self._root_layout

        # 1. 一体化无边框 40px 旗舰顶栏（消灭割裂的 Windows 原生白标题栏）
        self.top_strip = QFrame(self.window_shell)
        self.top_strip.setObjectName("TopTabStrip")
        self.top_strip.setFixedHeight(40)
        ts_layout = QHBoxLayout(self.top_strip)
        ts_layout.setContentsMargins(10, 0, 8, 0)
        ts_layout.setSpacing(4)

        self.btn_brand = QPushButton("NShell", self.top_strip)
        self.btn_brand.setObjectName("BrandBtn")
        self.btn_brand.setIcon(create_app_icon())
        self.btn_brand.setIconSize(QSize(18, 18))
        self.btn_brand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_brand.setToolTip("返回主机控制台 (Ctrl+1)")
        self.btn_brand.clicked.connect(self._go_hosts_page)
        ts_layout.addWidget(self.btn_brand)
        ts_layout.addWidget(self._make_bar_divider(self.top_strip))

        self.tab_bar = QTabBar(self.top_strip)
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setMovable(True)
        self.tab_bar.setUsesScrollButtons(True)
        self.tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        self.tab_bar.tabMoved.connect(self._on_tab_moved)
        self.tab_bar.customContextMenuRequested.connect(self._open_tab_context_menu)
        self.tab_bar.installEventFilter(self)
        self.top_strip.installEventFilter(self)
        ts_layout.addWidget(self.tab_bar)

        self.btn_plus_tab = self._make_icon_btn("新建主机或快速连接已有服务器", self.top_strip)
        self.btn_plus_tab.clicked.connect(self._open_plus_menu)
        ts_layout.addWidget(self.btn_plus_tab)
        ts_layout.addStretch(1)

        # 精致小巧的 Ctrl+K 速搜触发胶囊
        self.btn_palette = QPushButton("  速搜   Ctrl+K", self.top_strip)
        self.btn_palette.setObjectName("CmdTrigger")
        self.btn_palette.setFixedWidth(124)
        self.btn_palette.setIconSize(QSize(13, 13))
        self.btn_palette.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_palette.setToolTip("全局命令面板：秒搜主机、指令，或直接输入 user@ip 回车直连 (Ctrl+K)")
        self.btn_palette.clicked.connect(self.open_command_palette)

        # 克制的线性矢量图标工具组（告别满排中文按钮堆砌）
        self.btn_snippets = self._make_icon_btn("展开/收起常用指令库", self.top_strip)
        self.btn_snippets.clicked.connect(self._toggle_snippet_drawer)
        self.nav_snippets = self.btn_snippets

        self.btn_broadcast = self._make_icon_btn("多机同步输入（实时群发到全部在线主机）", self.top_strip)
        self.btn_broadcast.clicked.connect(self._toggle_broadcast_mode)

        self.btn_batch = self._make_icon_btn("多机并发巡检与同屏对比", self.top_strip)
        self.btn_batch.clicked.connect(lambda: self.open_batch_inspect_dialog())

        self.btn_transfers = self._make_icon_btn("SFTP 传输队列与历史记录", self.top_strip)
        self.btn_transfers.clicked.connect(self._open_transfer_history)

        self.btn_theme = self._make_icon_btn("切换内置主题（深空黑曜 / 钛金纯白 / 午夜琥珀等 6 套）", self.top_strip)
        self.btn_theme.clicked.connect(self._open_theme_menu)
        self.nav_theme = self.btn_theme

        self.btn_settings = self._make_icon_btn("系统设置（配色、高亮规则、右键行为、归档与自动重连）", self.top_strip)
        self.btn_settings.clicked.connect(self.open_settings_dialog)

        # 原生感自定义窗口控制按钮（最小化 / 最大化 / 关闭）
        self.btn_win_min = self._make_icon_btn("最小化", self.top_strip, "WinCtrlBtn")
        self.btn_win_min.clicked.connect(self.showMinimized)

        self.btn_win_max = self._make_icon_btn("最大化 / 还原", self.top_strip, "WinCtrlBtn")
        self.btn_win_max.clicked.connect(self._toggle_maximize)

        self.btn_win_close = self._make_icon_btn("关闭窗口", self.top_strip, "WinCloseBtn")
        self.btn_win_close.clicked.connect(self.close)

        ts_layout.addWidget(self.btn_palette)
        ts_layout.addSpacing(2)
        ts_layout.addWidget(self.btn_snippets)
        ts_layout.addWidget(self.btn_broadcast)
        ts_layout.addWidget(self.btn_batch)
        ts_layout.addWidget(self.btn_transfers)
        ts_layout.addWidget(self.btn_theme)
        ts_layout.addWidget(self.btn_settings)
        ts_layout.addWidget(self._make_bar_divider(self.top_strip))
        ts_layout.addWidget(self.btn_win_min)
        ts_layout.addWidget(self.btn_win_max)
        ts_layout.addWidget(self.btn_win_close)
        root_v.addWidget(self.top_strip)

        # 2. 多机同步广播提示横幅
        self.broadcast_banner = QFrame(self.window_shell)
        self.broadcast_banner.setObjectName("BroadcastBanner")
        self.broadcast_banner.setFixedHeight(32)
        bb = QHBoxLayout(self.broadcast_banner)
        bb.setContentsMargins(14, 0, 10, 0)
        self.lbl_broadcast_info = QLabel("多机同步输入已开启", self.broadcast_banner)
        btn_stop_bc = QPushButton("关闭同步", self.broadcast_banner)
        btn_stop_bc.setObjectName("MiniDanger")
        btn_stop_bc.clicked.connect(lambda: self._set_broadcast_mode(False))
        bb.addWidget(self.lbl_broadcast_info)
        bb.addStretch()
        bb.addWidget(btn_stop_bc)
        self.broadcast_banner.setVisible(False)
        root_v.addWidget(self.broadcast_banner)

        # 2b. 非侵入式新版本更新横幅（仅在后台发现 GitHub Releases 新版本时显示）
        self.update_banner = QFrame(self.window_shell)
        self.update_banner.setObjectName("BroadcastBanner")
        self.update_banner.setFixedHeight(32)
        ub = QHBoxLayout(self.update_banner)
        ub.setContentsMargins(14, 0, 10, 0)
        self.lbl_update_info = QLabel("发现新版本", self.update_banner)
        btn_view_upd = QPushButton("查看并更新", self.update_banner)
        btn_view_upd.setObjectName("MiniPrimary")
        btn_view_upd.clicked.connect(self._open_pending_update_dialog)
        btn_skip_upd = QPushButton("稍后", self.update_banner)
        btn_skip_upd.setObjectName("GhostButton")
        btn_skip_upd.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub.addWidget(self.lbl_update_info)
        ub.addStretch()
        ub.addWidget(btn_view_upd)
        ub.addWidget(btn_skip_upd)
        self.update_banner.setVisible(False)
        root_v.addWidget(self.update_banner)

        # 3. 底部状态指标标签（在 addTab 之前初始化，避免信号触发竞态）
        self.lbl_metrics = QLabel("就绪", self)
        self.lbl_metrics.setObjectName("MonoMuted")
        self.statusBar().addPermanentWidget(self.lbl_metrics)
        self.statusBar().showMessage("就绪 · Ctrl+K 速搜 · Ctrl+B 切换文件栏 · Ctrl+\\ 同页分屏 · Ctrl+W 关闭标签")

        # 4. 主体区域：堆叠页 + 右侧按需懒加载的常用指令抽屉
        self._body_widget = QWidget(self.window_shell)
        self._body_layout = QHBoxLayout(self._body_widget)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(0)

        self.stack = QStackedWidget(self._body_widget)

        self.hosts_page = HostsHomePage(self)
        self.hosts_page.new_host_requested.connect(self.open_new_connection_dialog)
        self.hosts_page.quick_connect_requested.connect(self.open_quick_connect_dialog)
        self.hosts_page.batch_inspect_requested.connect(lambda: self.open_batch_inspect_dialog())
        self.hosts_page.command_palette_requested.connect(self.open_command_palette)
        self.hosts_page.import_ssh_config_requested.connect(self.import_ssh_config)
        self.hosts_page.import_backup_requested.connect(self.import_encrypted_backup)
        self.hosts_page.export_backup_requested.connect(self.export_encrypted_backup)
        self.hosts_page.connect_profile_requested.connect(self.connect_or_focus_session)
        self.hosts_page.new_tab_profile_requested.connect(self.open_session)
        self.hosts_page.edit_profile_requested.connect(self._edit_connection)
        self.hosts_page.duplicate_profile_requested.connect(self._duplicate_connection)
        self.hosts_page.pin_profile_requested.connect(self._toggle_pin_connection)
        self.hosts_page.delete_profile_requested.connect(self._delete_connection)

        self.stack.addWidget(self.hosts_page)
        self.tab_bar.addTab("主机库")

        self._body_layout.addWidget(self.stack, 1)
        root_v.addWidget(self._body_widget, 1)

    # ---------- 懒加载重型子组件（削减冷启动私有提交内存 ~40+ MB） ----------

    @property
    def host_drawer(self) -> HostEditorDrawer:
        if self._host_drawer is None:
            from app.ui.host_drawer import HostEditorDrawer

            drawer = HostEditorDrawer(self._store, self.window_shell)
            drawer.saved.connect(self._on_drawer_host_saved)
            drawer.closed.connect(self._schedule_idle_trim)
            self._host_drawer = drawer
        return self._host_drawer

    def _ensure_snippet_drawer(self) -> SnippetDrawerWidget:
        if self._snippet_drawer is None:
            from app.ui.snippet_drawer import SnippetDrawerWidget

            drawer = SnippetDrawerWidget(self._body_widget)
            drawer.setVisible(False)
            drawer.add_requested.connect(self._add_snippet)
            drawer.close_requested.connect(lambda: self._set_snippet_drawer_visible(False))
            drawer.run_requested.connect(lambda s: self._send_snippet(s, auto_run=True))
            drawer.fill_requested.connect(lambda s: self._send_snippet(s, auto_run=False))
            drawer.broadcast_requested.connect(self._broadcast_snippet)
            drawer.edit_requested.connect(self._edit_snippet)
            drawer.delete_requested.connect(self._delete_snippet)
            drawer.set_snippets(self._store.list_snippets())
            self._body_layout.addWidget(drawer)
            self._snippet_drawer = drawer
        return self._snippet_drawer

    @property
    def snippet_drawer(self) -> SnippetDrawerWidget:
        return self._ensure_snippet_drawer()

    @property
    def transfer_panel(self) -> TransferPanel:
        if self._transfer_panel is None:
            from app.ui.transfer_panel import TransferPanel

            panel = TransferPanel(self.window_shell)
            self._root_layout.addWidget(panel)
            self._transfer_panel = panel
        return self._transfer_panel

    def _is_session_tab(self, widget: Optional[QWidget]) -> bool:
        return widget is not None and widget in self._session_tabs

    def _schedule_idle_trim(self, delay_ms: int = 350) -> None:
        QTimer.singleShot(delay_ms, lambda: trim_process_memory(clear_pixmap_cache=False, run_gc=True))

    def _on_idle_memory_trim(self) -> None:
        if not self.isVisible():
            return
        if self._transfer_panel is not None and self._transfer_panel.has_active_transfers():
            return
        # 若用户刚刚在操作界面（5 秒内），推迟到下次周期避免微卡顿
        if (time.monotonic() - self._last_activity_ts) < 5.0:
            return
        cur = self.stack.currentWidget()
        for tab in self._session_tabs:
            if tab is not cur:
                tab.compact_memory()
        trim_process_memory(clear_pixmap_cache=False, run_gc=True)

    # ---------- 无边框窗口边缘缩放（Windows 原生 WM_NCHITTEST）与顶栏拖拽 ----------

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = _WIN_MSG.from_address(int(message))
                if msg.message == 0x0084 and not self.isMaximized():  # WM_NCHITTEST
                    x_phys = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y_phys = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    dpr = self.devicePixelRatioF() or 1.0
                    pos = self.mapFromGlobal(QPoint(int(round(x_phys / dpr)), int(round(y_phys / dpr))))
                    bw = 6
                    w, h = self.width(), self.height()
                    left = pos.x() < bw
                    right = pos.x() > w - bw
                    top = pos.y() < bw
                    bottom = pos.y() > h - bw
                    if top and left:
                        return True, 13  # HTTOPLEFT
                    if top and right:
                        return True, 14  # HTTOPRIGHT
                    if bottom and left:
                        return True, 16  # HTBOTTOMLEFT
                    if bottom and right:
                        return True, 17  # HTBOTTOMRIGHT
                    if left:
                        return True, 10  # HTLEFT
                    if right:
                        return True, 11  # HTRIGHT
                    if top:
                        return True, 12  # HTTOP
                    if bottom:
                        return True, 15  # HTBOTTOM
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self._refresh_chrome_icons()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._host_drawer is not None and self._host_drawer.isVisible():
            self._host_drawer.setGeometry(self.window_shell.rect())

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._last_activity_ts = time.monotonic()
        if hasattr(self, "tab_bar") and obj is self.tab_bar and event.type() == QEvent.Type.MouseButtonRelease:
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.MiddleButton:
                idx = self.tab_bar.tabAt(event.position().toPoint())
                if idx > 0:
                    self._close_tab_at(idx)
                    return True
        if obj is self.top_strip:
            et = event.type()
            if et == QEvent.Type.MouseButtonDblClick and isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                child = self.top_strip.childAt(event.position().toPoint())
                if child is None:
                    self._toggle_maximize()
                    return True
            elif et == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                child = self.top_strip.childAt(event.position().toPoint())
                if child is None:
                    wh = self.windowHandle()
                    if wh is not None and wh.startSystemMove():
                        return True
                    self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                    return True
            elif et == QEvent.Type.MouseMove and self._drag_pos is not None and isinstance(event, QMouseEvent):
                if event.buttons() & Qt.MouseButton.LeftButton:
                    self.move(event.globalPosition().toPoint() - self._drag_pos)
                    return True
            elif et == QEvent.Type.MouseButtonRelease:
                self._drag_pos = None
        return super().eventFilter(obj, event)

    def _refresh_chrome_icons(self) -> None:
        t = get_theme_tokens(self._current_theme)
        ic = t["icon_color"]
        act = t["icon_active"]

        snip_vis = self._snippet_drawer is not None and self._snippet_drawer.isVisible()
        self.tab_bar.setTabIcon(0, create_line_icon("hosts", act if self.tab_bar.currentIndex() == 0 else ic, 13))
        self.btn_plus_tab.setIcon(create_line_icon("plus", ic, 14))
        self.btn_palette.setIcon(create_line_icon("search", ic, 13))
        self.btn_snippets.setIcon(create_line_icon("snippets", act if snip_vis else ic, 15))
        self.btn_broadcast.setIcon(create_line_icon("broadcast", act if self._broadcast_enabled else ic, 15))
        self.btn_batch.setIcon(create_line_icon("batch", ic, 15))
        self.btn_transfers.setIcon(create_line_icon("transfer", ic, 15))
        self.btn_theme.setIcon(create_line_icon("theme", ic, 15))
        self.btn_settings.setIcon(create_line_icon("settings", ic, 15))
        self.btn_win_min.setIcon(create_line_icon("win_min", ic, 13))
        self.btn_win_max.setIcon(create_line_icon("win_restore" if self.isMaximized() else "win_max", ic, 12))
        self.btn_win_close.setIcon(create_line_icon("win_close", ic, 13))

    # ---------- 标签栏拖拽排序与右键菜单 ----------

    def _on_tab_moved(self, from_idx: int, to_idx: int) -> None:
        if self._syncing_move:
            return
        if from_idx == 0 or to_idx == 0:
            self._syncing_move = True
            self.tab_bar.moveTab(to_idx, from_idx)
            self._syncing_move = False
            return
        widget = self.stack.widget(from_idx)
        if widget is not None:
            self.stack.removeWidget(widget)
            self.stack.insertWidget(to_idx, widget)
            self.stack.setCurrentIndex(self.tab_bar.currentIndex())

    def _open_tab_context_menu(self, pos) -> None:
        idx = self.tab_bar.tabAt(pos)
        if idx <= 0:
            return
        widget = self.stack.widget(idx)
        if not self._is_session_tab(widget):
            return
        menu = QMenu(self)
        act_clone = menu.addAction("克隆当前会话（新开标签）")
        act_clone.triggered.connect(lambda: self.open_session(widget.profile))
        act_reconn = menu.addAction("重新连接")
        act_reconn.triggered.connect(widget.reconnect)
        act_copy = menu.addAction("复制主机地址")
        act_copy.triggered.connect(lambda: QGuiApplication.clipboard().setText(f"{widget.profile.username}@{widget.profile.host}:{widget.profile.port}"))
        menu.addSeparator()
        act_close_others = menu.addAction("关闭其他会话标签")
        act_close_others.triggered.connect(lambda: self._close_other_tabs(widget))
        act_close = menu.addAction("关闭当前标签")
        act_close.triggered.connect(lambda: self._close_tab_widget(widget))
        menu.exec(self.tab_bar.mapToGlobal(pos))

    def _close_other_tabs(self, keep_widget: SessionTabWidget) -> None:
        for i in range(self.stack.count() - 1, 0, -1):
            if self.stack.widget(i) is not keep_widget:
                self._close_tab_at(i)

    def _open_plus_menu(self) -> None:
        menu = QMenu(self)
        act_new = menu.addAction("新建并保存主机...")
        act_new.triggered.connect(self.open_new_connection_dialog)
        act_quick = menu.addAction("快速临时连接...")
        act_quick.triggered.connect(self.open_quick_connect_dialog)
        profiles = self._store.list_connections()
        if profiles:
            menu.addSeparator()
            for p in profiles[:10]:
                act = menu.addAction(f"{p.name}（{p.host}）")
                act.triggered.connect(lambda _=False, prof=p: self.connect_or_focus_session(prof))
        menu.exec(self.btn_plus_tab.mapToGlobal(self.btn_plus_tab.rect().bottomLeft()))

    # ---------- 全局 Ctrl+K 秒搜指令板 ----------

    def open_command_palette(self) -> None:
        from app.ui.command_palette import CommandPaletteDialog, PaletteEntry
        from app.ui.dialogs import AboutDialog

        entries: List[PaletteEntry] = []
        for p in self._store.list_connections():
            online = p.id in self._active_profile_ids
            tag = "在线主机" if online else "主机"
            entries.append(
                PaletteEntry(
                    category=tag,
                    title=p.name,
                    subtitle=f"{p.username}@{p.host}:{p.port} · {p.group}",
                    search_key=f"{p.name} {p.host} {p.username} {p.group} {p.remark}",
                    action=lambda prof=p: self.connect_or_focus_session(prof),
                )
            )
        for s in self._store.list_snippets():
            entries.append(
                PaletteEntry(
                    category="指令",
                    title=s.name,
                    subtitle=s.remark or s.command,
                    search_key=f"{s.name} {s.group} {s.command} {s.remark}",
                    action=lambda snip=s: self._send_snippet(snip, auto_run=True),
                )
            )
        quick_actions = [
            ("功能", "新建服务器主机", "右侧滑出新建抽屉，光标直达服务器地址", "新建 主机 添加", self.open_new_connection_dialog),
            ("功能", "快速临时连接", "直接输入地址密码秒连", "快速 临时 连接", self.open_quick_connect_dialog),
            ("功能", "多机并发巡检", "一条指令并发巡检全部在线主机", "多机 群发 巡检 对比", lambda: self.open_batch_inspect_dialog()),
            ("功能", "当前页左右双终端分屏", "同机复用连接秒开第二个终端 (Ctrl+\\)", "分屏 双终端 左右", self._split_current_h),
            ("功能", "打开端口转发隧道管理", "本地端口映射访问内网服务", "隧道 端口转发 映射", self._open_current_tunnel),
            ("功能", "搜索当前终端内容 (Ctrl+F)", "在当前终端完整历史输出中快速检索并前后跳转", "搜索 查找 find ctrl+f 日志", self._open_current_search),
            ("功能", "打开会话归档日志目录", "回溯已自动落盘的会话操作与输出日志", "日志 归档 审计 回溯", self._open_archive_log_dir),
            ("功能", "从本机 SSH Config 导入主机", "自动解析 ~/.ssh/config 与 ProxyJump 跳板机", "导入 ssh config", self.import_ssh_config),
            ("功能", "导出 NShell 加密配置备份", "使用独立口令加密导出主机、指令与高亮规则", "导出 备份 分享", self.export_encrypted_backup),
            ("功能", "导入 NShell 加密配置备份", "解密合并导入跨机或团队共享的配置包", "导入 备份 恢复", self.import_encrypted_backup),
            ("功能", "打开系统设置", "配置皮肤、终端配色、右键复制、自定义高亮规则与安全护盾", "设置 配置 主题 右键 高亮", self.open_settings_dialog),
            ("功能", "检查软件更新", "连接 GitHub Releases 检查并自动下载安装最新版本", "更新 升级 版本 update release", self.check_for_updates_interactive),
            ("功能", "关于 NShell", "查看产品说明与全部快捷键", "关于 说明 帮助", lambda: AboutDialog(self, self._store.get_settings().update_repo).exec()),
        ]
        for cat, title, sub, skey, fn in quick_actions:
            entries.append(PaletteEntry(cat, title, sub, skey, fn))

        dlg = CommandPaletteDialog(self, entries, on_direct_connect=self._quick_connect_prefilled)
        geo = self.geometry()
        dlg.move(geo.center().x() - dlg.width() // 2, geo.top() + 86)
        dlg.exec()
        self._schedule_idle_trim()

    def _quick_connect_prefilled(self, username: str, host: str, port: int) -> None:
        prefill = ConnectionProfile(username=username, host=host, port=port)
        self.host_drawer.open_for(profile=prefill, quick_mode=True)

    def _open_current_search(self) -> None:
        cur = self.stack.currentWidget()
        if self._is_session_tab(cur):
            cur.open_search()
        else:
            self.hosts_page.inp_search.setFocus()
            self.hosts_page.inp_search.selectAll()

    def _open_archive_log_dir(self) -> None:
        log_dir = self._store.get_effective_log_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir)))

    def _split_current_h(self) -> None:
        cur = self.stack.currentWidget()
        if self._is_session_tab(cur):
            cur.open_split_terminal(Qt.Orientation.Horizontal)
        else:
            from app.ui.dialogs import show_warning

            show_warning(self, "无活跃会话", "请先进入一个服务器终端标签页后再分屏")

    def _toggle_current_split(self) -> None:
        cur = self.stack.currentWidget()
        if self._is_session_tab(cur):
            cur.toggle_split_terminal()

    def _close_current_tab(self) -> None:
        idx = self.tab_bar.currentIndex()
        if idx > 0:
            self._close_tab_at(idx)

    def _switch_tab_index(self, idx: int) -> None:
        if 0 <= idx < self.tab_bar.count():
            self.tab_bar.setCurrentIndex(idx)

    def _open_current_tunnel(self) -> None:
        cur = self.stack.currentWidget()
        if self._is_session_tab(cur):
            cur.open_tunnel_dialog()
        else:
            from app.ui.dialogs import show_warning

            show_warning(self, "无活跃会话", "请先连接并切换到一个服务器标签页后再配置端口隧道")

    # ---------- 6 套内置主题一键切换 ----------

    def _open_theme_menu(self) -> None:
        menu = QMenu(self)
        cur_theme = self._current_theme
        for idx, (key, item) in enumerate(UI_THEMES.items()):
            if idx == 3:
                menu.addSeparator()
            act = menu.addAction(item["label"])
            act.setCheckable(True)
            act.setChecked(key == cur_theme)
            act.triggered.connect(lambda _=False, k=key: self._select_ui_theme(k))
        menu.exec(self.btn_theme.mapToGlobal(self.btn_theme.rect().bottomLeft()))

    def _select_ui_theme(self, theme_key: str) -> None:
        settings = self._store.get_settings()
        settings.ui_theme = theme_key
        self._store.save_settings(settings)
        self._apply_ui_theme(theme_key)
        self._sync_nav_state()

    def _toggle_theme(self) -> None:
        order = ["dark", "light", "amber"]
        nxt = order[(order.index(self._current_theme) + 1) % len(order)] if self._current_theme in order else "dark"
        self._select_ui_theme(nxt)

    def _apply_ui_theme(self, theme_name: str) -> None:
        self._current_theme = theme_name if theme_name in UI_THEMES else "dark"
        clear_icon_caches()
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_stylesheet(self._current_theme))
        self._refresh_chrome_icons()
        if hasattr(self, "hosts_page"):
            self.hosts_page.apply_theme(self._current_theme)
        for tab in self._session_tabs:
            tab.apply_ui_theme(self._current_theme)

    # ---------- 导航与广播 ----------

    def _set_nav_active(self, btn: QWidget, active: bool) -> None:
        btn.setProperty("active", "true" if active else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _sync_nav_state(self) -> None:
        if not hasattr(self, "lbl_metrics"):
            return
        cur = self.stack.currentWidget()
        if self._is_session_tab(cur):
            self.lbl_metrics.setText(cur.current_metrics_text())
        else:
            total = len(self._store.list_connections())
            online = len(self._active_profile_ids)
            self.lbl_metrics.setText(f"主机 {total} 台 · 在线 {online} 台")
        snip_vis = self._snippet_drawer is not None and self._snippet_drawer.isVisible()
        self._set_nav_active(self.btn_snippets, snip_vis)
        self._set_nav_active(self.btn_broadcast, self._broadcast_enabled)
        self._refresh_chrome_icons()

    def _go_hosts_page(self) -> None:
        self.tab_bar.setCurrentIndex(0)
        self._sync_nav_state()

    def _toggle_current_files(self) -> None:
        cur = self.stack.currentWidget()
        if self._is_session_tab(cur):
            cur.toggle_file_panel()
            self._sync_nav_state()
        else:
            self.statusBar().showMessage("请先连接并打开一台服务器后再浏览远程文件")

    def _set_snippet_drawer_visible(self, visible: bool) -> None:
        if visible:
            self._ensure_snippet_drawer().setVisible(True)
        elif self._snippet_drawer is not None:
            self._snippet_drawer.setVisible(False)
            self._schedule_idle_trim()
        self._sync_nav_state()

    def _toggle_snippet_drawer(self) -> None:
        currently_vis = self._snippet_drawer is not None and self._snippet_drawer.isVisible()
        self._set_snippet_drawer_visible(not currently_vis)

    def _connected_sessions(self) -> List[Tuple[str, RemoteSession]]:
        res: List[Tuple[str, RemoteSession]] = []
        for t in self._session_tabs:
            if t._session is not None and t._session.is_connected:
                label = f"{t.profile.name}（{t.profile.host}）"
                res.append((label, t._session))
        return res

    def _toggle_broadcast_mode(self) -> None:
        self._set_broadcast_mode(not self._broadcast_enabled)

    def _set_broadcast_mode(self, enabled: bool) -> None:
        if enabled:
            online_cnt = len(self._connected_sessions())
            if online_cnt < 2:
                from app.ui.dialogs import show_warning

                show_warning(self, "在线主机不足", "当前在线服务器少于 2 台；请至少同时连接两台主机后再开启多机同步输入。")
                return
            self._broadcast_enabled = True
            self.lbl_broadcast_info.setText(f"多机同步输入已开启：您在当前终端敲入的指令将实时同步到全部 {online_cnt} 台在线主机")
            self.broadcast_banner.setVisible(True)
            self.statusBar().showMessage("已开启多机同步输入广播模式")
        else:
            self._broadcast_enabled = False
            self.broadcast_banner.setVisible(False)
            self.statusBar().showMessage("已关闭多机同步输入广播模式")
        self._sync_nav_state()

    def _on_terminal_input_broadcast(self, source_tab: SessionTabWidget, raw_text: str) -> None:
        if not self._broadcast_enabled or not raw_text:
            return
        for t in self._session_tabs:
            if t is not source_tab:
                t.receive_broadcast_input(raw_text)

    def open_batch_inspect_dialog(self, initial_cmd: str = "", title: str = "") -> None:
        from app.ui.dialogs import BatchInspectDialog, show_warning

        sessions = self._connected_sessions()
        if not sessions:
            show_warning(self, "暂无在线主机", "请先至少连接一台服务器后再使用多机并发巡检功能。")
            return
        dlg = BatchInspectDialog(self, sessions, initial_command=initial_cmd, command_title=title)
        dlg.exec()
        self._schedule_idle_trim()

    def _open_transfer_history(self) -> None:
        self.transfer_panel.open_history_dialog()

    # ---------- 主机管理（右侧滑出抽屉，焦点直达服务器地址） ----------

    def reload_connections(self) -> None:
        profiles = self._store.list_connections()
        self.hosts_page.set_data(profiles, self._active_profile_ids)
        self._sync_nav_state()

    def _on_drawer_host_saved(self, prof: ConnectionProfile, connect_now: bool) -> None:
        self.reload_connections()
        self.statusBar().showMessage(f"已保存主机：{prof.name}")
        if connect_now:
            self.open_session(prof)

    def open_new_connection_dialog(self) -> None:
        self.host_drawer.open_for(profile=None, quick_mode=False, default_group=self.hosts_page.current_group_filter())

    def open_quick_connect_dialog(self) -> None:
        self.host_drawer.open_for(profile=None, quick_mode=True)

    def _edit_connection(self, prof: ConnectionProfile) -> None:
        fresh = self._store.get_connection(prof.id) or prof
        self.host_drawer.open_for(profile=fresh, quick_mode=False)

    def _duplicate_connection(self, prof: ConnectionProfile) -> None:
        fresh = self._store.get_connection(prof.id) or prof
        cloned = replace(fresh, id="", name=f"{fresh.name}（副本）", last_connected_at="", created_at="", updated_at="")
        try:
            self._store.save_connection(cloned)
            self.reload_connections()
            self.statusBar().showMessage(f"已复制主机：{cloned.name}")
        except Exception as exc:
            from app.ui.dialogs import show_error

            show_error(self, "复制失败", str(exc))

    def _toggle_pin_connection(self, prof: ConnectionProfile) -> None:
        fresh = self._store.get_connection(prof.id) or prof
        fresh.pinned = not fresh.pinned
        self._store.save_connection(fresh)
        self.reload_connections()

    def _delete_connection(self, prof: ConnectionProfile) -> None:
        from app.ui.dialogs import show_confirm

        if not show_confirm(self, "删除主机确认", f"确定删除服务器主机“{prof.name}”吗？", "确认删除"):
            return
        self._store.delete_connection(prof.id)
        self.reload_connections()
        self.statusBar().showMessage(f"已删除主机：{prof.name}")

    # ---------- 卡片式常用指令管理 ----------

    def reload_snippets(self) -> None:
        if self._snippet_drawer is not None:
            self._snippet_drawer.set_snippets(self._store.list_snippets())

    def _add_snippet(self) -> None:
        from app.ui.dialogs import SnippetDialog

        dlg = SnippetDialog(self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self._store.save_snippet(dlg.build_snippet())
            self.reload_snippets()
            self.statusBar().showMessage("已新增常用指令")

    def _edit_snippet(self, snip: CommandSnippet) -> None:
        from app.ui.dialogs import SnippetDialog

        dlg = SnippetDialog(self, snippet=snip)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self._store.save_snippet(dlg.build_snippet())
            self.reload_snippets()
            self.statusBar().showMessage(f"已更新指令：{snip.name}")

    def _delete_snippet(self, snip: CommandSnippet) -> None:
        from app.ui.dialogs import show_confirm

        if show_confirm(self, "删除指令确认", f"确定删除常用指令“{snip.name}”吗？", "确认删除"):
            self._store.delete_snippet(snip.id)
            self.reload_snippets()

    def _resolve_snippet_command(self, snip: CommandSnippet) -> Optional[str]:
        from app.core.smart_features import extract_template_params
        from app.ui.dialogs import TemplateParamsDialog

        params = extract_template_params(snip.command)
        if not params:
            return snip.command
        dlg = TemplateParamsDialog(self, snip.name, snip.command, params)
        if dlg.exec() == dlg.DialogCode.Accepted:
            return dlg.rendered_command()
        return None

    def _send_snippet(self, snip: CommandSnippet, auto_run: bool = True) -> None:
        from app.ui.dialogs import show_warning

        cur_widget = self.stack.currentWidget()
        if not self._is_session_tab(cur_widget):
            show_warning(self, "无活跃会话", "请先打开并切换到一个远程终端标签页后再执行指令")
            return
        final_cmd = self._resolve_snippet_command(snip)
        if final_cmd is None:
            return
        run_flag = snip.auto_run if auto_run else False
        if cur_widget.send_command(final_cmd, auto_run=run_flag):
            self.statusBar().showMessage(f"已{'执行' if run_flag else '填充'}指令：{snip.name}")
        else:
            show_warning(self, "发送失败", "当前终端尚未处于已连接状态")

    def _broadcast_snippet(self, snip: CommandSnippet) -> None:
        final_cmd = self._resolve_snippet_command(snip)
        if final_cmd is None:
            return
        self.open_batch_inspect_dialog(initial_cmd=final_cmd, title=snip.name)

    # ---------- 多标签会话管理 ----------

    def connect_or_focus_session(self, profile: ConnectionProfile) -> SessionTabWidget:
        if profile.id:
            for tab in self._session_tabs:
                if tab.profile.id == profile.id and tab._session is not None and tab._session.is_connected:
                    idx = self.stack.indexOf(tab)
                    if idx >= 0:
                        self.tab_bar.setCurrentIndex(idx)
                        return tab
        return self.open_session(profile)

    def open_session(self, profile: ConnectionProfile) -> SessionTabWidget:
        from app.ui.session_tab import SessionTabWidget

        fresh = self._store.get_connection(profile.id) if profile.id else profile
        if fresh is None:
            fresh = profile
        tab = SessionTabWidget(fresh, self._store, self.transfer_panel, self)
        tab.apply_ui_theme(self._current_theme)
        tab.connection_state_changed.connect(lambda pid, ok, t=tab: self._on_session_state_changed(pid, ok, t))
        tab.status_notice.connect(self.statusBar().showMessage)
        tab.metrics_changed.connect(lambda text, t=tab: self._on_tab_metrics(t, text))
        tab.terminal_input_broadcast.connect(self._on_terminal_input_broadcast)
        self._session_tabs.append(tab)

        self.stack.addWidget(tab)
        idx = self.tab_bar.addTab(self._icon_idle, fresh.name or fresh.host)
        close_btn = QPushButton("×", self.tab_bar)
        close_btn.setObjectName("TabCloseBtn")
        close_btn.setFixedSize(18, 18)
        close_btn.setToolTip("关闭此会话标签（也支持鼠标中键关闭）")
        close_btn.clicked.connect(lambda _=False, t=tab: self._close_tab_widget(t))
        self.tab_bar.setTabButton(idx, QTabBar.ButtonPosition.RightSide, close_btn)
        self.tab_bar.setCurrentIndex(idx)
        self._sync_nav_state()
        return tab

    def _close_tab_widget(self, tab: SessionTabWidget) -> None:
        idx = self.stack.indexOf(tab)
        if idx > 0:
            self._close_tab_at(idx)

    def _on_tab_metrics(self, tab: SessionTabWidget, text: str) -> None:
        if self.stack.currentWidget() is tab:
            self.lbl_metrics.setText(text)

    def _on_tab_changed(self, index: int) -> None:
        prev = self.stack.currentWidget()
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
        if self._is_session_tab(prev) and prev is not self.stack.currentWidget():
            prev.compact_memory()
        self._sync_nav_state()

    def _on_session_state_changed(self, profile_id: str, connected: bool, tab: SessionTabWidget) -> None:
        idx = self.stack.indexOf(tab)
        if idx >= 0:
            self.tab_bar.setTabIcon(idx, self._icon_online if connected else self._icon_idle)
        if profile_id:
            if connected:
                self._active_profile_ids.add(profile_id)
            else:
                still_active = any(
                    t.profile.id == profile_id and t._session is not None and t._session.is_connected
                    for t in self._session_tabs
                )
                if not still_active:
                    self._active_profile_ids.discard(profile_id)
            self.reload_connections()
        if self._broadcast_enabled and len(self._connected_sessions()) < 2:
            self._set_broadcast_mode(False)

    def _close_tab_at(self, index: int) -> None:
        if index <= 0 or index >= self.stack.count():
            return
        widget = self.stack.widget(index)
        if self._is_session_tab(widget):
            widget.close_session()
            if widget in self._session_tabs:
                self._session_tabs.remove(widget)
            self.stack.removeWidget(widget)
            widget.deleteLater()
        self.tab_bar.removeTab(index)
        self._sync_nav_state()
        QTimer.singleShot(250, lambda: trim_process_memory(clear_pixmap_cache=True, run_gc=True))

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                for tab in self._session_tabs:
                    tab.compact_memory()
                trim_process_memory(clear_pixmap_cache=True, run_gc=True)
            else:
                self._refresh_chrome_icons()
        super().changeEvent(event)

    def open_settings_dialog(self) -> None:
        from app.ui.dialogs import SettingsDialog, show_info

        dlg = SettingsDialog(self, self._store)
        if dlg.exec() == dlg.DialogCode.Accepted:
            saved = self._store.save_settings(dlg.build_settings())
            self._store.save_highlight_rules(dlg.collect_highlight_rules())
            self._apply_ui_theme(saved.ui_theme)
            for tab in self._session_tabs:
                tab.apply_settings(saved)
                tab.apply_layout_mode(saved.default_layout)
            show_info(self, "设置已保存", "系统设置与自定义高亮规则已更新并立即生效。")
        self._schedule_idle_trim()

    def import_ssh_config(self) -> None:
        from app.ui.dialogs import show_error, show_info

        default_ssh = Path.home() / ".ssh" / "config"
        start_dir = str(default_ssh if default_ssh.exists() else Path.home())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择本机 SSH Config 文件",
            start_dir,
            "SSH 配置文件 (*)",
        )
        if not file_path:
            return
        try:
            imported, skipped = self._store.import_ssh_config_file(Path(file_path))
            self.reload_connections()
            show_info(
                self,
                "导入完成",
                f"成功导入 {imported} 台主机配置（自动跳过 {skipped} 台重复主机）。\n"
                "已自动识别私钥路径与 ProxyJump 跳板机关系。",
            )
            self.statusBar().showMessage(f"已从 SSH Config 导入 {imported} 台主机")
        except Exception as exc:
            show_error(self, "导入失败", str(exc))

    def export_encrypted_backup(self) -> None:
        from app.ui.dialogs import ask_passphrase_dialog, show_error, show_info

        pwd, ok = ask_passphrase_dialog(
            self,
            "导出加密配置备份",
            "请为本次导出的备份文件设置独立保护口令（跨电脑恢复或团队共享时需凭此口令解密）：",
            confirm=True,
        )
        if not ok:
            return
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存 NShell 加密备份文件",
            str(Path.home() / "NShell配置备份.nshell"),
            "NShell 加密备份 (*.nshell);;所有文件 (*)",
        )
        if not save_path:
            return
        try:
            bundle = self._store.export_encrypted_bundle(pwd)
            Path(save_path).write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
            show_info(self, "导出成功", f"已将全部主机、常用指令与高亮规则加密保存至：\n{save_path}")
            self.statusBar().showMessage(f"已导出加密备份：{save_path}")
        except Exception as exc:
            show_error(self, "导出失败", str(exc))

    def import_encrypted_backup(self) -> None:
        from app.ui.dialogs import ask_passphrase_dialog, show_error, show_info

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 NShell 加密备份文件",
            str(Path.home()),
            "NShell 加密备份 (*.nshell);;所有文件 (*)",
        )
        if not file_path:
            return
        pwd, ok = ask_passphrase_dialog(
            self,
            "输入备份解密口令",
            "请输入导出该备份文件时设置的保护口令：",
            confirm=False,
        )
        if not ok:
            return
        try:
            bundle = json.loads(Path(file_path).read_text(encoding="utf-8"))
            h_cnt, s_cnt, r_cnt = self._store.import_encrypted_bundle(bundle, pwd)
            self.reload_connections()
            self.reload_snippets()
            st = self._store.get_settings()
            for tab in self._session_tabs:
                tab.apply_settings(st)
            show_info(
                self,
                "导入成功",
                f"已成功解密并合并导入：\n• 服务器主机：{h_cnt} 台\n• 常用指令：{s_cnt} 条\n• 自定义高亮规则：{r_cnt} 条",
            )
            self.statusBar().showMessage(f"已导入加密备份：主机 {h_cnt} 台、指令 {s_cnt} 条、高亮规则 {r_cnt} 条")
        except Exception as exc:
            show_error(self, "导入失败", str(exc))

    def _maybe_check_updates_silently(self) -> None:
        from app.core.version import get_effective_github_repo

        st = self._store.get_settings()
        if not st.auto_check_updates:
            return
        repo = get_effective_github_repo(st.update_repo)
        if not repo:
            return
        from app.ui.update_dialog import UpdateCheckThread

        self._bg_update_thread = UpdateCheckThread(repo, timeout=5.0, parent=None)
        self._bg_update_thread.update_available.connect(self._on_bg_update_available)
        self._bg_update_thread.start()

    def _on_bg_update_available(self, info) -> None:
        self._pending_update = info
        self.lbl_update_info.setText(f"发现 NShell 新版本 v{info.version}（{info.published_at or '最新发布'}），支持一键下载并自动更新")
        self.update_banner.setVisible(True)

    def _open_pending_update_dialog(self) -> None:
        from app.core.version import get_effective_github_repo
        from app.ui.update_dialog import UpdateDialog

        repo = get_effective_github_repo(self._store.get_settings().update_repo)
        UpdateDialog(self, repo, preloaded=self._pending_update).exec()
        self._schedule_idle_trim()

    def check_for_updates_interactive(self) -> None:
        from app.core.version import get_effective_github_repo
        from app.ui.update_dialog import UpdateDialog

        repo = get_effective_github_repo(self._store.get_settings().update_repo)
        UpdateDialog(self, repo).exec()
        self._schedule_idle_trim()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._idle_mem_timer.stop()
        self._update_check_timer.stop()
        if self._bg_update_thread is not None:
            try:
                self._bg_update_thread.update_available.disconnect(self._on_bg_update_available)
            except Exception:
                pass
            self._bg_update_thread = None
        for tab in list(self._session_tabs):
            tab.close_session()
        if self._transfer_panel is not None:
            self._transfer_panel.shutdown_all()
        event.accept()
