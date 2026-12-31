"""全中文现代卡片式对话框：连接配置、安全护盾拦截、多机并发巡检对比、权限九宫格、在线文本编辑与系统设置。"""

from __future__ import annotations

import html
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n_utils import format_mode_cn, translate_error
from app.core.smart_features import (
    DangerMatch,
    compute_line_highlights,
    render_template_command,
    run_single_command,
)
from app.core.ssh_engine import RemoteSession, test_connection
from app.core.store import AppSettings, CommandSnippet, ConfigStore, ConnectionProfile, HighlightRule
from app.ui.theme import TERMINAL_THEMES, UI_THEMES


# ---------- 纯中文基础消息框封装（避免系统默认英文按钮） ----------


def show_info(parent: Optional[QWidget], title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(title)
    box.setText(text)
    btn_ok = box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(btn_ok)
    box.exec()


def show_warning(parent: Optional[QWidget], title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setText(text)
    btn_ok = box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(btn_ok)
    box.exec()


def show_error(parent: Optional[QWidget], title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle(title)
    box.setText(text)
    btn_ok = box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(btn_ok)
    box.exec()


def show_confirm(parent: Optional[QWidget], title: str, text: str, confirm_label: str = "确定") -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setText(text)
    btn_yes = box.addButton(confirm_label, QMessageBox.ButtonRole.AcceptRole)
    btn_no = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_no)
    box.exec()
    return box.clickedButton() == btn_yes


def ask_text(parent: Optional[QWidget], title: str, label: str, default_value: str = "", placeholder: str = "") -> Tuple[str, bool]:
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setMinimumWidth(420)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(12)

    lbl = QLabel(label, dlg)
    lbl.setObjectName("SectionTitle")
    inp = QLineEdit(default_value, dlg)
    if placeholder:
        inp.setPlaceholderText(placeholder)
    inp.selectAll()
    layout.addWidget(lbl)
    layout.addWidget(inp)

    btn_row = QHBoxLayout()
    btn_row.addStretch()
    btn_cancel = QPushButton("取消", dlg)
    btn_ok = QPushButton("确定", dlg)
    btn_ok.setObjectName("PrimaryButton")
    btn_ok.setDefault(True)
    btn_row.addWidget(btn_cancel)
    btn_row.addWidget(btn_ok)
    layout.addLayout(btn_row)

    btn_cancel.clicked.connect(dlg.reject)
    btn_ok.clicked.connect(dlg.accept)
    inp.returnPressed.connect(dlg.accept)

    if dlg.exec() == QDialog.DialogCode.Accepted:
        return inp.text().strip(), True
    return "", False


def ask_passphrase_dialog(
    parent: Optional[QWidget],
    title: str,
    prompt: str,
    confirm: bool = False,
) -> Tuple[str, bool]:
    """加密备份导出/导入口令输入弹窗。"""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setFixedWidth(430)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(20, 18, 20, 16)
    lay.setSpacing(10)

    lbl = QLabel(prompt, dlg)
    lbl.setWordWrap(True)
    lay.addWidget(lbl)

    inp1 = QLineEdit(dlg)
    inp1.setEchoMode(QLineEdit.EchoMode.Password)
    inp1.setPlaceholderText("请输入加密/解密口令（至少 4 位）")
    lay.addWidget(inp1)

    inp2: Optional[QLineEdit] = None
    if confirm:
        inp2 = QLineEdit(dlg)
        inp2.setEchoMode(QLineEdit.EchoMode.Password)
        inp2.setPlaceholderText("请再次输入口令确认")
        lay.addWidget(inp2)

    row = QHBoxLayout()
    row.addStretch()
    btn_cancel = QPushButton("取消", dlg)
    btn_ok = QPushButton("确定", dlg)
    btn_ok.setObjectName("PrimaryButton")
    btn_ok.setDefault(True)
    row.addWidget(btn_cancel)
    row.addWidget(btn_ok)
    lay.addLayout(row)

    def _on_ok() -> None:
        p1 = inp1.text().strip()
        if len(p1) < 4:
            show_warning(dlg, "口令过短", "请至少输入 4 个字符作为备份保护口令")
            return
        if inp2 is not None and p1 != inp2.text().strip():
            show_warning(dlg, "口令不一致", "两次输入的口令不一致，请重新核对")
            return
        dlg.accept()

    btn_cancel.clicked.connect(dlg.reject)
    btn_ok.clicked.connect(_on_ok)
    inp1.returnPressed.connect(_on_ok)
    if inp2 is not None:
        inp2.returnPressed.connect(_on_ok)

    if dlg.exec() == QDialog.DialogCode.Accepted:
        return inp1.text().strip(), True
    return "", False


# ---------- 异步连接测试线程 ----------


class _ConnectionTestThread(QThread):
    finished_result = Signal(bool, str)

    def __init__(self, profile: ConnectionProfile, store: Optional[ConfigStore], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._profile = profile
        self._store = store

    def run(self) -> None:
        try:
            elapsed = test_connection(self._profile, self._store)
            ms = int(elapsed * 1000)
            self.finished_result.emit(True, f"连接测试成功，服务器响应正常（耗时 {ms} 毫秒）")
        except Exception as exc:
            self.finished_result.emit(False, translate_error(exc))


# ---------- 现代卡片式新建/编辑/快速连接对话框（零多余空白、零错位控件） ----------


class ConnectionDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget],
        store: Optional[ConfigStore] = None,
        profile: Optional[ConnectionProfile] = None,
        quick_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._quick_mode = quick_mode
        self._origin = profile
        self._test_thread: Optional[_ConnectionTestThread] = None
        self._auth_mode = "private_key" if (profile and profile.auth_type == "private_key") else "password"

        if quick_mode:
            self.setWindowTitle("快速连接服务器")
        elif profile and profile.id:
            self.setWindowTitle("编辑服务器连接")
        else:
            self.setWindowTitle("新建服务器连接")

        self.setFixedWidth(540)
        self._build_ui(profile)

    def _build_ui(self, prof: Optional[ConnectionProfile]) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        # 严格贴合内容自适应高度，展开/收起高级设置或切换私钥时自动精准伸缩，彻底杜绝多余空白
        root.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        hdr_sub = QLabel("凭据将采用本机独立密钥对称加密保存，绝不明文落盘", self)
        hdr_sub.setObjectName("MutedText")
        hdr_sub.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        root.addWidget(hdr_sub)

        # 卡片 1：核心连接信息（严格按模式创建控件，绝不产生任何隐藏错位控件）
        card_basic = QFrame(self)
        card_basic.setObjectName("FormCard")
        basic_grid = QGridLayout(card_basic)
        basic_grid.setContentsMargins(16, 14, 16, 14)
        basic_grid.setHorizontalSpacing(10)
        basic_grid.setVerticalSpacing(10)

        self.inp_name: Optional[QLineEdit] = None
        self.inp_group: Optional[QComboBox] = None
        self._name_manually_edited: bool = bool(prof and prof.name.strip() and prof.name.strip() != prof.host.strip())
        row_idx = 0

        # 第一行永远是「服务器地址 + 端口」，打开弹窗光标直达服务器地址框
        self.inp_host = QLineEdit(prof.host if prof else "", card_basic)
        self.inp_host.setPlaceholderText("服务器地址，例如：192.168.1.100")
        self.inp_host.textChanged.connect(self._on_host_changed)

        self.inp_port = QSpinBox(card_basic)
        self.inp_port.setRange(1, 65535)
        self.inp_port.setValue(prof.port if prof else 22)
        self.inp_port.setFixedWidth(96)

        self.inp_user = QLineEdit(prof.username if prof else "", card_basic)
        self.inp_user.setPlaceholderText("请输入登录用户名")

        basic_grid.addWidget(QLabel("服务器地址", card_basic), row_idx, 0)
        basic_grid.addWidget(self.inp_host, row_idx, 1)
        basic_grid.addWidget(QLabel("端口", card_basic), row_idx, 2)
        basic_grid.addWidget(self.inp_port, row_idx, 3)
        row_idx += 1

        basic_grid.addWidget(QLabel("登录账号", card_basic), row_idx, 0)
        basic_grid.addWidget(self.inp_user, row_idx, 1, 1, 3)
        row_idx += 1

        if not self._quick_mode:
            self.inp_name = QLineEdit(prof.name if prof else "", card_basic)
            self.inp_name.setPlaceholderText("选填，留空时默认与服务器地址同步")
            self.inp_name.textEdited.connect(self._on_name_edited)

            self.inp_group = QComboBox(card_basic)
            self.inp_group.setEditable(True)
            self.inp_group.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.inp_group.setMinimumWidth(136)
            if self.inp_group.lineEdit() is not None:
                self.inp_group.lineEdit().setPlaceholderText("选择或输入新分组")
            groups = ["默认分组"]
            if self._store is not None:
                for item in self._store.list_connections():
                    g = (item.group or "").strip()
                    if g and g not in groups:
                        groups.append(g)
            cur_group = (prof.group or "").strip() if prof else "默认分组"
            if cur_group and cur_group not in groups:
                groups.append(cur_group)
            for g in groups:
                self.inp_group.addItem(g)
            self.inp_group.setCurrentText(cur_group or "默认分组")

            basic_grid.addWidget(QLabel("连接名称", card_basic), row_idx, 0)
            basic_grid.addWidget(self.inp_name, row_idx, 1)
            basic_grid.addWidget(QLabel("分组", card_basic), row_idx, 2)
            basic_grid.addWidget(self.inp_group, row_idx, 3)
            row_idx += 1

        # 跳板机 / 堡垒机一键多跳中转（ProxyJump）
        self.cmb_jump_host = QComboBox(card_basic)
        self.cmb_jump_host.addItem("直连（不使用跳板机）", "")
        cur_id = prof.id if (prof and not self._quick_mode) else ""
        if self._store is not None:
            for item in self._store.list_connections():
                if item.id and item.id != cur_id:
                    self.cmb_jump_host.addItem(f"{item.name}（{item.username}@{item.host}:{item.port}）", item.id)
        if prof and prof.jump_host_id:
            j_idx = self.cmb_jump_host.findData(prof.jump_host_id)
            if j_idx >= 0:
                self.cmb_jump_host.setCurrentIndex(j_idx)
        basic_grid.addWidget(QLabel("跳板机", card_basic), row_idx, 0)
        basic_grid.addWidget(self.cmb_jump_host, row_idx, 1, 1, 3)

        basic_grid.setColumnStretch(1, 3)
        basic_grid.setColumnStretch(3, 1)
        root.addWidget(card_basic)

        # 卡片 2：身份认证（现代分段胶囊切换，按需显示，绝无多余大空白）
        card_auth = QFrame(self)
        card_auth.setObjectName("FormCard")
        auth_v = QVBoxLayout(card_auth)
        auth_v.setContentsMargins(16, 14, 16, 14)
        auth_v.setSpacing(10)

        seg_row = QHBoxLayout()
        seg_row.setSpacing(6)
        lbl_auth = QLabel("认证方式", card_auth)
        lbl_auth.setObjectName("SectionTitle")
        seg_row.addWidget(lbl_auth)
        seg_row.addStretch()

        self.btn_mode_pw = QPushButton("密码登录", card_auth)
        self.btn_mode_pw.setObjectName("SegBtn")
        self.btn_mode_pw.clicked.connect(lambda: self._switch_auth_mode("password"))

        self.btn_mode_key = QPushButton("私钥登录", card_auth)
        self.btn_mode_key.setObjectName("SegBtn")
        self.btn_mode_key.clicked.connect(lambda: self._switch_auth_mode("private_key"))

        seg_row.addWidget(self.btn_mode_pw)
        seg_row.addWidget(self.btn_mode_key)
        auth_v.addLayout(seg_row)

        # 密码登录输入区
        self.pw_box = QWidget(card_auth)
        pw_row = QHBoxLayout(self.pw_box)
        pw_row.setContentsMargins(0, 2, 0, 0)
        pw_row.setSpacing(8)
        self.inp_password = QLineEdit(prof.password if prof else "", self.pw_box)
        self.inp_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_password.setPlaceholderText("请输入服务器登录密码")
        self.btn_toggle_pw = QPushButton("显示", self.pw_box)
        self.btn_toggle_pw.setObjectName("MiniAction")
        self.btn_toggle_pw.setFixedWidth(56)
        self.btn_toggle_pw.clicked.connect(self._toggle_password_visible)
        pw_row.addWidget(self.inp_password, 1)
        pw_row.addWidget(self.btn_toggle_pw)
        auth_v.addWidget(self.pw_box)

        # 私钥登录输入区
        self.key_box = QWidget(card_auth)
        key_form = QFormLayout(self.key_box)
        key_form.setContentsMargins(0, 2, 0, 0)
        key_form.setSpacing(8)

        key_path_row = QHBoxLayout()
        self.inp_key_path = QLineEdit(prof.private_key_path if prof else "", self.key_box)
        self.inp_key_path.setPlaceholderText("选择本地私钥文件，或在下方直接粘贴私钥内容")
        btn_browse_key = QPushButton("浏览", self.key_box)
        btn_browse_key.setObjectName("MiniPrimary")
        btn_browse_key.clicked.connect(self._browse_private_key)
        key_path_row.addWidget(self.inp_key_path, 1)
        key_path_row.addWidget(btn_browse_key)

        self.inp_key_text = QPlainTextEdit(prof.private_key if prof else "", self.key_box)
        self.inp_key_text.setPlaceholderText("可选：直接粘贴私钥文本内容（自动加密保存）")
        self.inp_key_text.setFixedHeight(78)

        self.inp_passphrase = QLineEdit(prof.passphrase if prof else "", self.key_box)
        self.inp_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_passphrase.setPlaceholderText("若私钥未设保护口令可留空")

        key_form.addRow("私钥文件", key_path_row)
        key_form.addRow("私钥内容", self.inp_key_text)
        key_form.addRow("保护口令", self.inp_passphrase)
        auth_v.addWidget(self.key_box)

        root.addWidget(card_auth)

        # 快速连接保存选项（严格仅在快速模式下创建与展示，彻底杜绝悬浮错位）
        self.chk_save_quick: Optional[QCheckBox] = None
        if self._quick_mode:
            self.chk_save_quick = QCheckBox("连接的同时保存到「主机管理」列表", self)
            self.chk_save_quick.setChecked(False)
            root.addWidget(self.chk_save_quick)

        # 折叠式「更多高级设置」（默认收起，保持弹窗极其清爽干练）
        adv_toggle_row = QHBoxLayout()
        self.btn_adv_toggle = QPushButton("展开高级设置（默认目录、终端配色、超时与备注）", self)
        self.btn_adv_toggle.setObjectName("MiniAction")
        self.btn_adv_toggle.clicked.connect(self._toggle_advanced)
        adv_toggle_row.addWidget(self.btn_adv_toggle)
        adv_toggle_row.addStretch()
        root.addLayout(adv_toggle_row)

        self.card_adv = QFrame(self)
        self.card_adv.setObjectName("FormCard")
        adv_grid = QGridLayout(self.card_adv)
        adv_grid.setContentsMargins(16, 12, 16, 12)
        adv_grid.setHorizontalSpacing(10)
        adv_grid.setVerticalSpacing(8)

        self.inp_default_dir = QLineEdit(prof.default_dir if prof else "", self.card_adv)
        self.inp_default_dir.setPlaceholderText("选填，留空时自动进入用户主目录")

        self.cmb_theme = QComboBox(self.card_adv)
        self.cmb_theme.addItem("跟随全局默认配色", "")
        for key, item in TERMINAL_THEMES.items():
            self.cmb_theme.addItem(item["label"], key)
        if prof and prof.terminal_theme:
            idx = self.cmb_theme.findData(prof.terminal_theme)
            if idx >= 0:
                self.cmb_theme.setCurrentIndex(idx)

        self.spn_timeout = QSpinBox(self.card_adv)
        self.spn_timeout.setRange(3, 120)
        self.spn_timeout.setValue(prof.timeout_seconds if prof else 15)
        self.spn_timeout.setSuffix(" 秒")

        self.spn_keepalive = QSpinBox(self.card_adv)
        self.spn_keepalive.setRange(5, 600)
        self.spn_keepalive.setValue(prof.keepalive_seconds if prof else 30)
        self.spn_keepalive.setSuffix(" 秒")

        adv_grid.addWidget(QLabel("默认目录", self.card_adv), 0, 0)
        adv_grid.addWidget(self.inp_default_dir, 0, 1, 1, 3)
        adv_grid.addWidget(QLabel("终端配色", self.card_adv), 1, 0)
        adv_grid.addWidget(self.cmb_theme, 1, 1)
        adv_grid.addWidget(QLabel("连接超时", self.card_adv), 1, 2)
        adv_grid.addWidget(self.spn_timeout, 1, 3)
        adv_grid.addWidget(QLabel("心跳保活", self.card_adv), 2, 0)
        adv_grid.addWidget(self.spn_keepalive, 2, 1)

        self.chk_pinned: Optional[QCheckBox] = None
        self.inp_remark: Optional[QLineEdit] = None
        if not self._quick_mode:
            self.chk_pinned = QCheckBox("置顶到主机页最上方", self.card_adv)
            self.chk_pinned.setChecked(bool(prof.pinned) if prof else False)
            self.inp_remark = QLineEdit(prof.remark if prof else "", self.card_adv)
            self.inp_remark.setPlaceholderText("选填：记录服务器用途或负责人")
            adv_grid.addWidget(self.chk_pinned, 2, 2, 1, 2)
            adv_grid.addWidget(QLabel("备注说明", self.card_adv), 3, 0)
            adv_grid.addWidget(self.inp_remark, 3, 1, 1, 3)
        self.card_adv.setVisible(False)
        root.addWidget(self.card_adv)

        self.lbl_test_status = QLabel("", self)
        self.lbl_test_status.setObjectName("MutedText")
        self.lbl_test_status.setWordWrap(True)
        self.lbl_test_status.setVisible(False)
        root.addWidget(self.lbl_test_status)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_test = QPushButton("测试连通性", self)
        self.btn_test.clicked.connect(self._run_test)
        btn_row.addWidget(self.btn_test)
        btn_row.addStretch()

        btn_cancel = QPushButton("取消", self)
        btn_ok = QPushButton("立即连接" if self._quick_mode else "保存主机", self)
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.setDefault(True)
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._on_submit)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        root.addLayout(btn_row)

        self._switch_auth_mode(self._auth_mode)
        self.inp_host.setFocus()

    def _switch_auth_mode(self, mode: str) -> None:
        self._auth_mode = mode
        is_pw = mode == "password"
        self.pw_box.setVisible(is_pw)
        self.key_box.setVisible(not is_pw)
        for btn, active in ((self.btn_mode_pw, is_pw), (self.btn_mode_key, not is_pw)):
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.adjustSize()

    def _toggle_advanced(self) -> None:
        show = not self.card_adv.isVisible()
        self.card_adv.setVisible(show)
        self.btn_adv_toggle.setText("收起高级设置" if show else "展开高级设置（默认目录、终端配色、超时与备注）")
        self.adjustSize()

    def _toggle_password_visible(self) -> None:
        if self.inp_password.echoMode() == QLineEdit.EchoMode.Password:
            self.inp_password.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_toggle_pw.setText("隐藏")
        else:
            self.inp_password.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_toggle_pw.setText("显示")

    def _browse_private_key(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "选择本地私钥文件", "", "所有文件 (*)")
        if file_path:
            self.inp_key_path.setText(file_path)

    def _on_name_edited(self, text: str) -> None:
        self._name_manually_edited = bool(text.strip())

    def _on_host_changed(self, text: str) -> None:
        if not self._quick_mode and self.inp_name is not None and not self._name_manually_edited:
            self.inp_name.setText(text.strip())

    def build_profile(self) -> ConnectionProfile:
        host = self.inp_host.text().strip()
        user = self.inp_user.text().strip()
        name = self.inp_name.text().strip() if self.inp_name is not None else ""
        if self._quick_mode:
            name = f"{user}@{host}" if host and user else "临时远程连接"
        elif not name:
            name = host
        group = (self.inp_group.currentText().strip() if self.inp_group is not None else "") or "默认分组"
        return ConnectionProfile(
            id=self._origin.id if (self._origin and not self._quick_mode) else "",
            name=name,
            group=group,
            host=host,
            port=self.inp_port.value(),
            username=user,
            auth_type=self._auth_mode,
            password=self.inp_password.text(),
            private_key=self.inp_key_text.toPlainText().strip(),
            private_key_path=self.inp_key_path.text().strip(),
            passphrase=self.inp_passphrase.text(),
            default_dir=self.inp_default_dir.text().strip(),
            terminal_theme=str(self.cmb_theme.currentData() or ""),
            jump_host_id=str(self.cmb_jump_host.currentData() or ""),
            timeout_seconds=self.spn_timeout.value(),
            keepalive_seconds=self.spn_keepalive.value(),
            pinned=bool(self.chk_pinned.isChecked()) if self.chk_pinned is not None else False,
            remark=self.inp_remark.text().strip() if self.inp_remark is not None else "",
        )

    def should_save_quick_profile(self) -> bool:
        return bool(self._quick_mode and self.chk_save_quick is not None and self.chk_save_quick.isChecked())

    def _validate(self) -> Optional[str]:
        prof = self.build_profile()
        if not self._quick_mode and not prof.name:
            return "请填写连接名称"
        if not prof.host:
            return "请填写服务器地址"
        if not prof.username:
            return "请填写登录账号"
        if prof.auth_type == "password" and not prof.password:
            return "请填写登录密码"
        if prof.auth_type == "private_key" and not prof.private_key and not prof.private_key_path:
            return "请选择本地私钥文件或粘贴私钥内容"
        return None

    def _run_test(self) -> None:
        err = self._validate()
        if err:
            show_warning(self, "信息不完整", err)
            return
        prof = self.build_profile()
        self.btn_test.setEnabled(False)
        self.lbl_test_status.setVisible(True)
        self.lbl_test_status.setText("正在测试服务器连通性，请稍候...")
        self.lbl_test_status.setObjectName("StatusConnecting")
        self.lbl_test_status.style().polish(self.lbl_test_status)
        self.adjustSize()

        self._test_thread = _ConnectionTestThread(prof, self._store, self)
        self._test_thread.finished_result.connect(self._on_test_done)
        self._test_thread.start()

    def _on_test_done(self, ok: bool, message: str) -> None:
        self.btn_test.setEnabled(True)
        self.lbl_test_status.setText(message)
        self.lbl_test_status.setObjectName("StatusOnline" if ok else "StatusOffline")
        self.lbl_test_status.style().polish(self.lbl_test_status)

    def _on_submit(self) -> None:
        err = self._validate()
        if err:
            show_warning(self, "信息不完整", err)
            return
        self.accept()


# ---------- 特色功能弹窗 1：高危命令安全护盾拦截确认 ----------


class DangerCommandDialog(QDialog):
    """拦截高危破坏性命令，防止生产误删、误重启或误删库。"""

    def __init__(self, parent: Optional[QWidget], match: DangerMatch, host_label: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("安全护盾 - 高危命令拦截提示")
        self.setMinimumWidth(490)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        # 顶部警示卡
        banner = QFrame(self)
        banner.setObjectName("DangerBanner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(16, 14, 16, 14)
        bl.setSpacing(6)

        row_top = QHBoxLayout()
        pill = QLabel(match.level, banner)
        pill.setObjectName("DangerPill")
        title = QLabel(match.title, banner)
        title.setObjectName("CardTitle")
        row_top.addWidget(pill)
        row_top.addWidget(title, 1)
        bl.addLayout(row_top)

        desc = QLabel(match.reason, banner)
        desc.setWordWrap(True)
        desc.setObjectName("MutedText")
        bl.addWidget(desc)
        root.addWidget(banner)

        lbl_host = QLabel(f"目标服务器：{host_label}", self)
        lbl_host.setObjectName("MutedText")
        root.addWidget(lbl_host)

        cmd_box = QPlainTextEdit(match.command, self)
        cmd_box.setReadOnly(True)
        cmd_box.setMaximumHeight(72)
        font = QFont("Consolas", 11)
        cmd_box.setFont(font)
        root.addWidget(cmd_box)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_proceed = QPushButton("已知晓风险，继续执行", self)
        btn_proceed.setObjectName("DangerButton")
        btn_cancel = QPushButton("取消执行（推荐）", self)
        btn_cancel.setObjectName("PrimaryButton")
        btn_cancel.setDefault(True)
        btn_proceed.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_proceed)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        root.addLayout(btn_row)


# ---------- 特色功能弹窗 2：多机并发群发巡检与结果对比 ----------


class _BatchRunWorker(QThread):
    host_done = Signal(str, bool, str, int)  # host_label, ok, output, elapsed_ms
    all_done = Signal()

    def __init__(self, targets: List[Tuple[str, RemoteSession]], command: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._targets = targets
        self._command = command

    def run(self) -> None:
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(self._targets)))) as pool:
            futs = {pool.submit(run_single_command, sess, self._command): label for label, sess in self._targets}
            for fut in as_completed(futs):
                label = futs[fut]
                try:
                    ok, out, ms = fut.result()
                except Exception as exc:
                    ok, out, ms = False, translate_error(exc), 0
                self.host_done.emit(label, ok, out, ms)
        self.all_done.emit()


