"""NShell 桌面端自动更新对话框与后台检查/下载线程。"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n_utils import format_size_cn, format_speed_cn
from app.core.updater import ReleaseInfo, apply_downloaded_update, check_for_updates, download_release_asset
from app.core.version import APP_VERSION, get_install_mode_label


_ACTIVE_BG_WORKERS: set[QObject] = set()


class UpdateCheckThread(QObject):
    """后台守护线程非阻塞检查 GitHub Releases 新版本（退出进程零阻塞、绝不触发 QThread 销毁异常）。"""

    update_available = Signal(object)  # ReleaseInfo
    up_to_date = Signal()
    failed = Signal(str)

    def __init__(self, repo: str, timeout: float = 8.0, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._repo = repo
        self._timeout = timeout

    def start(self) -> None:
        _ACTIVE_BG_WORKERS.add(self)
        t = threading.Thread(target=self._run, name="nshell-update-check", daemon=True)
        t.start()

    def _run(self) -> None:
        try:
            info = check_for_updates(self._repo, current_version=APP_VERSION, timeout=self._timeout)
            if info is not None:
                self.update_available.emit(info)
            else:
                self.up_to_date.emit()
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            _ACTIVE_BG_WORKERS.discard(self)


class _UpdateDownloadThread(QThread):
    progress = Signal(int, int, float)  # done, total, speed_bps
    finished_ok = Signal(str)  # local installer path
    failed = Signal(str)

    def __init__(self, info: ReleaseInfo, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._info = info
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            path = download_release_asset(
                self._info,
                progress_cb=lambda d, t, s: self.progress.emit(d, t, s),
                cancel_event=self._cancel,
            )
            self.finished_ok.emit(str(path))
        except InterruptedError:
            self.failed.emit("已取消下载更新。")
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDialog(QDialog):
    """自动更新弹窗：支持展示更新日志、下载进度、SHA256 校验与一键升级重启。"""

    def __init__(self, parent: Optional[QWidget], repo: str, preloaded: Optional[ReleaseInfo] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("NShell 软件更新")
        self.setMinimumWidth(520)
        self._repo = repo
        self._info: Optional[ReleaseInfo] = preloaded
        self._check_thread: Optional[UpdateCheckThread] = None
        self._dl_thread: Optional[_UpdateDownloadThread] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.lbl_title = QLabel("正在检查更新...", self)
        self.lbl_title.setObjectName("AppTitle")
        self.lbl_badge = QLabel(f"当前 v{APP_VERSION}", self)
        self.lbl_badge.setObjectName("AccentPill")
        hdr.addWidget(self.lbl_title)
        hdr.addWidget(self.lbl_badge)
        hdr.addStretch()
        root.addLayout(hdr)

        self.lbl_meta = QLabel(f"运行形态：{get_install_mode_label()} · 更新源：{repo or '未配置'}", self)
        self.lbl_meta.setObjectName("MutedText")
        self.lbl_meta.setWordWrap(True)
        root.addWidget(self.lbl_meta)

        self.notes_card = QFrame(self)
        self.notes_card.setObjectName("FormCard")
        nv = QVBoxLayout(self.notes_card)
        nv.setContentsMargins(12, 10, 12, 10)
        nv.setSpacing(6)
        lbl_notes_hdr = QLabel("更新内容", self.notes_card)
        lbl_notes_hdr.setObjectName("SectionTitle")
        nv.addWidget(lbl_notes_hdr)

        self.txt_notes = QPlainTextEdit(self.notes_card)
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setMinimumHeight(140)
        self.txt_notes.setMaximumHeight(240)
        nv.addWidget(self.txt_notes)
        self.notes_card.setVisible(False)
        root.addWidget(self.notes_card)

        self.prog_wrap = QWidget(self)
        pv = QVBoxLayout(self.prog_wrap)
        pv.setContentsMargins(0, 2, 0, 0)
        pv.setSpacing(5)
        self.bar = QProgressBar(self.prog_wrap)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.lbl_prog = QLabel("", self.prog_wrap)
        self.lbl_prog.setObjectName("MutedText")
        pv.addWidget(self.bar)
        pv.addWidget(self.lbl_prog)
        self.prog_wrap.setVisible(False)
        root.addWidget(self.prog_wrap)

        btn_row = QHBoxLayout()
        self.btn_open_web = QPushButton("打开 GitHub 发布页", self)
        self.btn_open_web.setObjectName("GhostButton")
        self.btn_open_web.clicked.connect(self._open_release_page)
        self.btn_open_web.setVisible(False)
        btn_row.addWidget(self.btn_open_web)
        btn_row.addStretch()

        self.btn_cancel = QPushButton("关闭", self)
        self.btn_cancel.clicked.connect(self._on_cancel_clicked)
        self.btn_update = QPushButton("立即下载并更新", self)
        self.btn_update.setObjectName("PrimaryButton")
        self.btn_update.clicked.connect(self._start_download)
        self.btn_update.setVisible(False)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_update)
        root.addLayout(btn_row)

        if self._info is not None:
            self._show_release(self._info)
        else:
            self._start_check()

    def _start_check(self) -> None:
        if not self._repo:
            self.lbl_title.setText("尚未配置 GitHub 更新仓库")
            self.lbl_meta.setText("请在「系统设置 → 常规与外观 → 更新仓库」填入您的 GitHub 仓库（如 用户名/NShell）。")
            return
        self._check_thread = UpdateCheckThread(self._repo, timeout=8.0, parent=None)
        self._check_thread.update_available.connect(self._show_release)
        self._check_thread.up_to_date.connect(self._show_up_to_date)
        self._check_thread.failed.connect(self._show_error)
        self._check_thread.start()

    def _show_up_to_date(self) -> None:
        self.lbl_title.setText("当前已是最新版本")
        self.lbl_badge.setText(f"v{APP_VERSION}")
        self.lbl_meta.setText(f"已核对 GitHub 仓库 {self._repo}，暂无新版本发布。")

    def _show_error(self, err: str) -> None:
        self.lbl_title.setText("检查更新未成功")
        self.lbl_meta.setText(err)
        if self._repo:
            self.btn_open_web.setVisible(True)

    def _show_release(self, info: ReleaseInfo) -> None:
        self._info = info
        self.lbl_title.setText(f"发现新版本 v{info.version}")
        self.lbl_badge.setText(f"v{APP_VERSION} → v{info.version}")
        mode_hint = "MSI 安装包覆盖升级" if info.asset_kind == "msi" else "便携单文件原地替换升级"
        size_hint = f" · {format_size_cn(info.asset_size)}" if info.asset_size > 0 else ""
        date_hint = f" · 发布于 {info.published_at}" if info.published_at else ""
        self.lbl_meta.setText(f"{info.asset_name or '手动下载'}{size_hint}{date_hint}（{mode_hint}）")
        self.txt_notes.setPlainText(info.notes or "优化体验并修复已知问题。")
        self.notes_card.setVisible(True)
        self.btn_open_web.setVisible(True)
        self.btn_update.setVisible(bool(info.asset_url))

    def _open_release_page(self) -> None:
        url = self._info.html_url if self._info and self._info.html_url else f"https://github.com/{self._repo}/releases"
        QDesktopServices.openUrl(QUrl(url))

    def _start_download(self) -> None:
        if self._info is None or self._dl_thread is not None:
            return
        self.btn_update.setEnabled(False)
        self.btn_update.setText("正在下载...")
        self.btn_cancel.setText("取消下载")
        self.prog_wrap.setVisible(True)
        self.bar.setValue(0)
        self.lbl_prog.setText("正在连接下载节点...")

        self._dl_thread = _UpdateDownloadThread(self._info, self)
        self._dl_thread.progress.connect(self._on_dl_progress)
        self._dl_thread.finished_ok.connect(self._on_dl_finished)
        self._dl_thread.failed.connect(self._on_dl_failed)
        self._dl_thread.start()

    def _on_dl_progress(self, done: int, total: int, speed: float) -> None:
        if total > 0:
            pct = max(0, min(100, int(done * 100 / total)))
            self.bar.setValue(pct)
            self.lbl_prog.setText(f"已下载 {format_size_cn(done)} / {format_size_cn(total)} · {format_speed_cn(speed)}（{pct}%）")
        else:
            self.lbl_prog.setText(f"已下载 {format_size_cn(done)} · {format_speed_cn(speed)}")

    def _on_dl_finished(self, local_path: str) -> None:
        self._dl_thread = None
        self.bar.setValue(100)
        self.lbl_prog.setText("下载与完整性校验通过，正在准备升级...")
        try:
            kind = self._info.asset_kind if self._info else ""
            msg = apply_downloaded_update(Path(local_path), kind)
            self.lbl_prog.setText(msg)
            if getattr(sys, "frozen", False) and sys.platform == "win32":
                self.accept()
                app = QApplication.instance()
                if app is not None:
                    app.quit()
            else:
                self.btn_update.setText("下载完成")
                self.btn_cancel.setText("关闭")
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(local_path).parent)))
        except Exception as exc:
            self._on_dl_failed(str(exc))

    def _on_dl_failed(self, err: str) -> None:
        self._dl_thread = None
        self.btn_update.setEnabled(True)
        self.btn_update.setText("重试下载")
        self.btn_cancel.setText("关闭")
        self.lbl_prog.setText(f"更新失败：{err}")

    def _on_cancel_clicked(self) -> None:
        if self._dl_thread is not None and self._dl_thread.isRunning():
            self._dl_thread.cancel()
            self._dl_thread.wait(800)
        self.reject()

    def closeEvent(self, event) -> None:
        if self._dl_thread is not None and self._dl_thread.isRunning():
            self._dl_thread.cancel()
            self._dl_thread.wait(800)
        if self._check_thread is not None:
            try:
                self._check_thread.update_available.disconnect(self._show_release)
                self._check_thread.up_to_date.disconnect(self._show_up_to_date)
                self._check_thread.failed.disconnect(self._show_error)
            except Exception:
                pass
            self._check_thread = None
        super().closeEvent(event)
