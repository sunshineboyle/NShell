"""全局秒搜指令板（Ctrl+K）：一键秒连主机、直输 user@ip、秒跑指令与快捷动作。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)


@dataclass
class PaletteEntry:
    category: str
    title: str
    subtitle: str
    search_key: str
    action: Callable[[], None]


_DIRECT_SSH_RE = re.compile(r"^([A-Za-z0-9_.\-\u4e00-\u9fff]+)@([A-Za-z0-9_.\-]+)(?::(\d{1,5}))?$")


class CommandPaletteDialog(QDialog):
    """居中悬浮极简全局命令面板（快捷键 Ctrl+K 唤起）。"""

    def __init__(
        self,
        parent: Optional[QWidget],
        entries: List[PaletteEntry],
        on_direct_connect: Optional[Callable[[str, str, int], None]] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(560)
        self._entries = entries
        self._on_direct_connect = on_direct_connect
        self._visible_actions: List[Callable[[], None]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)

        card = QFrame(self)
        card.setObjectName("PaletteCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        top = QHBoxLayout()
        self.inp_query = QLineEdit(card)
        self.inp_query.setPlaceholderText("搜索主机、指令、功能，或直接输入 user@ip 回车连接...")
        self.inp_query.textChanged.connect(self._refresh_list)
        self.inp_query.installEventFilter(self)
        lbl_esc = QLabel("ESC 退出", card)
        lbl_esc.setObjectName("TagPill")
        top.addWidget(self.inp_query, 1)
        top.addWidget(lbl_esc)
        cl.addLayout(top)

        self.list_widget = QListWidget(card)
        self.list_widget.setMaximumHeight(320)
        self.list_widget.itemActivated.connect(self._trigger_current)
        self.list_widget.itemClicked.connect(self._trigger_current)
        cl.addWidget(self.list_widget)

        hint = QLabel("↑↓ 选择 · 回车直达 · 支持直接输入 账号@服务器地址 快速连接", card)
        hint.setObjectName("MutedText")
        cl.addWidget(hint)

        outer.addWidget(card)
        self._refresh_list()
        self.inp_query.setFocus()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.inp_query and event.type() == event.Type.KeyPress:
            if isinstance(event, QKeyEvent):
                if event.key() == Qt.Key.Key_Down:
                    cur = self.list_widget.currentRow()
                    if cur + 1 < self.list_widget.count():
                        self.list_widget.setCurrentRow(cur + 1)
                    return True
                if event.key() == Qt.Key.Key_Up:
                    cur = self.list_widget.currentRow()
                    if cur > 0:
                        self.list_widget.setCurrentRow(cur - 1)
                    return True
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._trigger_current()
                    return True
                if event.key() == Qt.Key.Key_Escape:
                    self.reject()
                    return True
        return super().eventFilter(obj, event)

    def _refresh_list(self) -> None:
        kw = self.inp_query.text().strip()
        low = kw.lower()
        self.list_widget.clear()
        self._visible_actions.clear()

        # 如果用户输入了 user@host[:port]，置顶提供直接秒连入口
        m = _DIRECT_SSH_RE.match(kw)
        if m and self._on_direct_connect is not None:
            user, host, port_s = m.group(1), m.group(2), m.group(3)
            port = int(port_s) if port_s and 1 <= int(port_s) <= 65535 else 22
            it = QListWidgetItem(f"【秒连】快速连接 {user}@{host}:{port}\n直接打开快速连接表单并自动填充地址与账号")
            self.list_widget.addItem(it)
            self._visible_actions.append(lambda u=user, h=host, p=port: self._on_direct_connect(u, h, p))

        for entry in self._entries:
            if low and low not in entry.search_key.lower() and low not in entry.title.lower() and low not in entry.subtitle.lower():
                continue
            text = f"【{entry.category}】{entry.title}"
            if entry.subtitle:
                text += f"  —  {entry.subtitle}"
            self.list_widget.addItem(QListWidgetItem(text))
            self._visible_actions.append(entry.action)
            if len(self._visible_actions) >= 18:
                break

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _trigger_current(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._visible_actions):
            action = self._visible_actions[row]
            self.accept()
            action()
