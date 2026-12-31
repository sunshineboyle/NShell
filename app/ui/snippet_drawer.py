"""卡片式常用快捷指令抽屉：分组筛选、完整换行说明、一键执行、一键群发多机巡检。"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.core.store import CommandSnippet


class _SnippetCard(QFrame):
    """单条常用指令精致圆角卡片：点「执行」即刻发送，点「群发」并发巡检全部在线主机。"""

    run_clicked = Signal(object)
    fill_clicked = Signal(object)
    broadcast_clicked = Signal(object)
    edit_clicked = Signal(object)
    delete_clicked = Signal(object)

    def __init__(self, snippet: CommandSnippet, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("SnippetCard")
        self._snippet = snippet

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        # 第一行：指令中文名称 + 分组微胶囊
        top = QHBoxLayout()
        top.setSpacing(6)
        lbl_name = QLabel(snippet.name, self)
        lbl_name.setObjectName("CardTitle")
        lbl_name.setWordWrap(True)
        pill = QLabel(snippet.group or "常用", self)
        pill.setObjectName("TagPill")
        top.addWidget(lbl_name, 1)
        top.addWidget(pill, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)

        # 第二行：完整自动换行的中文说明（彻底告别截断）
        if snippet.remark:
            lbl_desc = QLabel(snippet.remark, self)
            lbl_desc.setObjectName("MutedText")
            lbl_desc.setWordWrap(True)
            root.addWidget(lbl_desc)

        # 第三行：一行清爽操作栏（执行 / 群发 / 填充 / 更多）
        actions = QHBoxLayout()
        actions.setSpacing(4)

        btn_run = QPushButton("执行", self)
        btn_run.setObjectName("MiniPrimary")
        btn_run.setFixedHeight(24)
        btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_run.setToolTip("立即发送到当前打开的远程终端运行")
        btn_run.clicked.connect(lambda: self.run_clicked.emit(self._snippet))

        btn_bc = QPushButton("群发", self)
        btn_bc.setObjectName("MiniAction")
        btn_bc.setFixedHeight(24)
        btn_bc.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_bc.setToolTip("在所有已连接服务器上并发执行并对比结果")
        btn_bc.clicked.connect(lambda: self.broadcast_clicked.emit(self._snippet))

        btn_fill = QPushButton("填充", self)
        btn_fill.setObjectName("MiniAction")
        btn_fill.setFixedHeight(24)
        btn_fill.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_fill.setToolTip("仅输入到终端命令行，不自动回车")
        btn_fill.clicked.connect(lambda: self.fill_clicked.emit(self._snippet))

        btn_more = QPushButton("更多", self)
        btn_more.setObjectName("MiniAction")
        btn_more.setFixedHeight(24)
        btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        m = QMenu(self)
        act_e = m.addAction("编辑指令")
        act_e.triggered.connect(lambda: self.edit_clicked.emit(self._snippet))
        act_d = m.addAction("删除指令")
        act_d.triggered.connect(lambda: self.delete_clicked.emit(self._snippet))
        btn_more.setMenu(m)

        actions.addWidget(btn_run)
        actions.addWidget(btn_bc)
        actions.addWidget(btn_fill)
        actions.addStretch()
        actions.addWidget(btn_more)
        root.addLayout(actions)


class SnippetDrawerWidget(QFrame):
    """精致卡片式常用指令侧抽屉。"""

    add_requested = Signal()
    close_requested = Signal()
    run_requested = Signal(object)
    fill_requested = Signal(object)
    broadcast_requested = Signal(object)
    edit_requested = Signal(object)
    delete_requested = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("RightDrawer")
        self.setFixedWidth(296)
        self._snippets: List[CommandSnippet] = []
        self._active_group = "全部"
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QFrame(self)
        hdr.setObjectName("DrawerHeader")
        hdr.setFixedHeight(36)
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(12, 0, 8, 0)
        lbl = QLabel("常用指令库", hdr)
        lbl.setObjectName("SectionTitle")
        btn_add = QPushButton("+ 新增", hdr)
        btn_add.setObjectName("MiniPrimary")
        btn_add.setFixedHeight(24)
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self.add_requested.emit)
        btn_close = QPushButton("×", hdr)
        btn_close.setObjectName("IconBtnSm")
        btn_close.setToolTip("收起指令库")
        btn_close.clicked.connect(self.close_requested.emit)
        hl.addWidget(lbl)
        hl.addStretch()
        hl.addWidget(btn_add)
        hl.addWidget(btn_close)
        root.addWidget(hdr)

        # 搜索 + 分组筛选胶囊
        top_box = QFrame(self)
        top_box.setObjectName("DrawerSubBar")
        tv = QVBoxLayout(top_box)
        tv.setContentsMargins(10, 8, 10, 8)
        tv.setSpacing(6)

        self.inp_search = QLineEdit(top_box)
        self.inp_search.setPlaceholderText("搜索指令名称或用途...")
        self.inp_search.textChanged.connect(self._render_cards)
        tv.addWidget(self.inp_search)

        self.group_row_widget = QWidget(top_box)
        self.group_row = QGridLayout(self.group_row_widget)
        self.group_row.setContentsMargins(0, 0, 0, 0)
        self.group_row.setHorizontalSpacing(4)
        self.group_row.setVerticalSpacing(4)
        tv.addWidget(self.group_row_widget)
        root.addWidget(top_box)

        # 卡片滚动区
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_container = QWidget(self.scroll)
        self.cards_container.setObjectName("DrawerScrollContent")
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(10, 10, 10, 10)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch()
        self.scroll.setWidget(self.cards_container)
        root.addWidget(self.scroll, 1)

    def set_snippets(self, snippets: List[CommandSnippet]) -> None:
        self._snippets = list(snippets)
        self._rebuild_group_pills()
        self._render_cards()

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _rebuild_group_pills(self) -> None:
        self._clear_layout(self.group_row)
        groups = ["全部"]
        for s in self._snippets:
            g = s.group or "常用指令"
            if g not in groups:
                groups.append(g)
        if self._active_group not in groups:
            self._active_group = "全部"
        cols = 3
        for idx, g in enumerate(groups[:9]):
            btn = QPushButton(g, self.group_row_widget)
            btn.setObjectName("FilterPill")
            btn.setProperty("active", "true" if g == self._active_group else "false")
            btn.clicked.connect(lambda _=False, name=g: self._select_group(name))
            self.group_row.addWidget(btn, idx // cols, idx % cols)

    def _select_group(self, g: str) -> None:
        self._active_group = g
        self._rebuild_group_pills()
        self._render_cards()

    def _render_cards(self) -> None:
        self._clear_layout(self.cards_layout)
        kw = self.inp_search.text().strip().lower()
        shown = 0
        for s in self._snippets:
            if self._active_group != "全部" and (s.group or "常用指令") != self._active_group:
                continue
            hay = f"{s.name} {s.group} {s.remark}".lower()
            if kw and kw not in hay:
                continue
            card = _SnippetCard(s, self.cards_container)
            card.run_clicked.connect(self.run_requested.emit)
            card.fill_clicked.connect(self.fill_requested.emit)
            card.broadcast_clicked.connect(self.broadcast_requested.emit)
            card.edit_clicked.connect(self.edit_requested.emit)
            card.delete_clicked.connect(self.delete_requested.emit)
            self.cards_layout.addWidget(card)
            shown += 1

        if shown == 0:
            lbl = QLabel("未找到匹配的常用指令", self.cards_container)
            lbl.setObjectName("MutedText")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.cards_layout.addWidget(lbl)
        self.cards_layout.addStretch()