def _format_colored_terminal_html(text: str) -> str:
    """将多机巡检输出转为带关键词高亮的暗色等宽 HTML 视图。"""
    lines_html: List[str] = []
    for raw in (text or "").splitlines():
        hl = compute_line_highlights(raw)
        if not hl:
            lines_html.append(html.escape(raw))
            continue
        buf: List[str] = []
        i = 0
        n = len(raw)
        while i < n:
            color = hl.get(i)
            j = i + 1
            while j < n and hl.get(j) == color:
                j += 1
            seg = html.escape(raw[i:j])
            if color:
                buf.append(f'<span style="color:{color};">{seg}</span>')
            else:
                buf.append(seg)
            i = j
        lines_html.append("".join(buf))
    body = "<br>".join(lines_html)
    return f'<pre style="margin:0;font-family:Consolas,Microsoft YaHei UI;font-size:9.5pt;line-height:1.45;color:#E5E7EB;">{body}</pre>'


class BatchInspectDialog(QDialog):
    """高颜值终端风多机并发群发巡检与并排对比面板。"""

    def __init__(
        self,
        parent: Optional[QWidget],
        sessions: List[Tuple[str, RemoteSession]],
        initial_command: str = "",
        command_title: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("多机并发巡检")
        self.resize(960, 640)
        self._sessions = sessions
        self._worker: Optional[_BatchRunWorker] = None
        self._checks: List[Tuple[QPushButton, str, RemoteSession]] = []
        self._result_widgets: Dict[str, Tuple[QLabel, QLabel, QTextEdit]] = {}
        self._raw_outputs: Dict[str, str] = {}
        self._two_col = len(sessions) >= 2

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # 顶栏：标题 + 视图切换（单列 / 双列并排）
        hdr = QHBoxLayout()
        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        top_title = QLabel("多机并发巡检" + (f" · {command_title}" if command_title else ""), self)
        top_title.setObjectName("AppTitle")
        top_sub = QLabel("点选参与主机，一条指令并发执行、自动高亮关键状态并同屏对比结果", self)
        top_sub.setObjectName("MutedText")
        t_box.addWidget(top_title)
        t_box.addWidget(top_sub)
        hdr.addLayout(t_box, 1)

        self.btn_col_mode = QPushButton("切换单列视图" if self._two_col else "切换双列对比", self)
        self.btn_col_mode.setObjectName("MiniAction")
        self.btn_col_mode.clicked.connect(self._toggle_cols)
        hdr.addWidget(self.btn_col_mode)
        root.addLayout(hdr)

        # 精致主机胶囊勾选栏
        host_card = QFrame(self)
        host_card.setObjectName("FormCard")
        hc_layout = QHBoxLayout(host_card)
        hc_layout.setContentsMargins(12, 8, 12, 8)
        hc_layout.setSpacing(6)
        hc_layout.addWidget(QLabel("目标主机：", host_card))
        for label, sess in sessions:
            btn = QPushButton(f"● {label}", host_card)
            btn.setObjectName("FilterPill")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setProperty("active", "true")
            btn.toggled.connect(lambda checked, b=btn: self._style_host_pill(b, checked))
            self._checks.append((btn, label, sess))
            hc_layout.addWidget(btn)
        hc_layout.addStretch()
        root.addWidget(host_card)

        # 命令输入条
        cmd_row = QHBoxLayout()
        cmd_row.setSpacing(8)
        self.inp_cmd = QLineEdit(initial_command, self)
        self.inp_cmd.setPlaceholderText("输入巡检命令，例如：df -h 或 uptime，回车并发执行")
        self.inp_cmd.returnPressed.connect(self._start_run)
        self.btn_run = QPushButton("立即并发执行", self)
        self.btn_run.setObjectName("PrimaryButton")
        self.btn_run.clicked.connect(self._start_run)
        cmd_row.addWidget(self.inp_cmd, 1)
        cmd_row.addWidget(self.btn_run)
        root.addLayout(cmd_row)

        # 结果对比网格滚动区
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.res_container = QWidget(self.scroll)
        self.res_container.setObjectName("HostsScrollContent")
        self.res_grid = QGridLayout(self.res_container)
        self.res_grid.setContentsMargins(0, 2, 4, 4)
        self.res_grid.setSpacing(12)
        self.scroll.setWidget(self.res_container)
        root.addWidget(self.scroll, 1)

        bottom = QHBoxLayout()
        self.lbl_progress = QLabel("就绪：点击「立即并发执行」开始巡检", self)
        self.lbl_progress.setObjectName("MutedText")
        self.btn_export = QPushButton("导出汇总报告", self)
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._export_report)
        btn_close = QPushButton("关闭", self)
        btn_close.clicked.connect(self.accept)
        bottom.addWidget(self.lbl_progress, 1)
        bottom.addWidget(self.btn_export)
        bottom.addWidget(btn_close)
        root.addLayout(bottom)

        if initial_command.strip() and sessions:
            self._start_run()

    @staticmethod
    def _style_host_pill(btn: QPushButton, checked: bool) -> None:
        btn.setProperty("active", "true" if checked else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _toggle_cols(self) -> None:
        self._two_col = not self._two_col
        self.btn_col_mode.setText("切换单列视图" if self._two_col else "切换双列对比")
        # 重新排布已有卡片
        cards = []
        while self.res_grid.count():
            it = self.res_grid.takeAt(0)
            if it.widget() is not None:
                cards.append(it.widget())
        cols = 2 if (self._two_col and len(cards) > 1) else 1
        for idx, card in enumerate(cards):
            self.res_grid.addWidget(card, idx // cols, idx % cols)

    def _clear_results(self) -> None:
        self._result_widgets.clear()
        self._raw_outputs.clear()
        while self.res_grid.count():
            item = self.res_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _start_run(self) -> None:
        cmd = self.inp_cmd.text().strip()
        if not cmd:
            show_warning(self, "未输入指令", "请先输入要并发执行的命令内容")
            return
        targets = [(lbl, sess) for btn, lbl, sess in self._checks if btn.isChecked()]
        if not targets:
            show_warning(self, "未选择主机", "请至少点选一台在线服务器")
            return

        self._clear_results()
        cols = 2 if (self._two_col and len(targets) > 1) else 1
        for idx, (label, _) in enumerate(targets):
            card = QFrame(self.res_container)
            card.setObjectName("FormCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(8)

            hdr = QHBoxLayout()
            l_name = QLabel(label, card)
            l_name.setObjectName("CardTitle")
            l_ms = QLabel("", card)
            l_ms.setObjectName("TagPill")
            l_ms.setVisible(False)
            l_badge = QLabel("执行中...", card)
            l_badge.setObjectName("StatusConnecting")
            btn_cp = QPushButton("复制", card)
            btn_cp.setObjectName("MiniAction")
            hdr.addWidget(l_name)
            hdr.addStretch()
            hdr.addWidget(l_ms)
            hdr.addWidget(l_badge)
            hdr.addWidget(btn_cp)
            cl.addLayout(hdr)

            txt = QTextEdit(card)
            txt.setReadOnly(True)
            txt.setStyleSheet(
                "QTextEdit { background-color: #11131A; color: #E5E7EB; "
                "border: 1px solid #242836; border-radius: 8px; padding: 8px; }"
            )
            txt.setHtml(_format_colored_terminal_html("正在并发采集服务器返回结果..."))
            txt.setMinimumHeight(140)
            btn_cp.clicked.connect(lambda _=False, k=label: QGuiApplication.clipboard().setText(self._raw_outputs.get(k, "")))
            cl.addWidget(txt, 1)

            self.res_grid.addWidget(card, idx // cols, idx % cols)
            self._result_widgets[label] = (l_badge, l_ms, txt)

        self.btn_run.setEnabled(False)
        self.btn_export.setEnabled(False)
        self.lbl_progress.setText(f"正在 {len(targets)} 台服务器上并发执行...")
        self._worker = _BatchRunWorker(targets, cmd, self)
        self._worker.host_done.connect(self._on_host_done)
        self._worker.all_done.connect(self._on_all_done)
        self._worker.start()

    def _on_host_done(self, label: str, ok: bool, output: str, ms: int) -> None:
        self._raw_outputs[label] = output
        triple = self._result_widgets.get(label)
        if triple is None:
            return
        badge, l_ms, txt = triple
        badge.setText("成功" if ok else "异常")
        badge.setObjectName("OnlinePill" if ok else "DangerPill")
        badge.style().polish(badge)
        l_ms.setText(f"{ms}ms")
        l_ms.setVisible(True)
        txt.setHtml(_format_colored_terminal_html(output))

    def _on_all_done(self) -> None:
        self.btn_run.setEnabled(True)
        self.btn_export.setEnabled(bool(self._raw_outputs))
        self.lbl_progress.setText(f"全部 {len(self._raw_outputs)} 台主机巡检已完成")

    def _export_report(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        save_path, _ = QFileDialog.getSaveFileName(self, "导出多机巡检汇总报告", f"多机巡检报告_{stamp}.txt", "文本文件 (*.txt);;所有文件 (*)")
        if not save_path:
            return
        lines = [f"巡检指令：{self.inp_cmd.text().strip()}", f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", "=" * 60]
        for label, out in self._raw_outputs.items():
            lines.append(f"\n【{label}】")
            lines.append(out)
        try:
            with open(save_path, "w", encoding="utf-8") as fp:
                fp.write("\n".join(lines))
            show_info(self, "导出成功", f"多机巡检汇总报告已保存至：\n{save_path}")
        except Exception as exc:
            show_error(self, "导出失败", translate_error(exc))


# ---------- 智能指令模板参数填写小弹窗 ----------


class TemplateParamsDialog(QDialog):
    """当常用指令包含 {{参数名:默认值}} 时自动弹出的极简填参框。"""

    def __init__(self, parent: Optional[QWidget], snippet_name: str, command: str, params: List[Tuple[str, str]]) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"填写指令参数 - {snippet_name}")
        self.setMinimumWidth(440)
        self._command = command
        self._inputs: Dict[str, QLineEdit] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        t = QLabel(f"执行前请确认「{snippet_name}」参数", self)
        t.setObjectName("AppTitle")
        root.addWidget(t)

        card = QFrame(self)
        card.setObjectName("FormCard")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)

        for name, default in params:
            inp = QLineEdit(default, card)
            inp.setPlaceholderText(f"请输入{name}")
            inp.textChanged.connect(self._update_preview)
            self._inputs[name] = inp
            form.addRow(name, inp)
        root.addWidget(card)

        self.lbl_preview = QLabel("", self)
        self.lbl_preview.setObjectName("MutedText")
        self.lbl_preview.setWordWrap(True)
        root.addWidget(self.lbl_preview)
        self._update_preview()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("取消", self)
        btn_ok = QPushButton("确认并执行", self)
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.setDefault(True)
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        root.addLayout(btn_row)

        if params:
            first_inp = self._inputs[params[0][0]]
            first_inp.setFocus()
            first_inp.selectAll()

    def _update_preview(self) -> None:
        self.lbl_preview.setText("最终指令：" + self.rendered_command())

    def rendered_command(self) -> str:
        vals = {k: inp.text().strip() for k, inp in self._inputs.items()}
        return render_template_command(self._command, vals)


# ---------- 可视化文件权限修改对话框 ----------


class PermissionsDialog(QDialog):
    def __init__(self, parent: Optional[QWidget], file_name: str, initial_mode: int) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"修改访问权限 - {file_name}")
        self.setMinimumWidth(420)
        self._checks = []
        self._build_ui(initial_mode & 0o777)

    def _build_ui(self, mode: int) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        card = QFrame(self)
        card.setObjectName("FormCard")
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setSpacing(10)
        grid.addWidget(QLabel("角色分类", card), 0, 0)
        grid.addWidget(QLabel("读取", card), 0, 1, alignment=Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(QLabel("写入", card), 0, 2, alignment=Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(QLabel("执行", card), 0, 3, alignment=Qt.AlignmentFlag.AlignCenter)

        roles = [("文件所有者", 6), ("同组用户", 3), ("其他用户", 0)]
        for row_idx, (role_name, shift) in enumerate(roles, start=1):
            grid.addWidget(QLabel(role_name, card), row_idx, 0)
            for col_idx, bit in enumerate((4, 2, 1), start=1):
                chk = QCheckBox(card)
                chk.setChecked(bool((mode >> shift) & bit))
                chk.stateChanged.connect(self._update_preview)
                self._checks.append((shift, bit, chk))
                grid.addWidget(chk, row_idx, col_idx, alignment=Qt.AlignmentFlag.AlignCenter)

        root.addWidget(card)

        self.lbl_preview = QLabel("", self)
        self.lbl_preview.setObjectName("SectionTitle")
        self.lbl_preview.setWordWrap(True)
        root.addWidget(self.lbl_preview)
        self._update_preview()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("取消", self)
        btn_ok = QPushButton("应用权限", self)
        btn_ok.setObjectName("PrimaryButton")
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        root.addLayout(btn_row)

    def current_mode(self) -> int:
        val = 0
        for shift, bit, chk in self._checks:
            if chk.isChecked():
                val |= bit << shift
        return val

    def _update_preview(self) -> None:
        octal, desc = format_mode_cn(self.current_mode())
        self.lbl_preview.setText(f"当前权限数值：{octal}（{desc}）")


# ---------- 远程文本文件在线查看与编辑对话框 ----------


class TextEditorDialog(QDialog):
    def __init__(self, parent: Optional[QWidget], remote_path: str, content: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"在线编辑远程文件 - {remote_path}")
        self.resize(800, 560)
        self._origin = content

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        top = QHBoxLayout()
        lbl_path = QLabel(f"远程路径：{remote_path}", self)
        lbl_path.setObjectName("SectionTitle")
        top.addWidget(lbl_path, 1)
        self.lbl_stats = QLabel("", self)
        self.lbl_stats.setObjectName("MutedText")
        top.addWidget(self.lbl_stats)
        layout.addLayout(top)

        self.editor = QPlainTextEdit(self)
        font = QFont("Consolas", 11)
        self.editor.setFont(font)
        self.editor.setPlainText(content)
        self.editor.textChanged.connect(self._update_stats)
        layout.addWidget(self.editor, 1)

        btn_row = QHBoxLayout()
        self.inp_find = QLineEdit(self)
        self.inp_find.setPlaceholderText("输入关键词查找...")
        self.inp_find.setFixedWidth(220)
        btn_find = QPushButton("查找下一处", self)
        btn_find.clicked.connect(self._find_next)
        self.inp_find.returnPressed.connect(self._find_next)
        btn_row.addWidget(self.inp_find)
        btn_row.addWidget(btn_find)
        btn_row.addStretch()

        btn_cancel = QPushButton("关闭", self)
        btn_save = QPushButton("保存到远程服务器", self)
        btn_save.setObjectName("PrimaryButton")
        btn_cancel.clicked.connect(self._on_close)
        btn_save.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        layout.addLayout(btn_row)

        self._update_stats()

    def _update_stats(self) -> None:
        txt = self.editor.toPlainText()
        lines = txt.count("\n") + 1
        modified = " · 已修改未保存" if txt != self._origin else ""
        self.lbl_stats.setText(f"共 {lines} 行，{len(txt)} 个字符{modified}")

    def _find_next(self) -> None:
        kw = self.inp_find.text()
        if not kw:
            return
        if not self.editor.find(kw):
            cursor = self.editor.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            self.editor.setTextCursor(cursor)
            if not self.editor.find(kw):
                show_info(self, "查找结果", f"未在当前文件中找到“{kw}”")

    def _on_close(self) -> None:
        if self.editor.toPlainText() != self._origin:
            if not show_confirm(self, "放弃更改确认", "文件内容已修改但尚未保存，确定放弃修改并关闭吗？", "放弃并关闭"):
                return
        self.reject()

    def get_content(self) -> str:
        return self.editor.toPlainText()


# ---------- 常用快捷指令编辑对话框 ----------


class SnippetDialog(QDialog):
    def __init__(self, parent: Optional[QWidget], snippet: Optional[CommandSnippet] = None) -> None:
        super().__init__(parent)
        self._origin = snippet
        self.setWindowTitle("编辑常用指令" if (snippet and snippet.id) else "新建常用指令")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        card = QFrame(self)
        card.setObjectName("FormCard")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)

        self.inp_name = QLineEdit(snippet.name if snippet else "", card)
        self.inp_name.setPlaceholderText("例如：查看服务运行日志")
        self.inp_group = QLineEdit(snippet.group if snippet else "系统巡检", card)
        self.inp_group.setPlaceholderText("例如：系统巡检、网络排查、容器运维")
        self.inp_cmd = QPlainTextEdit(snippet.command if snippet else "", card)
        self.inp_cmd.setPlaceholderText("请输入要发送到远程终端执行的命令内容")
        self.inp_cmd.setFixedHeight(88)
        self.chk_autorun = QCheckBox("点击执行后自动回车运行", card)
        self.chk_autorun.setChecked(snippet.auto_run if snippet else True)
        self.inp_remark = QLineEdit(snippet.remark if snippet else "", card)
        self.inp_remark.setPlaceholderText("选填：简要说明此指令的作用")

        form.addRow("指令名称", self.inp_name)
        form.addRow("所属分组", self.inp_group)
        form.addRow("指令内容", self.inp_cmd)
        form.addRow("", self.chk_autorun)
        form.addRow("中文说明", self.inp_remark)
        layout.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("取消", self)
        btn_ok = QPushButton("保存指令", self)
        btn_ok.setObjectName("PrimaryButton")
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._on_ok)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _on_ok(self) -> None:
        if not self.inp_name.text().strip():
            show_warning(self, "信息不完整", "请填写指令名称")
            return
        if not self.inp_cmd.toPlainText().strip():
            show_warning(self, "信息不完整", "请填写指令内容")
            return
        self.accept()

    def build_snippet(self) -> CommandSnippet:
        return CommandSnippet(
            id=self._origin.id if self._origin else "",
            name=self.inp_name.text().strip(),
            group=self.inp_group.text().strip() or "常用指令",
            command=self.inp_cmd.toPlainText().strip(),
            auto_run=self.chk_autorun.isChecked(),
            remark=self.inp_remark.text().strip(),
        )


# ---------- 系统设置对话框（现代分组标签页 + 宽敞排版） ----------


class SettingsDialog(QDialog):
    def __init__(self, parent: Optional[QWidget], store: ConfigStore) -> None:
        super().__init__(parent)
        self._store = store
        self.setWindowTitle("系统设置")
        self.resize(630, 530)
        self.setMinimumSize(590, 490)

        settings = store.get_settings()
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # 顶部分类切换胶囊栏
        nav_row = QHBoxLayout()
        nav_row.setSpacing(6)
        self._nav_btns: List[QPushButton] = []
        for idx_tab, title in enumerate(("常规与外观", "终端与交互", "高亮规则", "文件与安全")):
            btn = QPushButton(title, self)
            btn.setObjectName("SegBtn")
            btn.clicked.connect(lambda _=False, i=idx_tab: self.switch_page(i))
            nav_row.addWidget(btn)
            self._nav_btns.append(btn)
        nav_row.addStretch()
        root.addLayout(nav_row)

        self.pages = QStackedWidget(self)
        root.addWidget(self.pages, 1)

        # ===== 第 1 页：常规与外观 =====
        page1 = QWidget(self.pages)
        p1_lay = QVBoxLayout(page1)
        p1_lay.setContentsMargins(0, 0, 0, 0)
        p1_lay.setSpacing(12)

        c1 = QFrame(page1)
        c1.setObjectName("FormCard")
        f1 = QFormLayout(c1)
        f1.setContentsMargins(18, 16, 18, 16)
        f1.setSpacing(12)
        f1.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.cmb_ui_theme = QComboBox(c1)
        for key, item in UI_THEMES.items():
            self.cmb_ui_theme.addItem(item["label"], key)
        ui_idx = self.cmb_ui_theme.findData(settings.ui_theme)
        if ui_idx >= 0:
            self.cmb_ui_theme.setCurrentIndex(ui_idx)

        self.cmb_term_theme = QComboBox(c1)
        for key, item in TERMINAL_THEMES.items():
            self.cmb_term_theme.addItem(item["label"], key)
        idx = self.cmb_term_theme.findData(settings.default_term_theme)
        if idx >= 0:
            self.cmb_term_theme.setCurrentIndex(idx)

        self.spn_font = QSpinBox(c1)
        self.spn_font.setRange(10, 24)
        self.spn_font.setValue(settings.terminal_font_size)
        self.spn_font.setSuffix(" 号")

        self.cmb_cursor_style = QComboBox(c1)
        self.cmb_cursor_style.addItem("竖线（默认）", "bar")
        self.cmb_cursor_style.addItem("方块", "block")
        cur_idx = self.cmb_cursor_style.findData(settings.cursor_style)
        if cur_idx >= 0:
            self.cmb_cursor_style.setCurrentIndex(cur_idx)

        self.cmb_layout = QComboBox(c1)
        self.cmb_layout.addItem("左右分屏（左侧文件、右侧终端）", "split_h")
        self.cmb_layout.addItem("上下分屏（上方终端、下方文件）", "split_v")
        self.cmb_layout.addItem("仅显示远程终端", "terminal_only")
        self.cmb_layout.addItem("仅显示远程文件管理", "files_only")
        idx_l = self.cmb_layout.findData(settings.default_layout)
        if idx_l >= 0:
            self.cmb_layout.setCurrentIndex(idx_l)

        f1.addRow("界面主题", self.cmb_ui_theme)
        f1.addRow("终端配色", self.cmb_term_theme)
        f1.addRow("终端字号", self.spn_font)
        f1.addRow("光标样式", self.cmb_cursor_style)
        f1.addRow("默认布局", self.cmb_layout)
        p1_lay.addWidget(c1)

        from app.core.version import APP_VERSION, DEFAULT_GITHUB_REPO, get_install_mode_label

        c1_upd = QFrame(page1)
        c1_upd.setObjectName("FormCard")
        u1 = QVBoxLayout(c1_upd)
        u1.setContentsMargins(18, 14, 18, 14)
        u1.setSpacing(10)
        uh = QHBoxLayout()
        lbl_upd_t = QLabel(f"软件更新（当前 v{APP_VERSION} · {get_install_mode_label()}）", c1_upd)
        lbl_upd_t.setObjectName("SectionTitle")
        btn_check_now = QPushButton("立即检查更新", c1_upd)
        btn_check_now.setObjectName("MiniPrimary")
        btn_check_now.clicked.connect(self._check_updates_from_settings)
        uh.addWidget(lbl_upd_t)
        uh.addStretch()
        uh.addWidget(btn_check_now)
        u1.addLayout(uh)

        self.chk_auto_update = QCheckBox("启动时后台静默检查 GitHub Releases 新版本（纯离线时自动跳过）", c1_upd)
        self.chk_auto_update.setChecked(settings.auto_check_updates)
        u1.addWidget(self.chk_auto_update)

        repo_row = QHBoxLayout()
        repo_row.setSpacing(8)
        repo_row.addWidget(QLabel("更新仓库", c1_upd))
        self.inp_update_repo = QLineEdit(settings.update_repo, c1_upd)
        self.inp_update_repo.setPlaceholderText(DEFAULT_GITHUB_REPO or "例如：用户名/NShell（留空使用发行内置仓库）")
        repo_row.addWidget(self.inp_update_repo, 1)
        u1.addLayout(repo_row)
        p1_lay.addWidget(c1_upd)

        tip1 = QLabel("提示：修改「终端配色」「终端字号」与「光标样式」后，所有在线会话将立即生效。", page1)
        tip1.setObjectName("MutedText")
        tip1.setWordWrap(True)
        p1_lay.addWidget(tip1)
        p1_lay.addStretch()
        self.pages.addWidget(page1)

        # ===== 第 2 页：终端与交互 =====
        page2 = QWidget(self.pages)
        p2_lay = QVBoxLayout(page2)
        p2_lay.setContentsMargins(0, 0, 0, 0)
        p2_lay.setSpacing(12)

        c2 = QFrame(page2)
        c2.setObjectName("FormCard")
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(18, 16, 18, 16)
        v2.setSpacing(11)
        t2 = QLabel("智能增强与安全防护", c2)
        t2.setObjectName("SectionTitle")
        v2.addWidget(t2)

        self.chk_health_bar = QCheckBox("开启顶部免安装服务器实时体检条（CPU、内存、磁盘、负载）", c2)
        self.chk_health_bar.setChecked(settings.enable_health_bar)

        self.chk_safety_shield = QCheckBox("开启危险命令安全护盾（误删根目录、格式化、删库等自动拦截确认）", c2)
        self.chk_safety_shield.setChecked(settings.enable_safety_shield)

        self.chk_smart_highlight = QCheckBox("开启终端智能语法高亮（提示符、命令参数、IP、数字、状态与同类词高亮）", c2)
        self.chk_smart_highlight.setChecked(settings.enable_smart_highlight)

        self.chk_auto_reconnect = QCheckBox("开启网络异常断线自动重连（休眠、切网或超时掉线时自动倒计时重连）", c2)
        self.chk_auto_reconnect.setChecked(settings.auto_reconnect)

        v2.addWidget(self.chk_health_bar)
        v2.addWidget(self.chk_safety_shield)
        v2.addWidget(self.chk_smart_highlight)
        v2.addWidget(self.chk_auto_reconnect)
        p2_lay.addWidget(c2)

        c2b = QFrame(page2)
        c2b.setObjectName("FormCard")
        v2b = QVBoxLayout(c2b)
        v2b.setContentsMargins(18, 16, 18, 16)
        v2b.setSpacing(11)
        t2b = QLabel("复制与鼠标交互", c2b)
        t2b.setObjectName("SectionTitle")
        v2b.addWidget(t2b)

        self.chk_auto_copy = QCheckBox("鼠标划选终端文字松手后自动复制到剪贴板", c2b)
        self.chk_auto_copy.setChecked(settings.auto_copy_on_select)
        v2b.addWidget(self.chk_auto_copy)

        rc_row = QHBoxLayout()
        rc_row.setSpacing(10)
        rc_row.addWidget(QLabel("终端右键行为", c2b))
        self.cmb_right_click = QComboBox(c2b)
        self.cmb_right_click.addItem("右键直接复制（有选中复制，无选中粘贴）", "smart")
        self.cmb_right_click.addItem("右键仅直接复制选中内容", "copy")
        self.cmb_right_click.addItem("右键弹出快捷操作菜单", "menu")
        rc_idx = self.cmb_right_click.findData(settings.right_click_mode)
        if rc_idx >= 0:
            self.cmb_right_click.setCurrentIndex(rc_idx)
        rc_row.addWidget(self.cmb_right_click, 1)
        v2b.addLayout(rc_row)
        p2_lay.addWidget(c2b)

        c2c = QFrame(page2)
        c2c.setObjectName("FormCard")
        v2c = QVBoxLayout(c2c)
        v2c.setContentsMargins(18, 14, 18, 14)
        v2c.setSpacing(10)
        t2c = QLabel("会话操作日志自动归档", c2c)
        t2c.setObjectName("SectionTitle")
        v2c.addWidget(t2c)

        self.chk_auto_archive = QCheckBox("开启会话操作日志自动落盘（故障排查时可随时回溯历史输出与操作记录）", c2c)
        self.chk_auto_archive.setChecked(settings.auto_archive_logs)
        v2c.addWidget(self.chk_auto_archive)

        log_row = QHBoxLayout()
        log_row.setSpacing(6)
        log_row.addWidget(QLabel("归档目录", c2c))
        self.inp_log_dir = QLineEdit(settings.log_archive_dir, c2c)
        self.inp_log_dir.setPlaceholderText("留空时默认归档至 配置数据/会话日志")
        btn_pick_log = QPushButton("选择目录", c2c)
        btn_pick_log.setObjectName("MiniAction")
        btn_pick_log.clicked.connect(self._pick_log_dir)
        btn_open_log = QPushButton("打开目录", c2c)
        btn_open_log.setObjectName("MiniAction")
        btn_open_log.clicked.connect(self._open_log_dir)
        log_row.addWidget(self.inp_log_dir, 1)
        log_row.addWidget(btn_pick_log)
        log_row.addWidget(btn_open_log)
        v2c.addLayout(log_row)
        p2_lay.addWidget(c2c)

        p2_lay.addStretch()
        self.pages.addWidget(page2)

        # ===== 第 3 页：自定义高亮关键词规则 =====
        self._highlight_rules: List[HighlightRule] = self._store.list_highlight_rules()
        page_hl = QWidget(self.pages)
        ph_lay = QVBoxLayout(page_hl)
        ph_lay.setContentsMargins(0, 0, 0, 0)
        ph_lay.setSpacing(10)

        c_hl_add = QFrame(page_hl)
        c_hl_add.setObjectName("FormCard")
        hl_add_v = QVBoxLayout(c_hl_add)
        hl_add_v.setContentsMargins(16, 12, 16, 12)
        hl_add_v.setSpacing(8)

        hl_row1 = QHBoxLayout()
        hl_row1.setSpacing(8)
        self.inp_hl_pattern = QLineEdit(c_hl_add)
        self.inp_hl_pattern.setPlaceholderText("输入关键词或正则，例如：OutOfMemory、prod-db、ERROR.*timeout")
        self.cmb_hl_color = QComboBox(c_hl_add)
        self._hl_color_presets = [
            ("珊瑚红", "#F43F5E"),
            ("琥珀黄", "#FBBF24"),
            ("翡翠绿", "#34D399"),
            ("天空蓝", "#38BDF8"),
            ("紫罗兰", "#C084FC"),
            ("亮橙色", "#FB923C"),
            ("玫粉色", "#EC4899"),
        ]
        for cname, chex in self._hl_color_presets:
            self.cmb_hl_color.addItem(cname, chex)
        self.cmb_hl_color.setFixedWidth(104)
        hl_row1.addWidget(self.inp_hl_pattern, 1)
        hl_row1.addWidget(self.cmb_hl_color)
        hl_add_v.addLayout(hl_row1)

        hl_row2 = QHBoxLayout()
        hl_row2.setSpacing(12)
        self.chk_hl_regex = QCheckBox("正则表达式", c_hl_add)
        self.chk_hl_case = QCheckBox("区分大小写", c_hl_add)
        btn_add_rule = QPushButton("添加规则", c_hl_add)
        btn_add_rule.setObjectName("MiniPrimary")
        btn_add_rule.clicked.connect(self._add_highlight_rule)
        self.inp_hl_pattern.returnPressed.connect(self._add_highlight_rule)
        hl_row2.addWidget(self.chk_hl_regex)
        hl_row2.addWidget(self.chk_hl_case)
        hl_row2.addStretch()
        hl_row2.addWidget(btn_add_rule)
        hl_add_v.addLayout(hl_row2)
        ph_lay.addWidget(c_hl_add)

        c_hl_tbl = QFrame(page_hl)
        c_hl_tbl.setObjectName("FormCard")
        hl_tbl_v = QVBoxLayout(c_hl_tbl)
        hl_tbl_v.setContentsMargins(16, 12, 16, 12)
        hl_tbl_v.setSpacing(8)

        hl_hdr = QHBoxLayout()
        hl_title = QLabel("已配置的自定义高亮规则（优先级高于内置高亮）", c_hl_tbl)
        hl_title.setObjectName("SectionTitle")
        btn_toggle_rule = QPushButton("启用/停用", c_hl_tbl)
        btn_toggle_rule.setObjectName("MiniAction")
        btn_toggle_rule.clicked.connect(self._toggle_selected_rule)
        btn_del_rule = QPushButton("删除选中", c_hl_tbl)
        btn_del_rule.setObjectName("MiniDanger")
        btn_del_rule.clicked.connect(self._delete_selected_rule)
        hl_hdr.addWidget(hl_title)
        hl_hdr.addStretch()
        hl_hdr.addWidget(btn_toggle_rule)
        hl_hdr.addWidget(btn_del_rule)
        hl_tbl_v.addLayout(hl_hdr)

        self.tbl_rules = QTableWidget(0, 4, c_hl_tbl)
        self.tbl_rules.setHorizontalHeaderLabels(["关键词 / 正则", "高亮颜色", "匹配方式", "状态"])
        self.tbl_rules.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_rules.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_rules.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_rules.setAlternatingRowColors(True)
        self.tbl_rules.verticalHeader().setVisible(False)
        self.tbl_rules.verticalHeader().setDefaultSectionSize(30)
        self.tbl_rules.setMinimumHeight(170)
        hl_tbl_v.addWidget(self.tbl_rules, 1)
        ph_lay.addWidget(c_hl_tbl, 1)
        self.pages.addWidget(page_hl)
        self._reload_highlight_rules()

        # ===== 第 4 页：文件与安全 =====
        page3 = QWidget(self.pages)
        p3_lay = QVBoxLayout(page3)
        p3_lay.setContentsMargins(0, 0, 0, 0)
        p3_lay.setSpacing(12)

        c3 = QFrame(page3)
        c3.setObjectName("FormCard")
        f3 = QFormLayout(c3)
        f3.setContentsMargins(18, 14, 18, 14)
        f3.setSpacing(10)
        f3.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.cmb_conflict = QComboBox(c3)
        self.cmb_conflict.addItem("直接覆盖同名远程文件", "overwrite")
        self.cmb_conflict.addItem("自动跳过同名远程文件", "skip")
        self.cmb_conflict.setCurrentIndex(1 if settings.upload_conflict_mode == "skip" else 0)

        dl_row = QHBoxLayout()
        dl_row.setSpacing(6)
        self.inp_dl_dir = QLineEdit(settings.default_download_dir, c3)
        self.inp_dl_dir.setPlaceholderText("留空时每次下载由您手动选择目录")
        btn_dl = QPushButton("选择目录", c3)
        btn_dl.setObjectName("MiniAction")
        btn_dl.clicked.connect(self._pick_download_dir)
        dl_row.addWidget(self.inp_dl_dir, 1)
        dl_row.addWidget(btn_dl)

        self.chk_hidden = QCheckBox("远程文件列表默认显示隐藏文件", c3)
        self.chk_hidden.setChecked(settings.show_hidden_files)

        self.chk_auto_trust = QCheckBox("主机指纹变动时自动更新已信任指纹", c3)
        self.chk_auto_trust.setChecked(settings.auto_trust_host_key)

        f3.addRow("重名处理", self.cmb_conflict)
        f3.addRow("下载目录", dl_row)
        f3.addRow("", self.chk_hidden)
        f3.addRow("", self.chk_auto_trust)
        p3_lay.addWidget(c3)

        c4 = QFrame(page3)
        c4.setObjectName("FormCard")
        v4 = QVBoxLayout(c4)
        v4.setContentsMargins(16, 12, 16, 12)
        v4.setSpacing(8)
        h4 = QHBoxLayout()
        l4 = QLabel("已信任服务器指纹", c4)
        l4.setObjectName("SectionTitle")
        btn_del_host = QPushButton("移除选中", c4)
        btn_del_host.setObjectName("MiniDanger")
        btn_del_host.clicked.connect(self._remove_selected_host)
        h4.addWidget(l4)
        h4.addStretch()
        h4.addWidget(btn_del_host)
        v4.addLayout(h4)

        self.tbl_hosts = QTableWidget(0, 3, c4)
        self.tbl_hosts.setHorizontalHeaderLabels(["服务器地址", "指纹摘要", "信任时间"])
        self.tbl_hosts.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_hosts.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_hosts.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_hosts.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_hosts.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_hosts.setAlternatingRowColors(True)
        self.tbl_hosts.verticalHeader().setVisible(False)
        self.tbl_hosts.verticalHeader().setDefaultSectionSize(30)
        self.tbl_hosts.setMinimumHeight(140)
        v4.addWidget(self.tbl_hosts, 1)
        p3_lay.addWidget(c4, 1)
        self.pages.addWidget(page3)

        self._reload_hosts()
        self.switch_page(0)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("取消", self)
        btn_save = QPushButton("保存设置", self)
        btn_save.setObjectName("PrimaryButton")
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def switch_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_btns):
            btn.setProperty("active", "true" if i == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _pick_download_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择默认本地下载目录", self.inp_dl_dir.text())
        if folder:
            self.inp_dl_dir.setText(folder)

    def _pick_log_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择会话日志归档目录", self.inp_log_dir.text())
        if folder:
            self.inp_log_dir.setText(folder)

    def _open_log_dir(self) -> None:
        custom = self.inp_log_dir.text().strip()
        target = Path(custom) if custom else self._store.get_effective_log_dir()
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _reload_hosts(self) -> None:
        hosts = self._store.list_trusted_hosts()
        self.tbl_hosts.setRowCount(len(hosts))
        for r, h in enumerate(hosts):
            self.tbl_hosts.setItem(r, 0, QTableWidgetItem(h.address))
            self.tbl_hosts.setItem(r, 1, QTableWidgetItem(h.fingerprint))
            self.tbl_hosts.setItem(r, 2, QTableWidgetItem(h.trusted_at))

    def _remove_selected_host(self) -> None:
        row = self.tbl_hosts.currentRow()
        if row < 0:
            show_warning(self, "未选择记录", "请先选择要移除的主机指纹记录")
            return
        addr = self.tbl_hosts.item(row, 0).text()
        if show_confirm(self, "移除确认", f"确定移除主机 {addr} 的已信任指纹记录吗？", "确认移除"):
            self._store.delete_trusted_host(addr)
            self._reload_hosts()

    def _reload_highlight_rules(self) -> None:
        color_labels = {chex.upper(): cname for cname, chex in self._hl_color_presets}
        self.tbl_rules.setRowCount(len(self._highlight_rules))
        for r, rule in enumerate(self._highlight_rules):
            pat_item = QTableWidgetItem(rule.pattern)
            pat_item.setForeground(QColor(rule.color))
            color_name = color_labels.get(rule.color.upper(), rule.color)
            col_item = QTableWidgetItem(f"● {color_name}")
            col_item.setForeground(QColor(rule.color))
            mode_parts = ["正则" if rule.is_regex else "关键词"]
            if rule.case_sensitive:
                mode_parts.append("区分大小写")
            mode_item = QTableWidgetItem(" · ".join(mode_parts))
            st_item = QTableWidgetItem("已启用" if rule.enabled else "已停用")
            self.tbl_rules.setItem(r, 0, pat_item)
            self.tbl_rules.setItem(r, 1, col_item)
            self.tbl_rules.setItem(r, 2, mode_item)
            self.tbl_rules.setItem(r, 3, st_item)

    def _add_highlight_rule(self) -> None:
        pat = self.inp_hl_pattern.text().strip()
        if not pat:
            show_warning(self, "关键词为空", "请先输入需要高亮的关键词或正则表达式")
            return
        if self.chk_hl_regex.isChecked():
            import re as _re
            try:
                _re.compile(pat)
            except _re.error:
                show_warning(self, "正则表达式无效", "请输入语法正确的正则表达式")
                return
        color = str(self.cmb_hl_color.currentData() or "#F43F5E")
        self._highlight_rules.append(
            HighlightRule(
                pattern=pat,
                color=color,
                is_regex=self.chk_hl_regex.isChecked(),
                case_sensitive=self.chk_hl_case.isChecked(),
                enabled=True,
            )
        )
        self.inp_hl_pattern.clear()
        self._reload_highlight_rules()

    def _toggle_selected_rule(self) -> None:
        row = self.tbl_rules.currentRow()
        if 0 <= row < len(self._highlight_rules):
            self._highlight_rules[row].enabled = not self._highlight_rules[row].enabled
            self._reload_highlight_rules()
            self.tbl_rules.selectRow(row)

    def _delete_selected_rule(self) -> None:
        row = self.tbl_rules.currentRow()
        if not (0 <= row < len(self._highlight_rules)):
            show_warning(self, "未选择规则", "请先选中要删除的高亮规则")
            return
        self._highlight_rules.pop(row)
        self._reload_highlight_rules()

    def collect_highlight_rules(self) -> List[HighlightRule]:
        return list(self._highlight_rules)

    def _check_updates_from_settings(self) -> None:
        from app.core.version import get_effective_github_repo
        from app.ui.update_dialog import UpdateDialog

        repo = get_effective_github_repo(self.inp_update_repo.text().strip())
        UpdateDialog(self, repo).exec()

    def build_settings(self) -> AppSettings:
        return AppSettings(
            ui_theme=str(self.cmb_ui_theme.currentData() or "dark"),
            default_term_theme=str(self.cmb_term_theme.currentData() or "night"),
            terminal_font_size=self.spn_font.value(),
            default_layout=str(self.cmb_layout.currentData() or "split_h"),
            upload_conflict_mode=str(self.cmb_conflict.currentData() or "overwrite"),
            show_hidden_files=self.chk_hidden.isChecked(),
            auto_trust_host_key=self.chk_auto_trust.isChecked(),
            default_download_dir=self.inp_dl_dir.text().strip(),
            enable_health_bar=self.chk_health_bar.isChecked(),
            enable_safety_shield=self.chk_safety_shield.isChecked(),
            enable_smart_highlight=self.chk_smart_highlight.isChecked(),
            auto_copy_on_select=self.chk_auto_copy.isChecked(),
            right_click_mode=str(self.cmb_right_click.currentData() or "smart"),
            auto_archive_logs=self.chk_auto_archive.isChecked(),
            log_archive_dir=self.inp_log_dir.text().strip(),
            auto_reconnect=self.chk_auto_reconnect.isChecked(),
            cursor_style=str(self.cmb_cursor_style.currentData() or "bar"),
            auto_check_updates=self.chk_auto_update.isChecked(),
            update_repo=self.inp_update_repo.text().strip(),
        )


# ---------- 关于与特色能力介绍对话框 ----------


class AboutDialog(QDialog):
    def __init__(self, parent: Optional[QWidget], update_repo: str = "") -> None:
        super().__init__(parent)
        from app.core.version import APP_VERSION, get_effective_github_repo, get_install_mode_label

        self._repo = get_effective_github_repo(update_repo)
        self.setWindowTitle("关于 NShell")
        self.setFixedWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel(f"NShell v{APP_VERSION}", self)
        title.setObjectName("AppTitle")
        badge = QLabel(get_install_mode_label(), self)
        badge.setObjectName("AccentPill")
        hdr.addWidget(title)
        hdr.addWidget(badge)
        hdr.addStretch()
        layout.addLayout(hdr)

        desc = QLabel(
            "一款专为运维与研发团队打造的纯中文原生桌面终端与文件传输工作台：\n\n"
            "• 顶部免安装实时体检条：无需在服务器部署任何插件，连上即可实时观测处理器、内存、磁盘占用与系统负载。\n"
            "• 危险命令安全护盾：自动识别强制删根目录、格式化磁盘、删库、误关机等高危指令并提前拦截确认，守住生产安全底线。\n"
            "• 多机同步广播与并发巡检：支持开启多机同步输入同时操控多台主机，也支持一条指令并发群发并在同屏对比结果。\n"
            "• 智能日志着色与记录导出：自动高亮终端里的报错、警告、运行状态与地址，并支持一键导出完整终端历史日志。\n"
            "• 极简双向文件传输：支持直接拖拽本地文件或文件夹到终端框或文件栏上传、单文件与目录递归下载、在线文本编辑与九宫格权限管理。",
            self,
        )
        desc.setWordWrap(True)
        layout.addWidget(desc)

        btn_row = QHBoxLayout()
        btn_check_upd = QPushButton("检查更新", self)
        btn_check_upd.clicked.connect(self._open_update_dialog)
        btn_row.addWidget(btn_check_upd)
        btn_row.addStretch()
        btn_ok = QPushButton("知道了", self)
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _open_update_dialog(self) -> None:
        from app.ui.update_dialog import UpdateDialog

        UpdateDialog(self, self._repo).exec()
