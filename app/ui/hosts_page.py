"""NShell 旗舰主机控制台：左侧 Vault 分组导航、精细中文排版顶栏、悬停显操作主机卡片与紧凑列表双视图。"""

from __future__ import annotations

import hashlib
import re
from typing import Dict, List, Optional, Set

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.store import ConnectionProfile
from app.ui.icon_factory import create_badge_icon, create_line_icon, create_monogram_pixmap
from app.ui.theme import get_theme_tokens

_BADGE_PALETTE = [
    "#5E6AD2",  # 靛蓝
    "#10B981",  # 翡翠
    "#0EA5E9",  # 天蓝
    "#F59E0B",  # 琥珀
    "#8B5CF6",  # 紫曜
    "#EC4899",  # 玫红
]


_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _pick_host_badge(profile: ConnectionProfile) -> tuple[str, str]:
    """根据主机名称生成易区分的微光徽章（IP 命名自动取末段如 .10 / .51，文字命名取首 2 字符）。"""
    raw = (profile.name or profile.host or "SH").strip()
    if _IPV4_RE.match(raw):
        last_oct = raw.split(".")[-1]
        code = f".{last_oct}" if len(last_oct) <= 2 else last_oct[:3]
    else:
        ascii_chars = [ch for ch in raw if ch.isalnum() and ch.isascii()]
        if len(ascii_chars) >= 2:
            code = (ascii_chars[0] + ascii_chars[1]).upper()
        elif raw:
            code = raw[:2]
        else:
            code = "SH"
    digest = hashlib.md5((profile.id or raw).encode("utf-8", errors="ignore")).digest()
    color = _BADGE_PALETTE[digest[0] % len(_BADGE_PALETTE)]
    return code, color


