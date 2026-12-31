"""右侧滑出式「新建/编辑/快速连接主机」抽屉：第一行服务器地址默认自动聚焦，键盘流一气呵成。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.store import ConfigStore, ConnectionProfile
from app.ui.dialogs import _ConnectionTestThread, show_error, show_info, show_warning
from app.ui.theme import TERMINAL_THEMES


class HostEditorDrawer(QWidget):
    """覆盖在主窗口内容区之上的右侧 416px 滑出式主机配置抽屉。"""

    saved = Signal(object, bool)  # (ConnectionProfile, connect_immediately)
    closed = Signal()

    def __init__(self, store: ConfigStore, parent: QWidget) -> None:
        super().__init__(parent)
        self._store = store
        self._origin: Optional[ConnectionProfile] = None
        self._quick_mode: bool = False
        self._auth_mode: str = "password"
        self._name_manually_edited: bool = False
        self._test_thread: Optional[_ConnectionTestThread] = None

        self.setVisible(False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("HostEditorDrawer { background-color: rgba(0, 0, 0, 0.44); }")

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 左侧半透明遮罩（点击空白处关闭抽屉）
        self._scrim = QWidget(self)
        self._scrim.setStyleSheet("background: transparent;")
        self._scrim.installEventFilter(self)
        outer.addWidget(self._scrim, 1)

        # 右侧 416px 抽屉主体
        self.panel = QFrame(self)
        self.panel.setObjectName("SlideDrawer")
        self.panel.setFixedWidth(416)
        pv = QVBoxLayout(self.panel)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)

        # 1. 顶部标题条（48px）
        hdr = QFrame(self.panel)
        hdr.setObjectName("SlideDrawerHeader")
        hdr.setFixedHeight(48)
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(20, 0, 14, 0)
        self.lbl_title = QLabel("新建服务器连接", hdr)
        self.lbl_title.setObjectName("DrawerTitle")
        self.btn_close = QPushButton("×", hdr)
        self.btn_close.setObjectName("IconBtn")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.close_drawer)
        hl.addWidget(self.lbl_title)
        hl.addStretch()
        hl.addWidget(self.btn_close)
        pv.addWidget(hdr)

        # 2. 中部滚动表单区
        scroll = QScrollArea(self.panel)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(scroll)
        body.setStyleSheet("background: transparent;")
        bv = QVBoxLayout(body)
        bv.setContentsMargins(20, 18, 20, 18)
        bv.setSpacing(14)

        # 核心行 #1：服务器地址（默认自动聚焦！）+ 端口
        r1 = QHBoxLayout()
        r1.setSpacing(10)

        host_col = QVBoxLayout()
        host_col.setSpacing(6)
        host_lbl_row = QHBoxLayout()
        host_lbl_row.setContentsMargins(0, 0, 0, 0)
        lbl_host = QLabel("服务器地址 *", body)
        lbl_host.setObjectName("SectionTitle")
        self.lbl_focus_badge = QLabel("默认自动聚焦", body)
        self.lbl_focus_badge.setObjectName("AccentPill")
        host_lbl_row.addWidget(lbl_host)
        host_lbl_row.addStretch()
        host_lbl_row.addWidget(self.lbl_focus_badge)
        self.inp_host = QLineEdit(body)
        self.inp_host.setPlaceholderText("IP 或域名，例如 10.47.61.10")
        self.inp_host.setFixedHeight(34)
        self.inp_host.textChanged.connect(self._on_host_changed)
        host_col.addLayout(host_lbl_row)
        host_col.addWidget(self.inp_host)

        port_col = QVBoxLayout()
        port_col.setSpacing(6)
        lbl_port = QLabel("端口", body)
        lbl_port.setObjectName("MutedText")
        self.inp_port = QSpinBox(body)
        self.inp_port.setRange(1, 65535)
        self.inp_port.setValue(22)
        self.inp_port.setFixedSize(92, 34)
        port_col.addWidget(lbl_port)
        port_col.addWidget(self.inp_port)

        r1.addLayout(host_col, 1)
        r1.addLayout(port_col, 0)
        bv.addLayout(r1)

        # 核心行 #2：登录账号 + 认证方式切换
        r2 = QHBoxLayout()
        r2.setSpacing(10)

        user_col = QVBoxLayout()
        user_col.setSpacing(6)
        lbl_user = QLabel("登录账号 *", body)
        lbl_user.setObjectName("MutedText")
        self.inp_user = QLineEdit(body)
        self.inp_user.setPlaceholderText("例如 root")
        self.inp_user.setFixedHeight(34)
        user_col.addWidget(lbl_user)
        user_col.addWidget(self.inp_user)

        auth_col = QVBoxLayout()
        auth_col.setSpacing(6)
        lbl_auth = QLabel("认证方式", body)
        lbl_auth.setObjectName("MutedText")
        auth_box = QFrame(body)
        auth_box.setObjectName("ViewToggleGroup")
        auth_box.setFixedHeight(34)
        ab = QHBoxLayout(auth_box)
        ab.setContentsMargins(3, 3, 3, 3)
        ab.setSpacing(2)
        ab.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.btn_auth_pwd = QPushButton("密码", auth_box)
        self.btn_auth_pwd.setObjectName("AuthSegBtn")
        self.btn_auth_pwd.setFixedHeight(26)
        self.btn_auth_pwd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auth_pwd.clicked.connect(lambda: self._switch_auth("password"))
        self.btn_auth_key = QPushButton("私钥", auth_box)
        self.btn_auth_key.setObjectName("AuthSegBtn")
        self.btn_auth_key.setFixedHeight(26)
        self.btn_auth_key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auth_key.clicked.connect(lambda: self._switch_auth("private_key"))
        ab.addWidget(self.btn_auth_pwd, 1)
        ab.addWidget(self.btn_auth_key, 1)
        auth_col.addWidget(lbl_auth)
        auth_col.addWidget(auth_box)

        r2.addLayout(user_col, 1)
        r2.addLayout(auth_col, 1)
        bv.addLayout(r2)

        # 核心行 #3：密码面板 / 私钥面板
        self.pwd_panel = QWidget(body)
        pl = QVBoxLayout(self.pwd_panel)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        lbl_pwd = QLabel("登录密码", self.pwd_panel)
        lbl_pwd.setObjectName("MutedText")
        pwd_row = QHBoxLayout()
        pwd_row.setSpacing(6)
        self.inp_password = QLineEdit(self.pwd_panel)
        self.inp_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_password.setPlaceholderText("请输入服务器登录密码")
        self.inp_password.setFixedHeight(34)
        self.btn_eye = QPushButton("显示", self.pwd_panel)
        self.btn_eye.setObjectName("MiniAction")
        self.btn_eye.setFixedSize(46, 34)
        self.btn_eye.clicked.connect(self._toggle_pwd_visible)
        pwd_row.addWidget(self.inp_password, 1)
        pwd_row.addWidget(self.btn_eye)
        pl.addWidget(lbl_pwd)
        pl.addLayout(pwd_row)
        bv.addWidget(self.pwd_panel)

        self.key_panel = QWidget(body)
        kl = QVBoxLayout(self.key_panel)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.setSpacing(6)
        lbl_kp = QLabel("私钥文件路径", self.key_panel)
        lbl_kp.setObjectName("MutedText")
        kp_row = QHBoxLayout()
        kp_row.setSpacing(6)
        self.inp_key_path = QLineEdit(self.key_panel)
        self.inp_key_path.setPlaceholderText("选择本地私钥文件（id_rsa / id_ed25519 / .pem）")
        self.inp_key_path.setFixedHeight(34)
        btn_browse = QPushButton("浏览", self.key_panel)
        btn_browse.setFixedHeight(34)
        btn_browse.clicked.connect(self._choose_key_file)
        kp_row.addWidget(self.inp_key_path, 1)
        kp_row.addWidget(btn_browse)
        self.inp_passphrase = QLineEdit(self.key_panel)
        self.inp_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_passphrase.setPlaceholderText("私钥口令（未加密私钥请留空）")
        self.inp_passphrase.setFixedHeight(34)
        kl.addWidget(lbl_kp)
        kl.addLayout(kp_row)
        kl.addWidget(self.inp_passphrase)
        bv.addWidget(self.key_panel)

        # 分割线
        div = QFrame(body)
        div.setObjectName("HostCardDivider")
        bv.addWidget(div)

        # 辅助信息行：连接名称（留空自动同步地址）+ 分组（下拉可选已有/手输）
        self.meta_row = QWidget(body)
        mr = QHBoxLayout(self.meta_row)
        mr.setContentsMargins(0, 0, 0, 0)
        mr.setSpacing(10)

        name_col = QVBoxLayout()
        name_col.setSpacing(6)
        lbl_name = QLabel("连接名称（留空同步地址）", self.meta_row)
        lbl_name.setObjectName("MutedText")
        self.inp_name = QLineEdit(self.meta_row)
        self.inp_name.setPlaceholderText("留空默认与服务器地址同步")
        self.inp_name.setFixedHeight(34)
        self.inp_name.textEdited.connect(self._on_name_edited)
        name_col.addWidget(lbl_name)
        name_col.addWidget(self.inp_name)

        grp_col = QVBoxLayout()
        grp_col.setSpacing(6)
        lbl_grp = QLabel("分组（可选/手输）", self.meta_row)
        lbl_grp.setObjectName("MutedText")
        self.inp_group = QComboBox(self.meta_row)
        self.inp_group.setEditable(True)
        self.inp_group.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.inp_group.setFixedHeight(34)
        if self.inp_group.lineEdit() is not None:
            self.inp_group.lineEdit().setPlaceholderText("选择或输入新分组")
        grp_col.addWidget(lbl_grp)
        grp_col.addWidget(self.inp_group)

        mr.addLayout(name_col, 3)
        mr.addLayout(grp_col, 2)
        bv.addWidget(self.meta_row)

        # 跳板机（ProxyJump）
        jump_col = QVBoxLayout()
        jump_col.setSpacing(6)
        lbl_jump = QLabel("跳板机（ProxyJump）", body)
        lbl_jump.setObjectName("MutedText")
        self.cmb_jump_host = QComboBox(body)
        self.cmb_jump_host.setFixedHeight(34)
        jump_col.addWidget(lbl_jump)
        jump_col.addWidget(self.cmb_jump_host)
        bv.addLayout(jump_col)

        # 快速连接保存选项
        self.chk_save_quick = QCheckBox("连接的同时保存到「主机库」", body)
        self.chk_save_quick.setVisible(False)
        bv.addWidget(self.chk_save_quick)

        # 折叠高级设置
        self.btn_adv = QPushButton("展开高级设置（默认目录、终端配色、超时与备注） ▾", body)
        self.btn_adv.setObjectName("GhostButton")
        self.btn_adv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_adv.clicked.connect(self._toggle_advanced)
        bv.addWidget(self.btn_adv, 0, Qt.AlignmentFlag.AlignLeft)

        self.adv_panel = QFrame(body)
        self.adv_panel.setObjectName("FormCard")
        av = QVBoxLayout(self.adv_panel)
        av.setContentsMargins(14, 12, 14, 12)
        av.setSpacing(10)

        lbl_dir = QLabel("默认远程目录", self.adv_panel)
        lbl_dir.setObjectName("MutedText")
        self.inp_init_dir = QLineEdit(self.adv_panel)
        self.inp_init_dir.setPlaceholderText("留空默认进入用户主目录")
        self.inp_init_dir.setFixedHeight(32)

        row_adv2 = QHBoxLayout()
        row_adv2.setSpacing(10)
        c_theme = QVBoxLayout()
        c_theme.setSpacing(4)
        lbl_t = QLabel("独立终端配色", self.adv_panel)
        lbl_t.setObjectName("MutedText")
        self.cmb_theme = QComboBox(self.adv_panel)
        self.cmb_theme.setFixedHeight(32)
        self.cmb_theme.addItem("跟随全局设置", "")
        for k, v in TERMINAL_THEMES.items():
            self.cmb_theme.addItem(v["label"], k)
        c_theme.addWidget(lbl_t)
        c_theme.addWidget(self.cmb_theme)

        c_to = QVBoxLayout()
        c_to.setSpacing(4)
        lbl_to = QLabel("超时（秒）", self.adv_panel)
        lbl_to.setObjectName("MutedText")
        self.inp_timeout = QSpinBox(self.adv_panel)
        self.inp_timeout.setRange(3, 120)
        self.inp_timeout.setValue(12)
        self.inp_timeout.setFixedHeight(32)
        c_to.addWidget(lbl_to)
        c_to.addWidget(self.inp_timeout)
        row_adv2.addLayout(c_theme, 2)
        row_adv2.addLayout(c_to, 1)

        lbl_rm = QLabel("备注说明", self.adv_panel)
        lbl_rm.setObjectName("MutedText")
        self.inp_remark = QLineEdit(self.adv_panel)
        self.inp_remark.setPlaceholderText("例如：华东生产集群主节点")
        self.inp_remark.setFixedHeight(32)

        av.addWidget(lbl_dir)
        av.addWidget(self.inp_init_dir)
        av.addLayout(row_adv2)
        av.addWidget(lbl_rm)
        av.addWidget(self.inp_remark)
        self.adv_panel.setVisible(False)
        bv.addWidget(self.adv_panel)

        bv.addStretch(1)
        scroll.setWidget(body)
        pv.addWidget(scroll, 1)

        # 3. 底部固定操作栏（50px，纤细紧凑按钮）
        footer = QFrame(self.panel)
        footer.setObjectName("SlideDrawerFooter")
        footer.setFixedHeight(50)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 0, 20, 0)
        fl.setSpacing(8)

        self.btn_test = QPushButton("测试连通性", footer)
        self.btn_test.setFixedHeight(30)
        self.btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test.clicked.connect(self._on_test)

        btn_cancel = QPushButton("取消", footer)
        btn_cancel.setObjectName("GhostButton")
        btn_cancel.setFixedHeight(30)
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.close_drawer)

        self.btn_submit = QPushButton("保存主机", footer)
        self.btn_submit.setObjectName("PrimaryButton")
        self.btn_submit.setFixedHeight(30)
        self.btn_submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_submit.clicked.connect(self._on_submit)

        fl.addWidget(self.btn_test)
        fl.addStretch()
        fl.addWidget(btn_cancel)
        fl.addWidget(self.btn_submit)
        pv.addWidget(footer)

        outer.addWidget(self.panel)

        # 回车键快速提交
        for w in (self.inp_host, self.inp_user, self.inp_password, self.inp_passphrase, self.inp_name):
            w.returnPressed.connect(self._on_submit)

        self._switch_auth("password")

    def open_for(
        self,
        profile: Optional[ConnectionProfile] = None,
        quick_mode: bool = False,
        default_group: str = "",
    ) -> None:
        self._origin = profile
        self._quick_mode = quick_mode
        self._name_manually_edited = bool(profile and profile.name.strip() and profile.name.strip() != profile.host.strip())

        if quick_mode:
            self.lbl_title.setText("快速临时连接")
            self.btn_submit.setText("立即连接")
        elif profile and profile.id:
            self.lbl_title.setText("编辑服务器连接")
            self.btn_submit.setText("保存修改")
        else:
            self.lbl_title.setText("新建服务器连接")
            self.btn_submit.setText("保存主机")

        self.meta_row.setVisible(not quick_mode)
        self.chk_save_quick.setVisible(quick_mode)
        self.chk_save_quick.setChecked(False)
        self.lbl_focus_badge.setVisible(not (profile and profile.id))

        # 填充字段
        self.inp_host.blockSignals(True)
        self.inp_host.setText(profile.host if profile else "")
        self.inp_host.blockSignals(False)
        self.inp_port.setValue(profile.port if profile else 22)
        self.inp_user.setText(profile.username if profile else "")
        self.inp_password.setText(profile.password if profile else "")
        self.inp_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.btn_eye.setText("显示")
        self.inp_key_path.setText(profile.private_key_path if profile else "")
        self.inp_passphrase.setText(profile.passphrase if profile else "")
        self.inp_name.setText(profile.name if profile else "")
        self.inp_init_dir.setText(profile.default_dir if profile else "")
        self.inp_timeout.setValue(profile.timeout_seconds if profile else 15)
        self.inp_remark.setText(profile.remark if profile else "")

        # 填充已有分组下拉
        self.inp_group.clear()
        groups = ["默认分组"]
        for item in self._store.list_connections():
            g = (item.group or "").strip()
            if g and g not in groups:
                groups.append(g)
        target_g = (profile.group if profile else default_group).strip() or "默认分组"
        if target_g not in groups:
            groups.append(target_g)
        for g in groups:
            self.inp_group.addItem(g)
        self.inp_group.setCurrentText(target_g)

        # 填充跳板机下拉
        self.cmb_jump_host.clear()
        self.cmb_jump_host.addItem("直连（不使用跳板机）", "")
        cur_id = profile.id if profile else ""
        for item in self._store.list_connections():
            if cur_id and item.id == cur_id:
                continue
            self.cmb_jump_host.addItem(f"{item.name} ({item.username}@{item.host}:{item.port})", item.id)
        if profile and profile.jump_host_id:
            j_idx = self.cmb_jump_host.findData(profile.jump_host_id)
            if j_idx >= 0:
                self.cmb_jump_host.setCurrentIndex(j_idx)

        # 终端配色
        t_idx = self.cmb_theme.findData(profile.terminal_theme if profile else "")
        self.cmb_theme.setCurrentIndex(max(0, t_idx))

        self._switch_auth("private_key" if (profile and profile.auth_type == "private_key") else "password")
        self.adv_panel.setVisible(False)
        self.btn_adv.setText("展开高级设置（默认目录、终端配色、超时与备注） ▾")

        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.setVisible(True)
        # 打开瞬间直接聚焦「服务器地址」框（支持直接输入 IP → Tab → 账号 → 密码）
        QTimer.singleShot(0, self._focus_host_input)

    def _focus_host_input(self) -> None:
        self.inp_host.setFocus()
        self.inp_host.selectAll()

    def close_drawer(self) -> None:
        self.setVisible(False)
        self.closed.emit()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._scrim and event.type() == QEvent.Type.MouseButtonPress:
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                self.close_drawer()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_drawer()
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_name_edited(self, text: str) -> None:
        self._name_manually_edited = bool(text.strip())

    def _on_host_changed(self, host_text: str) -> None:
        if not self._quick_mode and not self._name_manually_edited:
            self.inp_name.setText(host_text.strip())

    def _switch_auth(self, mode: str) -> None:
        self._auth_mode = mode
        is_pwd = mode == "password"
        self.pwd_panel.setVisible(is_pwd)
        self.key_panel.setVisible(not is_pwd)
        for btn, active in ((self.btn_auth_pwd, is_pwd), (self.btn_auth_key, not is_pwd)):
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_pwd_visible(self) -> None:
        hidden = self.inp_password.echoMode() == QLineEdit.EchoMode.Password
        self.inp_password.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        self.btn_eye.setText("隐藏" if hidden else "显示")

    def _choose_key_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择私钥文件", "", "所有文件 (*)")
        if path:
            self.inp_key_path.setText(path)

    def _toggle_advanced(self) -> None:
        show = not self.adv_panel.isVisible()
        self.adv_panel.setVisible(show)
        self.btn_adv.setText("收起高级设置 ▴" if show else "展开高级设置（默认目录、终端配色、超时与备注） ▾")

    def _validate(self) -> Optional[str]:
        if not self.inp_host.text().strip():
            return "请填写服务器地址"
        if not self.inp_user.text().strip():
            return "请填写登录账号"
        if self._auth_mode == "private_key":
            has_inline_key = bool(self._origin and self._origin.private_key)
            if not self.inp_key_path.text().strip() and not has_inline_key:
                return "请选择私钥文件"
        return None

    def _build_profile(self) -> ConnectionProfile:
        host = self.inp_host.text().strip()
        name = host if self._quick_mode else (self.inp_name.text().strip() or host)
        group = "快速连接" if self._quick_mode else (self.inp_group.currentText().strip() or "默认分组")
        return ConnectionProfile(
            id=self._origin.id if (self._origin and not self._quick_mode) else "",
            name=name,
            group=group,
            host=host,
            port=int(self.inp_port.value()),
            username=self.inp_user.text().strip(),
            auth_type=self._auth_mode,
            password=self.inp_password.text() if self._auth_mode == "password" else "",
            private_key=self._origin.private_key if (self._origin and self._auth_mode == "private_key") else "",
            private_key_path=self.inp_key_path.text().strip() if self._auth_mode == "private_key" else "",
            passphrase=self.inp_passphrase.text() if self._auth_mode == "private_key" else "",
            default_dir=self.inp_init_dir.text().strip(),
            timeout_seconds=int(self.inp_timeout.value()),
            keepalive_seconds=self._origin.keepalive_seconds if self._origin else 30,
            remark=self.inp_remark.text().strip(),
            terminal_theme=str(self.cmb_theme.currentData() or ""),
            jump_host_id=str(self.cmb_jump_host.currentData() or ""),
            pinned=self._origin.pinned if self._origin else False,
            last_connected_at=self._origin.last_connected_at if self._origin else "",
            created_at=self._origin.created_at if self._origin else "",
        )

    def _on_test(self) -> None:
        err = self._validate()
        if err:
            show_warning(self, "信息不完整", err)
            return
        self.btn_test.setEnabled(False)
        self.btn_test.setText("测试中...")
        self._test_thread = _ConnectionTestThread(self._build_profile(), self._store, self)
        self._test_thread.finished_result.connect(self._on_test_done)
        self._test_thread.start()

    def _on_test_done(self, ok: bool, msg: str) -> None:
        self.btn_test.setEnabled(True)
        self.btn_test.setText("测试连通性")
        if ok:
            show_info(self, "连接测试通过", msg)
        else:
            show_error(self, "连接测试失败", msg)

    def _on_submit(self) -> None:
        err = self._validate()
        if err:
            show_warning(self, "信息不完整", err)
            return
        prof = self._build_profile()
        try:
            if not self._quick_mode or self.chk_save_quick.isChecked():
                prof = self._store.save_connection(prof)
        except Exception as exc:
            show_error(self, "保存失败", str(exc))
            return
        connect_now = self._quick_mode
        self.setVisible(False)
        self.saved.emit(prof, connect_now)
