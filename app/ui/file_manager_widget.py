"""极简紧凑侧边文件管理器（类似 WindTerm 左侧风格：直观、清爽、高密度、支持拖拽上传与一键下载）。"""

from __future__ import annotations

import os
import posixpath
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QFont, QGuiApplication, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n_utils import translate_error
from app.core.ssh_engine import RemoteFileEntry, RemoteSession, normalize_remote_path
from app.core.store import ConfigStore
from app.ui.dialogs import (
    PermissionsDialog,
    TextEditorDialog,
    ask_text,
    show_confirm,
    show_error,
    show_warning,
)
from app.ui.icon_factory import create_badge_icon, create_line_icon
from app.ui.theme import get_theme_tokens
from app.ui.transfer_panel import TransferPanel


class _DirListWorker(QThread):
    loaded = Signal(str, list)
    failed = Signal(str)

    def __init__(self, session: RemoteSession, remote_dir: str, show_hidden: bool, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._session = session
        self._remote_dir = remote_dir
        self._show_hidden = show_hidden

    def run(self) -> None:
        try:
            resolved, entries = self._session.list_dir(self._remote_dir, self._show_hidden)
            self.loaded.emit(resolved, entries)
        except Exception as exc:
            self.failed.emit(translate_error(exc))


class _SortableNumericItem(QTableWidgetItem):
    def __init__(self, text: str, sort_value: float) -> None:
        super().__init__(text)
        self._sort_value = sort_value

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _SortableNumericItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


class _DropFileTable(QTableWidget):
    files_dropped = Signal(list)
    parent_requested = Signal()
    open_selected_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(0, 3, parent)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self._drag_hovering = False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Backspace:
            self.parent_requested.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.open_selected_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            self._drag_hovering = True
            self.viewport().update()
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._drag_hovering = False
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drag_hovering = False
        self.viewport().update()
        if event.mimeData().hasUrls():
            local_paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile() and u.toLocalFile()]
            if local_paths:
                self.files_dropped.emit(local_paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._drag_hovering:
            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.fillRect(self.viewport().rect(), QColor(16, 20, 28, 190))
            box = self.viewport().rect().adjusted(14, 14, -14, -14)
            painter.setPen(QPen(QColor("#10B981"), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(16, 185, 129, 28))
            painter.drawRoundedRect(box, 12, 12)
            painter.setFont(QFont("Microsoft YaHei UI", 11, QFont.Weight.DemiBold))
            painter.setPen(QColor("#ECFDF5"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "松开鼠标即可上传\n到此远程目录")
            painter.end()


class FileManagerWidget(QFrame):
    """极简紧凑远程文件浏览器（紧贴终端左侧，一键上传/下载，拖拽即传）。"""

    sync_terminal_dir_requested = Signal(str)
    status_message = Signal(str)
    current_dir_changed = Signal(str)
    close_requested = Signal()

    def __init__(
        self,
        store: ConfigStore,
        transfer_panel: TransferPanel,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SideDrawer")
        self._store = store
        self._transfer_panel = transfer_panel
        self._session: Optional[RemoteSession] = None
        self._bookmark_scope = "default"
        self._follow_terminal = True
        self._current_dir = "/"
        self._show_hidden = store.get_settings().show_hidden_files
        self._all_entries: List[RemoteFileEntry] = []
        self._list_worker: Optional[_DirListWorker] = None
        self._ui_theme: str = store.get_settings().ui_theme or "dark"

        self._icon_folder = create_badge_icon("folder", 15)
        self._icon_file = create_badge_icon("file", 15)
        self._icon_link = create_badge_icon("symlink", 15)

        self._build_ui()

    def _build_ui(self) -> None:
        self.setMinimumWidth(232)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶栏：与右侧 36px 终端顶栏严丝合缝齐平（左侧面包屑路径导航 + 右侧 4 个精致线性图标）
        header = QFrame(self)
        header.setObjectName("DrawerHeader")
        header.setFixedHeight(36)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(10, 0, 6, 0)
        h_layout.setSpacing(2)

        # 交互式面包屑容器（点击各级目录直达，点击编辑按钮或路径栏切换手动输入）
        self.breadcrumb_widget = QWidget(header)
        self.breadcrumb_widget.setStyleSheet("background: transparent;")
        self.breadcrumb_layout = QHBoxLayout(self.breadcrumb_widget)
        self.breadcrumb_layout.setContentsMargins(0, 0, 0, 0)
        self.breadcrumb_layout.setSpacing(1)
        h_layout.addWidget(self.breadcrumb_widget, 1)

        self.inp_path = QLineEdit("/", header)
        self.inp_path.setPlaceholderText("输入远程路径回车跳转")
        self.inp_path.setFixedHeight(26)
        self.inp_path.setVisible(False)
        self.inp_path.returnPressed.connect(self._on_path_input_commit)
        self.inp_path.editingFinished.connect(self._exit_path_edit_mode)
        h_layout.addWidget(self.inp_path, 1)

        def _fm_icon(tip: str) -> QPushButton:
            b = QPushButton(header)
            b.setObjectName("IconBtnSm")
            b.setIconSize(QSize(14, 14))
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            return b

        self.btn_upload = _fm_icon("上传本地文件到当前目录（也支持直接拖拽到此列表）")
        self.btn_upload.clicked.connect(self.upload_files_dialog)

        self.btn_bookmarks = _fm_icon("常用目录书签（收藏或快速跳转常用路径）")
        self.btn_bookmarks.clicked.connect(self._open_bookmarks_menu)

        self.btn_refresh = _fm_icon("刷新当前目录")
        self.btn_refresh.clicked.connect(lambda: self.load_directory(self._current_dir))

        self.btn_more = _fm_icon("更多文件操作（下载、新建、显示隐藏、筛选等）")
        more_menu = QMenu(self)
        act_dl = more_menu.addAction("下载选中文件/文件夹")
        act_dl.triggered.connect(self.download_selected)
        act_up_dir = more_menu.addAction("上传整个文件夹")
        act_up_dir.triggered.connect(self.upload_folder_dialog)
        more_menu.addSeparator()
        act_edit_path = more_menu.addAction("手动输入远程路径跳转")
        act_edit_path.triggered.connect(self._enter_path_edit_mode)
        act_up_parent = more_menu.addAction("返回上级目录 (Backspace)")
        act_up_parent.triggered.connect(self.go_parent_dir)
        more_menu.addSeparator()
        act_mkdir = more_menu.addAction("新建文件夹")
        act_mkdir.triggered.connect(self.create_folder)
        act_mkfile = more_menu.addAction("新建空白文件")
        act_mkfile.triggered.connect(self.create_empty_file)
        more_menu.addSeparator()
        self.act_toggle_hidden = more_menu.addAction("显示隐藏文件")
        self.act_toggle_hidden.setCheckable(True)
        self.act_toggle_hidden.setChecked(self._show_hidden)
        self.act_toggle_hidden.toggled.connect(self._on_toggle_hidden)
        self.act_toggle_mtime = more_menu.addAction("显示修改时间列")
        self.act_toggle_mtime.setCheckable(True)
        self.act_toggle_mtime.setChecked(False)
        self.act_toggle_mtime.toggled.connect(lambda checked: self.table.setColumnHidden(2, not checked))
        self.act_follow_term = more_menu.addAction("自动跟随终端目录")
        self.act_follow_term.setCheckable(True)
        self.act_follow_term.setChecked(True)
        self.act_follow_term.toggled.connect(self._on_toggle_follow)
        act_filter = more_menu.addAction("筛选当前目录")
        act_filter.triggered.connect(self._toggle_filter_bar)
        self.btn_more.setMenu(more_menu)

        # 保留兼容引用
        self.btn_download = act_dl
        self.btn_up = act_up_parent

        h_layout.addWidget(self.btn_upload)
        h_layout.addWidget(self.btn_bookmarks)
        h_layout.addWidget(self.btn_refresh)
        h_layout.addWidget(self.btn_more)
        root.addWidget(header)

        # 可折叠筛选框（平时隐藏，保持极简）
        self.filter_bar = QFrame(self)
        self.filter_bar.setObjectName("DrawerSubBar")
        fb_layout = QHBoxLayout(self.filter_bar)
        fb_layout.setContentsMargins(8, 4, 6, 4)
        fb_layout.setSpacing(4)
        self.inp_filter = QLineEdit(self.filter_bar)
        self.inp_filter.setPlaceholderText("输入关键词筛选当前目录...")
        self.inp_filter.textChanged.connect(self._apply_filter)
        btn_close_filter = QPushButton("关闭", self.filter_bar)
        btn_close_filter.setObjectName("MiniAction")
        btn_close_filter.clicked.connect(self._close_filter_bar)
        fb_layout.addWidget(self.inp_filter, 1)
        fb_layout.addWidget(btn_close_filter)
        self.filter_bar.setVisible(False)
        root.addWidget(self.filter_bar)

        # 干净宽敞文件列表（名称 + 大小，隐藏表头视觉噪声或保持超轻表头）
        self.table = _DropFileTable(self)
        self.table.setHorizontalHeaderLabels(["名称", "大小", "修改时间"])
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        hdr = self.table.horizontalHeader()
        hdr.setMinimumSectionSize(48)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(1, 78)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(2, 92)
        self.table.setColumnHidden(2, True)

        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.customContextMenuRequested.connect(self._open_context_menu)
        self.table.files_dropped.connect(self._on_files_dropped)
        self.table.parent_requested.connect(self.go_parent_dir)
        self.table.open_selected_requested.connect(self._open_current_row)
        root.addWidget(self.table, 1)

        # 底部极简信息行（共 N 项 · 拖拽即上传 + 主目录 / 同步终端）
        footer = QFrame(self)
        footer.setObjectName("DrawerFooter")
        footer.setFixedHeight(32)
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(10, 0, 6, 0)
        f_layout.setSpacing(4)

        self.lbl_summary = QLabel("未连接", footer)
        self.lbl_summary.setObjectName("MutedText")
        self.lbl_summary.setToolTip("提示：直接将本地文件或文件夹拖入上方列表即可上传")

        self.btn_home = QPushButton("主目录", footer)
        self.btn_home.setObjectName("MiniAction")
        self.btn_home.clicked.connect(self.go_home_dir)

        self.btn_sync_term = QPushButton("同步目录", footer)
        self.btn_sync_term.setObjectName("MiniAction")
        self.btn_sync_term.setToolTip("在右侧终端中切换到当前目录")
        self.btn_sync_term.clicked.connect(lambda: self.sync_terminal_dir_requested.emit(self._current_dir))

        f_layout.addWidget(self.lbl_summary, 1)
        f_layout.addWidget(self.btn_home)
        f_layout.addWidget(self.btn_sync_term)
        root.addWidget(footer)

        self._rebuild_breadcrumbs("/")
        self.apply_ui_theme(self._ui_theme)
        self._set_controls_enabled(False)

    def apply_ui_theme(self, theme_name: str) -> None:
        self._ui_theme = theme_name
        ic = get_theme_tokens(theme_name)["icon_color"]
        self.btn_upload.setIcon(create_line_icon("upload", ic, 14))
        self.btn_bookmarks.setIcon(create_line_icon("star", ic, 14))
        self.btn_refresh.setIcon(create_line_icon("refresh", ic, 14))
        self.btn_more.setIcon(create_line_icon("more", ic, 14))

    def _enter_path_edit_mode(self) -> None:
        self.breadcrumb_widget.setVisible(False)
        self.inp_path.setText(self._current_dir)
        self.inp_path.setVisible(True)
        self.inp_path.setFocus()
        self.inp_path.selectAll()

    def _exit_path_edit_mode(self) -> None:
        self.inp_path.setVisible(False)
        self.breadcrumb_widget.setVisible(True)

    def _on_path_input_commit(self) -> None:
        target = self.inp_path.text().strip() or "/"
        self._exit_path_edit_mode()
        self.load_directory(target)

    def _rebuild_breadcrumbs(self, path: str) -> None:
        while self.breadcrumb_layout.count():
            item = self.breadcrumb_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        norm = normalize_remote_path(path or "/")
        parts = [p for p in norm.split("/") if p]
        # 仅保留末尾 3 级确保极简不溢出
        crumbs = [("/", "/")]
        acc = ""
        for p in parts:
            acc += "/" + p
            crumbs.append((p, acc))
        if len(crumbs) > 3:
            crumbs = [("/", "/"), ("…", crumbs[-3][1])] + crumbs[-2:]

        for idx, (label, target_path) in enumerate(crumbs):
            if idx > 0:
                sep = QLabel("›", self.breadcrumb_widget)
                sep.setObjectName("SepDot")
                self.breadcrumb_layout.addWidget(sep)
            is_last = idx == len(crumbs) - 1
            btn = QPushButton(label, self.breadcrumb_widget)
            btn.setObjectName("BreadcrumbCurrent" if is_last else "BreadcrumbBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"点击跳转至 {target_path}（双击手动输入路径）")
            btn.clicked.connect(lambda _=False, tp=target_path: self.load_directory(tp))
            self.breadcrumb_layout.addWidget(btn)
        self.breadcrumb_layout.addStretch(1)

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (
            self.btn_upload,
            self.btn_download,
            self.btn_more,
            self.btn_bookmarks,
            self.btn_up,
            self.btn_refresh,
            self.btn_home,
            self.btn_sync_term,
            self.inp_path,
            self.inp_filter,
        ):
            w.setEnabled(enabled)

    def _on_toggle_follow(self, checked: bool) -> None:
        self._follow_terminal = checked

    def _open_bookmarks_menu(self) -> None:
        menu = QMenu(self)
        saved = self._store.list_bookmarks(self._bookmark_scope)
        cur = normalize_remote_path(self._current_dir)
        if cur in saved:
            act_rm = menu.addAction(f"取消收藏当前目录（{cur}）")
            act_rm.triggered.connect(lambda: self._remove_bookmark(cur))
        else:
            act_add = menu.addAction(f"收藏当前目录（{cur}）")
            act_add.triggered.connect(lambda: self._add_bookmark(cur))
        menu.addSeparator()
        if saved:
            for p in saved:
                act = menu.addAction(p)
                act.triggered.connect(lambda _=False, path=p: self.load_directory(path))
        else:
            empty_act = menu.addAction("暂无收藏目录，点击上方即可收藏")
            empty_act.setEnabled(False)
        menu.exec(self.btn_bookmarks.mapToGlobal(self.btn_bookmarks.rect().bottomLeft()))

    def _add_bookmark(self, remote_path: str) -> None:
        self._store.add_bookmark(self._bookmark_scope, remote_path)
        self.status_message.emit(f"已收藏目录书签：{remote_path}")

    def _remove_bookmark(self, remote_path: str) -> None:
        self._store.remove_bookmark(self._bookmark_scope, remote_path)
        self.status_message.emit(f"已移除目录书签：{remote_path}")

    def follow_terminal_dir(self, target: str) -> None:
        if not self._follow_terminal or self._session is None or not self._session.is_connected or not self._session.sftp_enabled:
            return
        if target == "~":
            dest = self._session.home_dir
        elif target.startswith("/"):
            dest = normalize_remote_path(target)
        else:
            dest = normalize_remote_path(posixpath.join(self._current_dir, target))
        if dest != self._current_dir:
            self.load_directory(dest)

    def _on_toggle_hidden(self, checked: bool) -> None:
        self._show_hidden = checked
        self.load_directory(self._current_dir)

    def _toggle_filter_bar(self) -> None:
        show = not self.filter_bar.isVisible()
        self.filter_bar.setVisible(show)
        if show:
            self.inp_filter.setFocus()
        else:
            self.inp_filter.clear()

    def _close_filter_bar(self) -> None:
        self.inp_filter.clear()
        self.filter_bar.setVisible(False)

    def attach_session(self, session: RemoteSession) -> None:
        self._session = session
        self._bookmark_scope = session.profile.id or f"{session.profile.username}@{session.profile.host}:{session.profile.port}"
        if not session.sftp_enabled:
            self._set_controls_enabled(False)
            self.lbl_summary.setText("未开启文件服务")
            return
        self._set_controls_enabled(True)
        self.load_directory(session.initial_dir or session.home_dir)

    def detach_session(self) -> None:
        self._session = None
        self._all_entries = []
        self.table.setRowCount(0)
        self._set_controls_enabled(False)
        self.lbl_summary.setText("已断开")

    def current_dir(self) -> str:
        return self._current_dir

    def load_directory(self, remote_dir: str) -> None:
        if self._session is None or not self._session.is_connected:
            return
        if self._list_worker is not None and self._list_worker.isRunning():
            return
        self.lbl_summary.setText("加载中...")
        self._list_worker = _DirListWorker(self._session, remote_dir, self._show_hidden, self)
        self._list_worker.loaded.connect(self._on_dir_loaded)
        self._list_worker.failed.connect(self._on_dir_failed)
        self._list_worker.start()

    def _on_dir_loaded(self, resolved_dir: str, entries: List[RemoteFileEntry]) -> None:
        self._current_dir = resolved_dir
        self.inp_path.setText(resolved_dir)
        self._rebuild_breadcrumbs(resolved_dir)
        self._all_entries = entries
        self._apply_filter()
        self.current_dir_changed.emit(resolved_dir)

    def _on_dir_failed(self, err_msg: str) -> None:
        self.lbl_summary.setText("读取失败")
        show_error(self, "目录读取失败", err_msg)

    def _apply_filter(self) -> None:
        kw = self.inp_filter.text().strip().lower()
        filtered = [e for e in self._all_entries if not kw or kw in e.name.lower()]
        self._render_entries(filtered)

    def _render_entries(self, entries: List[RemoteFileEntry]) -> None:
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(entries))

        for row, entry in enumerate(entries):
            display_name = f"{entry.name} → {entry.link_target}" if (entry.is_symlink and entry.link_target) else entry.name
            name_item = QTableWidgetItem(display_name)
            name_item.setData(Qt.ItemDataRole.UserRole, entry)
            if entry.is_symlink:
                name_item.setIcon(self._icon_link)
                type_text = "符号链接"
            elif entry.is_dir:
                name_item.setIcon(self._icon_folder)
                type_text = "文件夹"
            else:
                name_item.setIcon(self._icon_file)
                type_text = "文件"

            tip = f"名称：{entry.name}\n类型：{type_text}\n大小：{entry.size_text}\n权限：{entry.mode_octal}（{entry.mode_text}）\n修改时间：{entry.mod_time}"
            name_item.setToolTip(tip)

            size_item = _SortableNumericItem("" if entry.is_dir else entry.size_text, -1 if entry.is_dir else float(entry.size))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            size_item.setToolTip(tip)

            short_time = entry.mod_time[5:16] if len(entry.mod_time) >= 16 else entry.mod_time
            time_item = _SortableNumericItem(short_time, entry.mod_ts)
            time_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            time_item.setToolTip(entry.mod_time)

            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, size_item)
            self.table.setItem(row, 2, time_item)

        self.table.setSortingEnabled(True)
        self.lbl_summary.setText(f"共 {len(entries)} 项 · 拖拽可上传")

    def _selected_entries(self) -> List[RemoteFileEntry]:
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        res: List[RemoteFileEntry] = []
        for r in rows:
            item = self.table.item(r, 0)
            if item is not None:
                entry = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(entry, RemoteFileEntry):
                    res.append(entry)
        return res

    def go_parent_dir(self) -> None:
        if self._current_dir == "/":
            return
        parent = posixpath.dirname(self._current_dir.rstrip("/")) or "/"
        self.load_directory(parent)

    def go_home_dir(self) -> None:
        if self._session is not None:
            self.load_directory(self._session.home_dir)

    def _open_current_row(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self._on_double_click(row, 0)

    def _on_double_click(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, RemoteFileEntry):
            return
        if entry.is_dir:
            self.load_directory(entry.full_path)
        else:
            self.edit_remote_file(entry)

    # ---------- 文件上传与下载 ----------

    def upload_files_dialog(self) -> None:
        if self._session is None or not self._session.is_connected:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "选择要上传到远程服务器的本地文件", "", "所有文件 (*)")
        if files:
            self._start_upload_paths(files)

    def upload_folder_dialog(self) -> None:
        if self._session is None or not self._session.is_connected:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择要递归上传的本地文件夹", "")
        if folder:
            self._start_upload_paths([folder])

    def _on_files_dropped(self, local_paths: List[str]) -> None:
        if self._session is None or not self._session.is_connected:
            show_warning(self, "尚未连接", "请先连接服务器后再拖拽上传文件")
            return
        self._start_upload_paths(local_paths)

    def _start_upload_paths(self, local_paths: List[str]) -> None:
        if self._session is None:
            return
        conflict_mode = self._store.get_settings().upload_conflict_mode
        target_dir = self._current_dir
        self._transfer_panel.start_upload(
            session=self._session,
            local_paths=local_paths,
            remote_dir=target_dir,
            conflict_mode=conflict_mode,
            on_completed=lambda done_dir: self._on_upload_batch_done(done_dir),
        )
        self.status_message.emit(f"已开始上传 {len(local_paths)} 个本地对象到 {target_dir}")

    def _on_upload_batch_done(self, done_dir: str) -> None:
        if normalize_remote_path(done_dir) == normalize_remote_path(self._current_dir):
            self.load_directory(self._current_dir)

    def download_selected(self) -> None:
        if self._session is None or not self._session.is_connected:
            return
        entries = self._selected_entries()
        if not entries:
            show_warning(self, "未选择文件", "请先在左侧文件列表中选中要下载的文件或文件夹")
            return
        default_dir = self._store.get_settings().default_download_dir or os.path.expanduser("~")

        if len(entries) == 1 and not entries[0].is_dir:
            entry = entries[0]
            suggested = os.path.join(default_dir, entry.name)
            save_path, _ = QFileDialog.getSaveFileName(self, "选择文件保存位置", suggested, "所有文件 (*)")
            if not save_path:
                return
            self._transfer_panel.start_download(
                session=self._session,
                remote_paths=[entry.full_path],
                local_target=save_path,
                single_file_direct=True,
            )
            self.status_message.emit(f"正在下载文件：{entry.name}")
            return

        dest_dir = QFileDialog.getExistingDirectory(self, "选择下载文件的本地保存文件夹", default_dir)
        if not dest_dir:
            return
        self._transfer_panel.start_download(
            session=self._session,
            remote_paths=[e.full_path for e in entries],
            local_target=dest_dir,
            single_file_direct=False,
        )
        self.status_message.emit(f"已开始批量下载 {len(entries)} 个远程对象")

    # ---------- 远程文件与目录管理 ----------

    def create_folder(self) -> None:
        if self._session is None or not self._session.is_connected:
            return
        name, ok = ask_text(self, "新建远程文件夹", "请输入新文件夹名称：", placeholder="例如：应用日志备份")
        if not ok or not name:
            return
        if "/" in name or "\\" in name:
            show_warning(self, "名称无效", "文件夹名称中不能包含斜杠字符")
            return
        try:
            self._session.make_dir(posixpath.join(self._current_dir, name))
            self.load_directory(self._current_dir)
            self.status_message.emit(f"已创建文件夹：{name}")
        except Exception as exc:
            show_error(self, "创建失败", translate_error(exc))

    def create_empty_file(self) -> None:
        if self._session is None or not self._session.is_connected:
            return
        name, ok = ask_text(self, "新建空白文件", "请输入新文件名称：", placeholder="例如：部署说明文档")
        if not ok or not name:
            return
        if "/" in name or "\\" in name:
            show_warning(self, "名称无效", "文件名称中不能包含斜杠字符")
            return
        try:
            self._session.create_empty_file(posixpath.join(self._current_dir, name))
            self.load_directory(self._current_dir)
            self.status_message.emit(f"已创建空白文件：{name}")
        except Exception as exc:
            show_error(self, "创建失败", translate_error(exc))

    def edit_remote_file(self, entry: RemoteFileEntry) -> None:
        if self._session is None or not self._session.is_connected:
            return
        try:
            content, enc = self._session.read_text_file(entry.full_path)
        except Exception as exc:
            show_warning(self, "无法在线打开", translate_error(exc))
            return
        dlg = TextEditorDialog(self, entry.full_path, content)
        if dlg.exec() == dlg.DialogCode.Accepted:
            try:
                self._session.write_text_file(entry.full_path, dlg.get_content(), enc)
                self.load_directory(self._current_dir)
                self.status_message.emit(f"已保存修改到远程文件：{entry.name}")
            except Exception as exc:
                show_error(self, "保存失败", translate_error(exc))

    def rename_entry(self, entry: RemoteFileEntry) -> None:
        if self._session is None or not self._session.is_connected:
            return
        new_name, ok = ask_text(self, "重命名", f"请输入“{entry.name}”的新名称：", default_value=entry.name)
        if not ok or not new_name or new_name == entry.name:
            return
        if "/" in new_name or "\\" in new_name:
            show_warning(self, "名称无效", "名称中不能包含斜杠字符")
            return
        new_path = posixpath.join(posixpath.dirname(entry.full_path), new_name)
        try:
            self._session.rename_path(entry.full_path, new_path)
            self.load_directory(self._current_dir)
            self.status_message.emit(f"已重命名为：{new_name}")
        except Exception as exc:
            show_error(self, "重命名失败", translate_error(exc))

    def chmod_entry(self, entry: RemoteFileEntry) -> None:
        if self._session is None or not self._session.is_connected:
            return
        dlg = PermissionsDialog(self, entry.name, entry.mode_int)
        if dlg.exec() == dlg.DialogCode.Accepted:
            try:
                self._session.chmod_path(entry.full_path, dlg.current_mode())
                self.load_directory(self._current_dir)
                self.status_message.emit(f"已更新权限：{entry.name}")
            except Exception as exc:
                show_error(self, "权限修改失败", translate_error(exc))

    def delete_entries(self, entries: List[RemoteFileEntry]) -> None:
        if self._session is None or not self._session.is_connected or not entries:
            return
        if len(entries) == 1:
            msg = f"确定要永久删除“{entries[0].name}”吗？\n若是文件夹，将同时删除其内部全部子文件，且无法恢复。"
        else:
            msg = f"确定要永久删除选中的 {len(entries)} 个文件或文件夹吗？\n删除后无法恢复，请谨慎确认。"
        if not show_confirm(self, "删除确认", msg, "确认删除"):
            return

        errors_list = []
        for e in entries:
            try:
                self._session.delete_path(e.full_path)
            except Exception as exc:
                errors_list.append(f"{e.name}：{translate_error(exc)}")
        self.load_directory(self._current_dir)
        if errors_list:
            show_error(self, "部分删除失败", "\n".join(errors_list))
        else:
            self.status_message.emit(f"已成功删除 {len(entries)} 个远程对象")

    def _open_context_menu(self, pos) -> None:
        if self._session is None or not self._session.is_connected:
            return
        entries = self._selected_entries()
        menu = QMenu(self)

        if len(entries) == 1:
            entry = entries[0]
            if entry.is_dir:
                act_open = QAction("打开文件夹", self)
                act_open.triggered.connect(lambda: self.load_directory(entry.full_path))
                menu.addAction(act_open)
            else:
                act_edit = QAction("在线查看与编辑", self)
                act_edit.triggered.connect(lambda: self.edit_remote_file(entry))
                menu.addAction(act_edit)

            act_dl = QAction("下载到本地", self)
            act_dl.triggered.connect(self.download_selected)
            menu.addAction(act_dl)
            menu.addSeparator()

            act_ren = QAction("重命名", self)
            act_ren.triggered.connect(lambda: self.rename_entry(entry))
            menu.addAction(act_ren)

            act_chmod = QAction("修改访问权限", self)
            act_chmod.triggered.connect(lambda: self.chmod_entry(entry))
            menu.addAction(act_chmod)

            act_copy = QAction("复制完整路径", self)
            act_copy.triggered.connect(lambda: QGuiApplication.clipboard().setText(entry.full_path))
            menu.addAction(act_copy)

            if entry.is_dir:
                act_cd = QAction("在终端中进入此目录", self)
                act_cd.triggered.connect(lambda: self.sync_terminal_dir_requested.emit(entry.full_path))
                menu.addAction(act_cd)

            menu.addSeparator()
            act_del = QAction("删除", self)
            act_del.triggered.connect(lambda: self.delete_entries([entry]))
            menu.addAction(act_del)
        elif len(entries) > 1:
            act_dl = QAction(f"批量下载选中的 {len(entries)} 项", self)
            act_dl.triggered.connect(self.download_selected)
            menu.addAction(act_dl)
            menu.addSeparator()
            act_del = QAction(f"批量删除选中的 {len(entries)} 项", self)
            act_del.triggered.connect(lambda: self.delete_entries(entries))
            menu.addAction(act_del)
        else:
            act_up_f = QAction("上传本地文件到此目录", self)
            act_up_f.triggered.connect(self.upload_files_dialog)
            menu.addAction(act_up_f)

            act_up_d = QAction("上传本地文件夹到此目录", self)
            act_up_d.triggered.connect(self.upload_folder_dialog)
            menu.addAction(act_up_d)
            menu.addSeparator()

            act_mkd = QAction("新建文件夹", self)
            act_mkd.triggered.connect(self.create_folder)
            menu.addAction(act_mkd)

            act_mkf = QAction("新建空白文件", self)
            act_mkf.triggered.connect(self.create_empty_file)
            menu.addAction(act_mkf)

            act_ref = QAction("刷新当前目录", self)
            act_ref.triggered.connect(lambda: self.load_directory(self._current_dir))
            menu.addAction(act_ref)

        menu.exec(self.table.viewport().mapToGlobal(pos))