class _HostCard(QFrame):
    """1:1 复刻旗舰设计图主机卡片：36px 双字符微光徽章 + 双行信息 + 悬停才浮现操作图标 + 底部分割微标签。"""

    connect_clicked = Signal(object)
    new_tab_clicked = Signal(object)
    edit_clicked = Signal(object)
    duplicate_clicked = Signal(object)
    pin_clicked = Signal(object)
    delete_clicked = Signal(object)

    def __init__(
        self,
        profile: ConnectionProfile,
        online: bool,
        theme_name: str,
        jump_host_name: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("HostCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(316, 118)
        self._profile = profile
        tokens = get_theme_tokens(theme_name)
        icon_col = tokens["icon_color"]

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 14, 12)
        root.setSpacing(12)

        # 上半部：徽章 + 名称/地址 + 悬停才显示的快捷图标组
        top = QHBoxLayout()
        top.setSpacing(12)

        badge_code, badge_color = _pick_host_badge(profile)
        ico_lbl = QLabel(self)
        ico_lbl.setFixedSize(36, 36)
        ico_lbl.setPixmap(create_monogram_pixmap(badge_code, badge_color, online=online, card_bg=tokens["card"], size=36))
        top.addWidget(ico_lbl, 0, Qt.AlignmentFlag.AlignTop)

        info_v = QVBoxLayout()
        info_v.setContentsMargins(0, 0, 0, 0)
        info_v.setSpacing(3)

        name_lbl = QLabel(self)
        raw_name = profile.name or profile.host
        name_lbl.setObjectName("CardTitleMono" if _IPV4_RE.match(raw_name.strip()) else "CardTitle")
        name_lbl.setToolTip(raw_name)
        fm_name = QFontMetrics(name_lbl.font())
        name_lbl.setText(fm_name.elidedText(raw_name, Qt.TextElideMode.ElideRight, 175))

        addr_text = f"{profile.username}@{profile.host}:{profile.port}"
        addr_lbl = QLabel(self)
        addr_lbl.setObjectName("MonoMuted")
        addr_lbl.setToolTip(addr_text)
        fm_addr = QFontMetrics(addr_lbl.font())
        addr_lbl.setText(fm_addr.elidedText(addr_text, Qt.TextElideMode.ElideRight, 175))

        info_v.addWidget(name_lbl)
        info_v.addWidget(addr_lbl)
        top.addLayout(info_v, 1)

        # 悬停操作图标容器（常态隐藏，保持卡片极度干净无噪音）
        self.hover_actions = QWidget(self)
        self.hover_actions.setStyleSheet("background: transparent;")
        ha = QHBoxLayout(self.hover_actions)
        ha.setContentsMargins(0, 0, 0, 0)
        ha.setSpacing(2)

        btn_conn = QPushButton(self.hover_actions)
        btn_conn.setObjectName("IconBtnSm")
        btn_conn.setIcon(create_line_icon("play", icon_col, 13))
        btn_conn.setIconSize(QSize(13, 13))
        btn_conn.setToolTip("切换到终端" if online else "连接终端")
        btn_conn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_conn.clicked.connect(lambda: self.connect_clicked.emit(self._profile))

        btn_edit = QPushButton(self.hover_actions)
        btn_edit.setObjectName("IconBtnSm")
        btn_edit.setIcon(create_line_icon("edit", icon_col, 13))
        btn_edit.setIconSize(QSize(13, 13))
        btn_edit.setToolTip("编辑主机")
        btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_edit.clicked.connect(lambda: self.edit_clicked.emit(self._profile))

        btn_more = QPushButton(self.hover_actions)
        btn_more.setObjectName("IconBtnSm")
        btn_more.setIcon(create_line_icon("more", icon_col, 13))
        btn_more.setIconSize(QSize(13, 13))
        btn_more.setToolTip("更多操作")
        btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        more_menu = QMenu(btn_more)
        act_new_tab = more_menu.addAction("新开独立会话标签")
        act_new_tab.triggered.connect(lambda: self.new_tab_clicked.emit(self._profile))
        act_pin = more_menu.addAction("取消置顶" if profile.pinned else "置顶主机")
        act_pin.triggered.connect(lambda: self.pin_clicked.emit(self._profile))
        act_dup = more_menu.addAction("复制配置")
        act_dup.triggered.connect(lambda: self.duplicate_clicked.emit(self._profile))
        more_menu.addSeparator()
        act_del = more_menu.addAction("删除主机")
        act_del.triggered.connect(lambda: self.delete_clicked.emit(self._profile))
        btn_more.setMenu(more_menu)

        ha.addWidget(btn_conn)
        ha.addWidget(btn_edit)
        ha.addWidget(btn_more)
        self.hover_actions.setVisible(False)
        top.addWidget(self.hover_actions, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)

        # 极细 1px 分割线
        div = QFrame(self)
        div.setObjectName("HostCardDivider")
        root.addWidget(div)

        # 下半部：分组 / 跳板机 + 认证微胶囊
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(6)

        grp_lbl = QLabel(profile.group or "默认分组", self)
        grp_lbl.setObjectName("MutedText")
        bottom.addWidget(grp_lbl)

        if jump_host_name:
            sep = QLabel("·", self)
            sep.setObjectName("SepDot")
            j_lbl = QLabel(f"经由 {jump_host_name}", self)
            j_lbl.setObjectName("MutedText")
            j_lbl.setToolTip(f"连接时自动通过跳板机「{jump_host_name}」中转")
            bottom.addWidget(sep)
            bottom.addWidget(j_lbl)
        elif profile.remark:
            sep = QLabel("·", self)
            sep.setObjectName("SepDot")
            rm_lbl = QLabel(self)
            rm_lbl.setObjectName("MutedText")
            rm_lbl.setToolTip(profile.remark)
            fm_rm = QFontMetrics(rm_lbl.font())
            rm_lbl.setText(fm_rm.elidedText(profile.remark, Qt.TextElideMode.ElideRight, 115))
            bottom.addWidget(sep)
            bottom.addWidget(rm_lbl)

        bottom.addStretch(1)

        auth_pill = QLabel("私钥" if profile.auth_type == "private_key" else "密码", self)
        auth_pill.setObjectName("TagPill")
        auth_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        bottom.addWidget(auth_pill)
        root.addLayout(bottom)

    def enterEvent(self, event) -> None:
        self.hover_actions.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hover_actions.setVisible(False)
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.connect_clicked.emit(self._profile)
        super().mouseDoubleClickEvent(event)


class HostsHomePage(QWidget):
    """旗舰主机管理控制台：212px 左侧分组导航栏 + 精细中文排版头部 + 卡片/列表双视图。"""

    new_host_requested = Signal()
    quick_connect_requested = Signal()
    batch_inspect_requested = Signal()
    command_palette_requested = Signal()
    import_ssh_config_requested = Signal()
    import_backup_requested = Signal()
    export_backup_requested = Signal()
    connect_profile_requested = Signal(object)
    new_tab_profile_requested = Signal(object)
    edit_profile_requested = Signal(object)
    duplicate_profile_requested = Signal(object)
    pin_profile_requested = Signal(object)
    delete_profile_requested = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("HostsHomePage")
        self._profiles: List[ConnectionProfile] = []
        self._online_ids: Set[str] = set()
        self._selected_group: str = "全部"
        self._view_mode: str = "cards"
        self._theme_name: str = "dark"
        self._last_cols: int = 3
        self._build_ui()

    def current_group_filter(self) -> str:
        if self._selected_group in ("全部", "当前在线", "置顶常用"):
            return ""
        return self._selected_group

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._refresh_sidebar_icons()
        self._rebuild_vault_sidebar()
        self._render_hosts()

    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. 左侧 212px Vault 分组导航栏（彻底告别空荡死黑）
        self.sidebar = QFrame(self)
        self.sidebar.setObjectName("HostVaultSidebar")
        self.sidebar.setFixedWidth(212)
        sv = QVBoxLayout(self.sidebar)
        sv.setContentsMargins(12, 14, 12, 12)
        sv.setSpacing(12)

        self.btn_new_sidebar = QPushButton("+ 新建主机", self.sidebar)
        self.btn_new_sidebar.setObjectName("PrimaryButton")
        self.btn_new_sidebar.setFixedHeight(32)
        self.btn_new_sidebar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_sidebar.clicked.connect(self.new_host_requested.emit)
        sv.addWidget(self.btn_new_sidebar)

        # 动态分组滚动列表
        nav_scroll = QScrollArea(self.sidebar)
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._nav_container = QWidget(nav_scroll)
        self._nav_container.setStyleSheet("background: transparent;")
        self._nav_layout = QVBoxLayout(self._nav_container)
        self._nav_layout.setContentsMargins(0, 2, 0, 2)
        self._nav_layout.setSpacing(2)
        nav_scroll.setWidget(self._nav_container)
        sv.addWidget(nav_scroll, 1)

        # 底部轻量工具入口（与上方分组项共用完全一致的 16px 居中图标槽，整列 100% 严丝合缝对齐）
        div = QFrame(self.sidebar)
        div.setObjectName("HostCardDivider")
        sv.addWidget(div)

        self._bottom_icon_labels: List[tuple[QLabel, str]] = []
        self._bottom_text_labels: List[QLabel] = []

        def _make_side_action(label: str, icon_kind: str) -> QPushButton:
            b = QPushButton(self.sidebar)
            b.setObjectName("VaultNavBtn")
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            rl = QHBoxLayout(b)
            rl.setContentsMargins(10, 0, 10, 0)
            rl.setSpacing(8)
            slot = QWidget(b)
            slot.setFixedSize(16, 16)
            slot.setStyleSheet("background: transparent;")
            sl = QHBoxLayout(slot)
            sl.setContentsMargins(0, 0, 0, 0)
            sl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic_lbl = QLabel(slot)
            ic_lbl.setFixedSize(14, 14)
            sl.addWidget(ic_lbl)
            txt_lbl = QLabel(label, b)
            rl.addWidget(slot)
            rl.addWidget(txt_lbl, 1)
            self._bottom_icon_labels.append((ic_lbl, icon_kind))
            self._bottom_text_labels.append(txt_lbl)
            return b

        self.btn_quick_side = _make_side_action("快速临时连接", "bolt")
        self.btn_quick_side.clicked.connect(self.quick_connect_requested.emit)

        self.btn_import_ssh = _make_side_action("导入 SSH Config", "import_cfg")
        self.btn_import_ssh.clicked.connect(self.import_ssh_config_requested.emit)

        self.btn_backup = _make_side_action("加密备份与恢复", "backup")
        self.btn_backup.clicked.connect(self._open_backup_menu)

        bot_box = QVBoxLayout()
        bot_box.setSpacing(2)
        bot_box.addWidget(self.btn_quick_side)
        bot_box.addWidget(self.btn_import_ssh)
        bot_box.addWidget(self.btn_backup)
        sv.addLayout(bot_box)
        outer.addWidget(self.sidebar)

        # 2. 右侧主内容区
        main_col = QWidget(self)
        main_col.setStyleSheet("background: transparent;")
        root = QVBoxLayout(main_col)
        root.setContentsMargins(28, 22, 28, 16)
        root.setSpacing(18)

        # 顶部面板头（严格遵循 chinese-ui-typography 排版规范）
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(8)

        title_line = QHBoxLayout()
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(10)

        self.lbl_page_title = QLabel("全部主机", main_col)
        self.lbl_page_title.setObjectName("PageTitle")

        # 带微光状态圆点与数字/单位分离的 1px 描边计数胶囊
        self.badge_count = QFrame(main_col)
        self.badge_count.setObjectName("StatusCountBadge")
        self.badge_count.setFixedHeight(22)
        bc_l = QHBoxLayout(self.badge_count)
        bc_l.setContentsMargins(9, 0, 9, 0)
        bc_l.setSpacing(5)

        self.lbl_badge_dot = QLabel(self.badge_count)
        self.lbl_badge_dot.setFixedSize(6, 6)
        self.lbl_badge_dot.setStyleSheet("background-color: #34D399; border-radius: 3px;")
        self.lbl_badge_dot.setVisible(False)

        self.lbl_badge_val = QLabel("0", self.badge_count)
        self.lbl_badge_val.setObjectName("BadgeValue")
        self.lbl_badge_unit = QLabel("台", self.badge_count)
        self.lbl_badge_unit.setObjectName("BadgeUnit")

        bc_l.addWidget(self.lbl_badge_dot)
        bc_l.addWidget(self.lbl_badge_val)
        bc_l.addWidget(self.lbl_badge_unit)

        title_line.addWidget(self.lbl_page_title)
        title_line.addWidget(self.badge_count, 0, Qt.AlignmentFlag.AlignVCenter)
        title_line.addStretch()

        # 副标题：8px 间距 + 20% 透明弱化分隔符
        sub_line = QHBoxLayout()
        sub_line.setContentsMargins(0, 0, 0, 0)
        sub_line.setSpacing(8)
        for idx_t, txt in enumerate(("双击任意主机秒进终端", "悬停显示快捷操作", "凭据本机加密存储")):
            if idx_t > 0:
                dot = QLabel("·", main_col)
                dot.setObjectName("SepDot")
                sub_line.addWidget(dot)
            sl = QLabel(txt, main_col)
            sl.setObjectName("MutedText")
            sub_line.addWidget(sl)
        sub_line.addStretch()

        title_col.addLayout(title_line)
        title_col.addLayout(sub_line)
        header_row.addLayout(title_col, 1)

        # 右侧筛选输入框 + 图标化 卡片/列表 切换器（严格等高 32px，内嵌 26×24 胶囊按钮）
        ctrl_row = QHBoxLayout()
        ctrl_row.setContentsMargins(0, 0, 0, 0)
        ctrl_row.setSpacing(8)
        self.inp_search = QLineEdit(main_col)
        self.inp_search.setPlaceholderText("筛选名称、地址或分组...")
        self.inp_search.setFixedSize(224, 32)
        self.inp_search.textChanged.connect(self._render_hosts)

        toggle_frame = QFrame(main_col)
        toggle_frame.setObjectName("ViewToggleGroup")
        toggle_frame.setFixedSize(62, 32)
        tl = QHBoxLayout(toggle_frame)
        tl.setContentsMargins(3, 3, 3, 3)
        tl.setSpacing(2)
        tl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_view_cards = QPushButton(toggle_frame)
        self.btn_view_cards.setObjectName("ViewToggleBtn")
        self.btn_view_cards.setFixedSize(26, 24)
        self.btn_view_cards.setProperty("active", "true")
        self.btn_view_cards.setToolTip("卡片视图")
        self.btn_view_cards.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_cards.clicked.connect(lambda: self.set_view_mode("cards"))

        self.btn_view_table = QPushButton(toggle_frame)
        self.btn_view_table.setObjectName("ViewToggleBtn")
        self.btn_view_table.setFixedSize(26, 24)
        self.btn_view_table.setProperty("active", "false")
        self.btn_view_table.setToolTip("紧凑列表视图")
        self.btn_view_table.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_table.clicked.connect(lambda: self.set_view_mode("table"))

        tl.addWidget(self.btn_view_cards)
        tl.addWidget(self.btn_view_table)

        ctrl_row.addWidget(self.inp_search, 0, Qt.AlignmentFlag.AlignVCenter)
        ctrl_row.addWidget(toggle_frame, 0, Qt.AlignmentFlag.AlignVCenter)
        header_row.addLayout(ctrl_row)
        root.addLayout(header_row)

        # 3. 卡片滚动视图
        self.scroll = QScrollArea(main_col)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content = QWidget(self.scroll)
        self.content.setObjectName("HostsScrollContent")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 2, 6, 12)
        self.content_layout.setSpacing(14)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

        # 4. 高密度紧凑列表视图
        self.table_frame = QFrame(main_col)
        self.table_frame.setObjectName("FormCard")
        tf_layout = QVBoxLayout(self.table_frame)
        tf_layout.setContentsMargins(0, 0, 0, 0)
        tf_layout.setSpacing(0)

        self.host_table = QTableWidget(0, 5, self.table_frame)
        self.host_table.setHorizontalHeaderLabels(["主机名称", "连接地址", "分组 / 跳板", "认证", "操作"])
        self.host_table.setAlternatingRowColors(False)
        self.host_table.setShowGrid(False)
        self.host_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.host_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.host_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.host_table.verticalHeader().setVisible(False)
        self.host_table.verticalHeader().setDefaultSectionSize(44)
        hdr = self.host_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(3, 86)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(4, 152)
        self.host_table.cellDoubleClicked.connect(self._on_table_double_click)
        tf_layout.addWidget(self.host_table)
        self.table_frame.setVisible(False)
        root.addWidget(self.table_frame, 1)

        outer.addWidget(main_col, 1)
        self._refresh_sidebar_icons()

    def _open_backup_menu(self) -> None:
        bk_menu = QMenu(self.btn_backup)
        act_exp = bk_menu.addAction("导出 NShell 加密备份...")
        act_exp.triggered.connect(self.export_backup_requested.emit)
        act_imp = bk_menu.addAction("导入 NShell 加密备份...")
        act_imp.triggered.connect(self.import_backup_requested.emit)
        bk_menu.exec(self.btn_backup.mapToGlobal(self.btn_backup.rect().topRight()))

    def _refresh_sidebar_icons(self) -> None:
        t = get_theme_tokens(self._theme_name)
        ic = t["icon_color"]
        act_ic = t["icon_active"]
        for ic_lbl, kind in self._bottom_icon_labels:
            ic_lbl.setPixmap(create_line_icon(kind, ic, 14).pixmap(14, 14))
        for txt_lbl in self._bottom_text_labels:
            txt_lbl.setStyleSheet(f"color: {t['muted']}; background: transparent; font-size: 13px; font-weight: 400;")

        self.btn_view_cards.setIcon(create_line_icon("cards", act_ic if self._view_mode == "cards" else ic, 14))
        self.btn_view_cards.setIconSize(QSize(14, 14))
        self.btn_view_table.setIcon(create_line_icon("list", act_ic if self._view_mode == "table" else ic, 14))
        self.btn_view_table.setIconSize(QSize(14, 14))

        for btn, active in ((self.btn_view_cards, self._view_mode == "cards"), (self.btn_view_table, self._view_mode == "table")):
            btn.setObjectName("ViewToggleBtn")
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _compute_cols(self) -> int:
        avail = max(340, self.width() - 212 - 64)
        return max(1, min(4, (avail + 14) // 330))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._view_mode == "cards":
            new_cols = self._compute_cols()
            if new_cols != self._last_cols and self._profiles:
                self._last_cols = new_cols
                self._render_hosts()

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = "table" if mode == "table" else "cards"
        self._refresh_sidebar_icons()
        self._render_hosts()

    def set_data(self, profiles: List[ConnectionProfile], online_ids: Set[str]) -> None:
        self._profiles = profiles
        self._online_ids = set(online_ids)
        self._rebuild_vault_sidebar()
        self._render_hosts()

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _add_vault_item(self, key: str, label: str, count: int, icon_kind: str = "", dot_color: str = "") -> None:
        t = get_theme_tokens(self._theme_name)
        active = self._selected_group == key
        btn = QPushButton(self._nav_container)
        btn.setObjectName("VaultNavBtn")
        btn.setProperty("active", "true" if active else "false")
        btn.setFixedHeight(32)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(btn)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)

        # 统一 16x16 居中图标/圆点槽位，确保「全部主机」「当前在线」「置顶常用」与全部环境分组文字严格垂直对齐
        slot = QWidget(btn)
        slot.setFixedSize(16, 16)
        slot.setStyleSheet("background: transparent;")
        slot_lay = QHBoxLayout(slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if dot_color:
            dot = QLabel(slot)
            dot.setFixedSize(7, 7)
            dot.setStyleSheet(f"background-color: {dot_color}; border-radius: 3px;")
            slot_lay.addWidget(dot)
        elif icon_kind:
            ic_lbl = QLabel(slot)
            ic_lbl.setFixedSize(14, 14)
            ic_lbl.setPixmap(create_line_icon(icon_kind, t["icon_active"] if active else t["icon_color"], 14).pixmap(14, 14))
            slot_lay.addWidget(ic_lbl)
        row.addWidget(slot)

        txt = QLabel(label, btn)
        txt.setStyleSheet(f"color: {t['text_strong'] if active else t['text']}; background: transparent; font-size: 13px; font-weight: 400;")
        cnt = QLabel(str(count), btn)
        cnt.setObjectName("MonoMuted")
        cnt.setStyleSheet(f"color: {t['subtle']}; background: transparent; font-family: 'JetBrains Mono', Consolas; font-size: 12px;")

        row.addWidget(txt, 1)
        row.addWidget(cnt)
        btn.clicked.connect(lambda _=False, k=key: self._select_group(k))
        self._nav_layout.addWidget(btn)

    def _rebuild_vault_sidebar(self) -> None:
        self._clear_layout(self._nav_layout)

        sec1 = QLabel("资源视图", self._nav_container)
        sec1.setObjectName("GroupTitle")
        sec1.setContentsMargins(10, 4, 0, 4)
        self._nav_layout.addWidget(sec1)

        total_cnt = len(self._profiles)
        online_cnt = sum(1 for p in self._profiles if p.id in self._online_ids)
        pinned_cnt = sum(1 for p in self._profiles if p.pinned)

        self._add_vault_item("全部", "全部主机", total_cnt, icon_kind="server_stack")
        self._add_vault_item("当前在线", "当前在线", online_cnt, dot_color="#34D399")
        self._add_vault_item("置顶常用", "置顶常用", pinned_cnt, icon_kind="star")

        # 业务环境分组
        group_counts: Dict[str, int] = {}
        for p in self._profiles:
            g = (p.group or "默认分组").strip()
            group_counts[g] = group_counts.get(g, 0) + 1

        valid_keys = {"全部", "当前在线", "置顶常用"} | set(group_counts.keys())
        if self._selected_group not in valid_keys:
            self._selected_group = "全部"

        if group_counts:
            sec2 = QLabel("环境分组", self._nav_container)
            sec2.setObjectName("GroupTitle")
            sec2.setContentsMargins(10, 14, 0, 4)
            self._nav_layout.addWidget(sec2)

            dot_colors = ("#FB7185", "#38BDF8", "#FBBF24", "#A78BFA", "#34D399")
            for idx, (gname, gcnt) in enumerate(sorted(group_counts.items())):
                self._add_vault_item(gname, gname, gcnt, dot_color=dot_colors[idx % len(dot_colors)])

        self._nav_layout.addStretch(1)

    def _select_group(self, group_name: str) -> None:
        self._selected_group = group_name
        self._rebuild_vault_sidebar()
        self._render_hosts()

    def _filtered_profiles(self) -> List[ConnectionProfile]:
        kw = self.inp_search.text().strip().lower()
        result: List[ConnectionProfile] = []
        for p in self._profiles:
            if self._selected_group == "置顶常用" and not p.pinned:
                continue
            elif self._selected_group == "当前在线" and p.id not in self._online_ids:
                continue
            elif self._selected_group not in ("全部", "置顶常用", "当前在线") and (p.group or "默认分组") != self._selected_group:
                continue
            hay = f"{p.name} {p.group} {p.host} {p.username} {p.remark}".lower()
            if kw and kw not in hay:
                continue
            result.append(p)
        return result

    def _render_cards(self) -> None:
        self._render_hosts()

    def _render_hosts(self) -> None:
        filtered = self._filtered_profiles()
        kw = self.inp_search.text().strip()

        title_map = {"全部": "全部主机", "当前在线": "当前在线", "置顶常用": "置顶常用"}
        self.lbl_page_title.setText(title_map.get(self._selected_group, self._selected_group))
        self.lbl_badge_val.setText(str(len(filtered)))
        self.lbl_badge_dot.setVisible(self._selected_group == "当前在线" or (self._selected_group == "全部" and len(self._online_ids) > 0))

        if not filtered:
            self.table_frame.setVisible(False)
            self.scroll.setVisible(True)
            self._clear_layout(self.content_layout)
            empty = QFrame(self.content)
            empty.setObjectName("EmptyStateCard")
            el = QVBoxLayout(empty)
            el.setContentsMargins(36, 48, 36, 48)
            el.setSpacing(10)
            el.setAlignment(Qt.AlignmentFlag.AlignCenter)

            lbl_e1 = QLabel("当前视图暂无主机" if not kw else "未找到匹配的服务器主机", empty)
            lbl_e1.setObjectName("CardTitle")
            lbl_e1.setAlignment(Qt.AlignmentFlag.AlignCenter)

            lbl_e2 = QLabel("点击左侧「+ 新建主机」或按 Ctrl+K 快速输入 user@ip 连接", empty)
            lbl_e2.setObjectName("MutedText")
            lbl_e2.setAlignment(Qt.AlignmentFlag.AlignCenter)

            row = QHBoxLayout()
            row.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.setSpacing(10)
            t = get_theme_tokens(self._theme_name)
            b_add = QPushButton("+ 新建主机", empty)
            b_add.setObjectName("PrimaryButton")
            b_add.setFixedHeight(32)
            b_add.setCursor(Qt.CursorShape.PointingHandCursor)
            b_add.setStyleSheet(
                f"QPushButton {{ background-color: {t['cta_bg']}; color: {t['cta_fg']}; "
                f"border: 1px solid {t['cta_bg']}; border-radius: 6px; padding: 0px 16px; font-size: 13px; }}"
                f"QPushButton:hover {{ background-color: {t['cta_hover']}; border-color: {t['cta_hover']}; }}"
            )
            b_add.clicked.connect(self.new_host_requested.emit)
            b_quick = QPushButton("快速临时连接", empty)
            b_quick.setFixedHeight(32)
            b_quick.setCursor(Qt.CursorShape.PointingHandCursor)
            b_quick.clicked.connect(self.quick_connect_requested.emit)
            row.addWidget(b_add)
            row.addWidget(b_quick)

            el.addWidget(lbl_e1)
            el.addWidget(lbl_e2)
            el.addSpacing(6)
            el.addLayout(row)
            self.content_layout.addWidget(empty)
            self.content_layout.addStretch()
            return

        name_by_id = {p.id: (p.name or p.host) for p in self._profiles if p.id}

        if self._view_mode == "table":
            self.scroll.setVisible(False)
            self.table_frame.setVisible(True)
            self._render_table(filtered, name_by_id)
            return

        self.table_frame.setVisible(False)
        self.scroll.setVisible(True)
        self._clear_layout(self.content_layout)

        cols = self._compute_cols()
        self._last_cols = cols
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        # 置顶与在线优先排在前面
        ordered = sorted(filtered, key=lambda p: (0 if p.id in self._online_ids else 1, 0 if p.pinned else 1, p.name or p.host))
        for idx, prof in enumerate(ordered):
            j_name = name_by_id.get(prof.jump_host_id, "") if prof.jump_host_id else ""
            card = _HostCard(prof, prof.id in self._online_ids, self._theme_name, jump_host_name=j_name, parent=self.content)
            card.connect_clicked.connect(self.connect_profile_requested.emit)
            card.new_tab_clicked.connect(self.new_tab_profile_requested.emit)
            card.edit_clicked.connect(self.edit_profile_requested.emit)
            card.duplicate_clicked.connect(self.duplicate_profile_requested.emit)
            card.pin_clicked.connect(self.pin_profile_requested.emit)
            card.delete_clicked.connect(self.delete_profile_requested.emit)
            grid.addWidget(card, idx // cols, idx % cols)
        grid.setColumnStretch(cols, 1)
        self.content_layout.addLayout(grid)
        self.content_layout.addStretch()

    def _render_table(self, profiles: List[ConnectionProfile], name_by_id: Dict[str, str]) -> None:
        self.host_table.setRowCount(0)
        t = get_theme_tokens(self._theme_name)
        mono_font = QFont("JetBrains Mono")
        mono_font.setPixelSize(12)
        ico_on = create_badge_icon("server_online", 14)
        ico_idle = create_badge_icon("server_idle", 14)

        for row_idx, prof in enumerate(profiles):
            online = prof.id in self._online_ids
            self.host_table.insertRow(row_idx)

            name_item = QTableWidgetItem(ico_on if online else ico_idle, prof.name)
            name_item.setData(Qt.ItemDataRole.UserRole, prof)
            self.host_table.setItem(row_idx, 0, name_item)

            addr_item = QTableWidgetItem(f"{prof.username}@{prof.host}:{prof.port}")
            addr_item.setFont(mono_font)
            self.host_table.setItem(row_idx, 1, addr_item)

            grp_parts = [prof.group or "默认分组"]
            if prof.jump_host_id:
                j_name = name_by_id.get(prof.jump_host_id, "")
                if j_name:
                    grp_parts.append(f"经由 {j_name}")
            self.host_table.setItem(row_idx, 2, QTableWidgetItem(" · ".join(grp_parts)))

            self.host_table.setItem(row_idx, 3, QTableWidgetItem("私钥" if prof.auth_type == "private_key" else "密码"))

            cell = QWidget(self.host_table)
            cell.setObjectName("TableActionCell")
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(6, 0, 6, 0)
            cl.setSpacing(5)

            btn_c = QPushButton("切入" if online else "连接", cell)
            btn_c.setFixedHeight(26)
            btn_c.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_c.setStyleSheet(
                f"QPushButton {{ background-color: {t['cta_bg']}; color: {t['cta_fg']}; "
                f"border: none; border-radius: 6px; padding: 0px 12px; font-size: 12px; }}"
                f"QPushButton:hover {{ background-color: {t['cta_hover']}; }}"
            )
            btn_c.clicked.connect(lambda _=False, p=prof: self.connect_profile_requested.emit(p))

            btn_e = QPushButton(cell)
            btn_e.setObjectName("IconBtnSm")
            btn_e.setIcon(create_line_icon("edit", t["icon_color"], 13))
            btn_e.setToolTip("编辑主机")
            btn_e.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_e.clicked.connect(lambda _=False, p=prof: self.edit_profile_requested.emit(p))

            btn_m = QPushButton(cell)
            btn_m.setObjectName("IconBtnSm")
            btn_m.setIcon(create_line_icon("more", t["icon_color"], 13))
            btn_m.setToolTip("更多操作")
            btn_m.setCursor(Qt.CursorShape.PointingHandCursor)
            m = QMenu(btn_m)
            act_nt = m.addAction("新开独立会话标签")
            act_nt.triggered.connect(lambda _=False, p=prof: self.new_tab_profile_requested.emit(p))
            act_pin = m.addAction("取消置顶" if prof.pinned else "置顶主机")
            act_pin.triggered.connect(lambda _=False, p=prof: self.pin_profile_requested.emit(p))
            act_dup = m.addAction("复制配置")
            act_dup.triggered.connect(lambda _=False, p=prof: self.duplicate_profile_requested.emit(p))
            m.addSeparator()
            act_del = m.addAction("删除主机")
            act_del.triggered.connect(lambda _=False, p=prof: self.delete_profile_requested.emit(p))
            btn_m.setMenu(m)

            cl.addWidget(btn_c)
            cl.addWidget(btn_e)
            cl.addWidget(btn_m)
            cl.addStretch()
            self.host_table.setCellWidget(row_idx, 4, cell)

    def _on_table_double_click(self, row: int, _col: int) -> None:
        item = self.host_table.item(row, 0)
        if item is not None:
            prof = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(prof, ConnectionProfile):
                self.connect_profile_requested.emit(prof)
