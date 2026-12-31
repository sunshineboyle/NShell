"""极简一键端口转发（SSH 本地隧道）管理弹窗。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n_utils import translate_error
from app.core.ssh_engine import RemoteSession
from app.core.store import ConfigStore, TunnelRule
from app.core.tunnel import TunnelManager
from app.ui.dialogs import show_error, show_warning


class TunnelDialog(QDialog):
    """可视化管理当前主机的本地端口转发（如把内网 MySQL/Redis/Web 映射到 127.0.0.1）。"""

    def __init__(
        self,
        parent: Optional[QWidget],
        store: ConfigStore,
        profile_id: str,
        host_label: str,
        session: Optional[RemoteSession],
        tunnel_mgr: TunnelManager,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"端口转发隧道 - {host_label}")
        self.resize(740, 480)
        self._store = store
        self._profile_id = profile_id
        self._session = session
        self._tunnel_mgr = tunnel_mgr

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        t = QLabel(f"端口转发（SSH 隧道）· {host_label}", self)
        t.setObjectName("AppTitle")
        sub = QLabel("将远程服务器内网端口安全映射到本机 127.0.0.1，方便直接用本地工具或浏览器访问", self)
        sub.setObjectName("MutedText")
        root.addWidget(t)
        root.addWidget(sub)

        # 极简一行新增表单
        add_card = QFrame(self)
        add_card.setObjectName("FormCard")
        al = QHBoxLayout(add_card)
        al.setContentsMargins(12, 10, 12, 10)
        al.setSpacing(8)

        self.inp_name = QLineEdit(add_card)
        self.inp_name.setPlaceholderText("备注名称（如：内网数据库）")
        self.inp_name.setFixedWidth(150)

        self.spn_lport = QSpinBox(add_card)
        self.spn_lport.setRange(1024, 65535)
        self.spn_lport.setValue(13306)
        self.spn_lport.setPrefix("本地 ")
        self.spn_lport.setFixedWidth(116)

        lbl_arrow = QLabel("→", add_card)
        lbl_arrow.setObjectName("SectionTitle")

        self.inp_rhost = QLineEdit("127.0.0.1", add_card)
        self.inp_rhost.setPlaceholderText("目标主机")
        self.inp_rhost.setFixedWidth(120)

        self.spn_rport = QSpinBox(add_card)
        self.spn_rport.setRange(1, 65535)
        self.spn_rport.setValue(3306)
        self.spn_rport.setPrefix("端口 ")
        self.spn_rport.setFixedWidth(108)

        btn_add = QPushButton("添加并开启", add_card)
        btn_add.setObjectName("PrimaryButton")
        btn_add.clicked.connect(self._add_and_start)

        al.addWidget(self.inp_name)
        al.addWidget(self.spn_lport)
        al.addWidget(lbl_arrow)
        al.addWidget(self.inp_rhost)
        al.addWidget(self.spn_rport)
        al.addWidget(btn_add)
        root.addWidget(add_card)

        # 规则列表
        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["名称", "映射规则", "状态", "连接数", "操作"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.resizeSection(0, 140)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(2, 74)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(3, 64)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(4, 195)
        root.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        lbl_tip = QLabel("提示：断开服务器或关闭 NShell 时会自动安全关闭全部隧道端口", self)
        lbl_tip.setObjectName("MutedText")
        btn_close = QPushButton("完成", self)
        btn_close.clicked.connect(self.accept)
        bottom.addWidget(lbl_tip, 1)
        bottom.addWidget(btn_close)
        root.addLayout(bottom)

        self._reload()

    def _reload(self) -> None:
        rules = self._store.list_tunnels(self._profile_id)
        self.table.setRowCount(len(rules))
        for r, rule in enumerate(rules):
            running = self._tunnel_mgr.is_running(rule.id)
            conns = self._tunnel_mgr.active_connections(rule.id)

            self.table.setItem(r, 0, QTableWidgetItem(rule.name))
            self.table.setItem(r, 1, QTableWidgetItem(f"{rule.local_host}:{rule.local_port}  →  {rule.remote_host}:{rule.remote_port}"))
            st_item = QTableWidgetItem("运行中" if running else "已停止")
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r, 2, st_item)

            c_item = QTableWidgetItem(str(conns))
            c_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r, 3, c_item)

            ops = QWidget(self.table)
            ol = QHBoxLayout(ops)
            ol.setContentsMargins(4, 2, 4, 2)
            ol.setSpacing(4)

            btn_toggle = QPushButton("停止" if running else "开启", ops)
            btn_toggle.setObjectName("MiniDanger" if running else "MiniPrimary")
            btn_toggle.clicked.connect(lambda _=False, rl=rule, is_on=running: self._toggle_rule(rl, is_on))

            btn_copy = QPushButton("复制", ops)
            btn_copy.setObjectName("MiniAction")
            btn_copy.setToolTip("复制本地映射地址")
            btn_copy.clicked.connect(lambda _=False, rl=rule: QGuiApplication.clipboard().setText(f"{rl.local_host}:{rl.local_port}"))

            btn_open = QPushButton("打开", ops)
            btn_open.setObjectName("MiniAction")
            btn_open.setToolTip("在系统浏览器中打开本地映射端口")
            btn_open.setEnabled(running)
            btn_open.clicked.connect(lambda _=False, rl=rule: QDesktopServices.openUrl(QUrl(f"http://{rl.local_host}:{rl.local_port}")))

            btn_del = QPushButton("删除", ops)
            btn_del.setObjectName("MiniDanger")
            btn_del.clicked.connect(lambda _=False, rid=rule.id: self._delete_rule(rid))

            ol.addWidget(btn_toggle)
            ol.addWidget(btn_copy)
            ol.addWidget(btn_open)
            ol.addWidget(btn_del)
            self.table.setCellWidget(r, 4, ops)

    def _add_and_start(self) -> None:
        rhost = self.inp_rhost.text().strip() or "127.0.0.1"
        lport = self.spn_lport.value()
        rport = self.spn_rport.value()
        name = self.inp_name.text().strip() or f"{lport} → {rhost}:{rport}"
        try:
            saved = self._store.save_tunnel(
                TunnelRule(
                    profile_id=self._profile_id,
                    name=name,
                    local_host="127.0.0.1",
                    local_port=lport,
                    remote_host=rhost,
                    remote_port=rport,
                )
            )
            if self._session is not None and self._session.is_connected:
                self._tunnel_mgr.start_tunnel(saved, self._session)
            self.inp_name.clear()
            self._reload()
        except Exception as exc:
            show_error(self, "开启隧道失败", translate_error(exc))

    def _toggle_rule(self, rule: TunnelRule, running: bool) -> None:
        if running:
            self._tunnel_mgr.stop_tunnel(rule.id)
            self._reload()
            return
        if self._session is None or not self._session.is_connected:
            show_warning(self, "尚未连接", "当前服务器未连接，无法开启端口转发")
            return
        try:
            self._tunnel_mgr.start_tunnel(rule, self._session)
            self._reload()
        except Exception as exc:
            show_error(self, "开启失败", translate_error(exc))

    def _delete_rule(self, rule_id: str) -> None:
        self._tunnel_mgr.stop_tunnel(rule_id)
        self._store.delete_tunnel(rule_id)
        self._reload()
