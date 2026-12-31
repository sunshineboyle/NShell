"""极简底部传输通知条与后台多线程上传下载管理器（平时自动隐藏，传输时优雅弹出）。"""

from __future__ import annotations

import os
import posixpath
import threading
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n_utils import format_size_cn, format_speed_cn, translate_error
from app.ui.icon_factory import create_badge_icon

if TYPE_CHECKING:
    from app.core.ssh_engine import RemoteSession


@dataclass
class TransferRecord:
    task_id: str
    direction: str  # 上传 | 下载
    file_name: str
    local_path: str
    remote_path: str
    total_bytes: int = 0
    done_bytes: int = 0
    speed_bps: float = 0.0
    status: str = "等待中"  # 等待中 | 传输中 | 已完成 | 已取消 | 传输失败
    message: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event)


class UploadBatchWorker(QThread):
    """独立线程执行单文件、多文件或递归文件夹上传任务。"""

    task_added = Signal(object)
    task_progress = Signal(str, int, int, float)
    task_finished = Signal(str, str, str)
    batch_completed = Signal(str)

    def __init__(
        self,
        session: RemoteSession,
        local_paths: List[str],
        remote_dir: str,
        conflict_mode: str = "overwrite",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._local_paths = local_paths
        self._remote_dir = remote_dir
        self._conflict_mode = conflict_mode
        self._cancel_map: Dict[str, threading.Event] = {}

    def cancel_task(self, task_id: str) -> None:
        ev = self._cancel_map.get(task_id)
        if ev is not None:
            ev.set()

    def run(self) -> None:
        from app.core.ssh_engine import RemoteSession

        dirs_to_create, files_to_upload = RemoteSession.collect_local_upload_items(self._local_paths, self._remote_dir)
        sftp = None
        try:
            sftp = self._session.open_dedicated_sftp()
            for r_dir in dirs_to_create:
                RemoteSession._mkdir_p(sftp, r_dir)

            if not files_to_upload and dirs_to_create:
                rec = TransferRecord(
                    task_id=str(uuid.uuid4()),
                    direction="上传",
                    file_name=posixpath.basename(dirs_to_create[0]),
                    local_path=self._local_paths[0] if self._local_paths else "",
                    remote_path=dirs_to_create[0],
                    status="已完成",
                    message="空目录已创建",
                )
                self.task_added.emit(rec)
                self.task_finished.emit(rec.task_id, "已完成", rec.message)
                self.batch_completed.emit(self._remote_dir)
                return

            records: List[TransferRecord] = []
            for local_f, remote_f, size in files_to_upload:
                rec = TransferRecord(
                    task_id=str(uuid.uuid4()),
                    direction="上传",
                    file_name=os.path.basename(local_f),
                    local_path=local_f,
                    remote_path=remote_f,
                    total_bytes=size,
                    status="等待中",
                    message="等待上传",
                )
                self._cancel_map[rec.task_id] = rec.cancel_event
                records.append(rec)
                self.task_added.emit(rec)

            for rec in records:
                if rec.cancel_event.is_set():
                    self.task_finished.emit(rec.task_id, "已取消", "已取消")
                    continue
                self.task_progress.emit(rec.task_id, 0, rec.total_bytes, 0.0)
                try:
                    msg = RemoteSession.upload_single_file(
                        sftp=sftp,
                        local_path=rec.local_path,
                        remote_path=rec.remote_path,
                        conflict_mode=self._conflict_mode,
                        progress_cb=lambda done, total, spd, tid=rec.task_id: self.task_progress.emit(tid, done, total, spd),
                        cancel_event=rec.cancel_event,
                    )
                    self.task_finished.emit(rec.task_id, "已完成", msg)
                except InterruptedError:
                    self.task_finished.emit(rec.task_id, "已取消", "已取消")
                except Exception as exc:
                    self.task_finished.emit(rec.task_id, "传输失败", translate_error(exc))
        except Exception as exc:
            rec = TransferRecord(
                task_id=str(uuid.uuid4()),
                direction="上传",
                file_name=os.path.basename(self._local_paths[0]) if self._local_paths else "上传任务",
                local_path=self._local_paths[0] if self._local_paths else "",
                remote_path=self._remote_dir,
                status="传输失败",
                message=translate_error(exc),
            )
            self.task_added.emit(rec)
            self.task_finished.emit(rec.task_id, "传输失败", rec.message)
        finally:
            if sftp is not None:
                try:
                    sftp.close()
                except Exception:
                    pass
            self.batch_completed.emit(self._remote_dir)


class DownloadBatchWorker(QThread):
    """独立线程执行单文件、多文件或递归文件夹下载任务。"""

    task_added = Signal(object)
    task_progress = Signal(str, int, int, float)
    task_finished = Signal(str, str, str)

    def __init__(
        self,
        session: RemoteSession,
        remote_paths: List[str],
        local_target: str,
        single_file_direct: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._remote_paths = remote_paths
        self._local_target = local_target
        self._single_file_direct = single_file_direct
        self._cancel_map: Dict[str, threading.Event] = {}

    def cancel_task(self, task_id: str) -> None:
        ev = self._cancel_map.get(task_id)
        if ev is not None:
            ev.set()

    def run(self) -> None:
        from app.core.ssh_engine import RemoteSession

        sftp = None
        try:
            sftp = self._session.open_dedicated_sftp()
            if self._single_file_direct and len(self._remote_paths) == 1:
                r_path = self._remote_paths[0]
                st = sftp.stat(r_path)
                dirs_to_create = []
                files_to_download = [(r_path, self._local_target, int(st.st_size or 0))]
            else:
                dirs_to_create, files_to_download = RemoteSession.collect_remote_download_items(
                    sftp, self._remote_paths, self._local_target
                )

            for l_dir in dirs_to_create:
                os.makedirs(l_dir, exist_ok=True)

            if not files_to_download and dirs_to_create:
                rec = TransferRecord(
                    task_id=str(uuid.uuid4()),
                    direction="下载",
                    file_name=os.path.basename(dirs_to_create[0]),
                    local_path=dirs_to_create[0],
                    remote_path=self._remote_paths[0] if self._remote_paths else "",
                    status="已完成",
                    message="空目录已创建",
                )
                self.task_added.emit(rec)
                self.task_finished.emit(rec.task_id, "已完成", rec.message)
                return

            records: List[TransferRecord] = []
            for remote_f, local_f, size in files_to_download:
                rec = TransferRecord(
                    task_id=str(uuid.uuid4()),
                    direction="下载",
                    file_name=posixpath.basename(remote_f),
                    local_path=local_f,
                    remote_path=remote_f,
                    total_bytes=size,
                    status="等待中",
                    message="等待下载",
                )
                self._cancel_map[rec.task_id] = rec.cancel_event
                records.append(rec)
                self.task_added.emit(rec)

            for rec in records:
                if rec.cancel_event.is_set():
                    self.task_finished.emit(rec.task_id, "已取消", "已取消")
                    continue
                self.task_progress.emit(rec.task_id, 0, rec.total_bytes, 0.0)
                try:
                    msg = RemoteSession.download_single_file(
                        sftp=sftp,
                        remote_path=rec.remote_path,
                        local_path=rec.local_path,
                        progress_cb=lambda done, total, spd, tid=rec.task_id: self.task_progress.emit(tid, done, total, spd),
                        cancel_event=rec.cancel_event,
                    )
                    self.task_finished.emit(rec.task_id, "已完成", msg)
                except InterruptedError:
                    self.task_finished.emit(rec.task_id, "已取消", "已取消")
                except Exception as exc:
                    self.task_finished.emit(rec.task_id, "传输失败", translate_error(exc))
        except Exception as exc:
            rec = TransferRecord(
                task_id=str(uuid.uuid4()),
                direction="下载",
                file_name=posixpath.basename(self._remote_paths[0]) if self._remote_paths else "下载任务",
                local_path=self._local_target,
                remote_path=self._remote_paths[0] if self._remote_paths else "",
                status="传输失败",
                message=translate_error(exc),
            )
            self.task_added.emit(rec)
            self.task_finished.emit(rec.task_id, "传输失败", rec.message)
        finally:
            if sftp is not None:
                try:
                    sftp.close()
                except Exception:
                    pass


class _TransferCardWidget(QFrame):
    """底部极简传输小卡片（单行紧凑显示文件名、进度与一键打开/取消）。"""

    def __init__(self, rec: TransferRecord, on_cancel, on_open_dir, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("TransferCard")
        self.setFixedWidth(238)
        self.setFixedHeight(44)
        self._rec = rec
        self._on_cancel = on_cancel
        self._on_open_dir = on_open_dir
        self.setToolTip(f"{rec.direction}：{rec.file_name}\n本地：{rec.local_path}\n远程：{rec.remote_path}")

        outer = QHBoxLayout(self)
        outer.setContentsMargins(8, 4, 6, 4)
        outer.setSpacing(6)

        icon_lbl = QLabel(self)
        ico = create_badge_icon("upload" if rec.direction == "上传" else "download", 18)
        icon_lbl.setPixmap(ico.pixmap(18, 18))
        outer.addWidget(icon_lbl)

        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(2)

        display_name = rec.file_name if len(rec.file_name) <= 18 else rec.file_name[:16] + "…"
        self.lbl_name = QLabel(display_name, self)
        self.lbl_name.setStyleSheet("font-size: 9pt; font-weight: bold;")

        self.lbl_sub = QLabel(f"{format_size_cn(rec.total_bytes)} · {rec.status}", self)
        self.lbl_sub.setObjectName("MutedText")
        self.lbl_sub.setStyleSheet("font-size: 8.5pt;")

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)

        mid.addWidget(self.lbl_name)
        mid.addWidget(self.lbl_sub)
        mid.addWidget(self.bar)
        outer.addLayout(mid, 1)

        self.btn_action = QPushButton("取消", self)
        self.btn_action.setObjectName("MiniAction")
        self.btn_action.clicked.connect(self._handle_action)
        outer.addWidget(self.btn_action)

    def _handle_action(self) -> None:
        if self._rec.status in ("等待中", "传输中"):
            self._on_cancel(self._rec.task_id)
        elif self._rec.status == "已完成" and self._rec.local_path:
            self._on_open_dir(self._rec.local_path)

    def update_progress(self, done: int, total: int, speed: float) -> None:
        pct = 100 if total == 0 else min(100, int(done * 100 / max(1, total)))
        self.bar.setVisible(True)
        self.bar.setValue(pct)
        action_word = "上传中" if self._rec.direction == "上传" else "下载中"
        self.lbl_sub.setText(f"{action_word} {pct}% · {format_speed_cn(speed)}")

    def mark_finished(self, status: str, message: str) -> None:
        if status == "已完成":
            self.bar.setVisible(False)
            done_word = "已上传" if self._rec.direction == "上传" else "已下载"
            self.lbl_sub.setText(f"{format_size_cn(self._rec.total_bytes)} {done_word}")
            if self._rec.local_path:
                self.btn_action.setText("打开")
                self.btn_action.setEnabled(True)
            else:
                self.btn_action.setVisible(False)
        else:
            self.bar.setVisible(False)
            self.lbl_sub.setText(f"{status}")
            self.lbl_sub.setToolTip(message or status)
            self.btn_action.setVisible(False)


class _TransferHistoryDialog(QDialog):
    """查看全部传输记录的弹窗（仅在用户点击“全部”时弹出）。"""

    def __init__(self, records: List[TransferRecord], on_cancel, on_open_dir, on_clear, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("全部文件传输记录")
        self.resize(780, 420)
        self._records = records
        self._on_cancel = on_cancel
        self._on_open_dir = on_open_dir
        self._on_clear = on_clear

        root = QVBoxLayout(self)
        root.setSpacing(10)

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(["方向", "文件名称", "大小", "状态", "说明", "操作"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(0, 56)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.resizeSection(1, 200)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(2, 110)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(3, 84)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(5, 86)
        root.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        btn_clear = QPushButton("清理已完成记录", self)
        btn_clear.clicked.connect(self._do_clear)
        btn_close = QPushButton("关闭", self)
        btn_close.setObjectName("PrimaryButton")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)

        self._populate()

    def _populate(self) -> None:
        self.table.setRowCount(len(self._records))
        for r, rec in enumerate(self._records):
            self.table.setItem(r, 0, QTableWidgetItem(rec.direction))
            name_it = QTableWidgetItem(rec.file_name)
            name_it.setToolTip(f"本地：{rec.local_path}\n远程：{rec.remote_path}")
            self.table.setItem(r, 1, name_it)
            self.table.setItem(r, 2, QTableWidgetItem(format_size_cn(rec.total_bytes)))
            self.table.setItem(r, 3, QTableWidgetItem(rec.status))
            self.table.setItem(r, 4, QTableWidgetItem(rec.message or rec.status))
            if rec.status in ("等待中", "传输中"):
                btn = QPushButton("取消", self)
                btn.setObjectName("MiniDanger")
                btn.clicked.connect(lambda _=False, tid=rec.task_id: (self._on_cancel(tid), self.accept()))
                self.table.setCellWidget(r, 5, btn)
            elif rec.status == "已完成" and rec.local_path:
                btn = QPushButton("打开目录", self)
                btn.setObjectName("MiniAction")
                btn.clicked.connect(lambda _=False, p=rec.local_path: self._on_open_dir(p))
                self.table.setCellWidget(r, 5, btn)

    def _do_clear(self) -> None:
        self._on_clear()
        self.accept()


class TransferPanel(QFrame):
    """底部极简横向传输通知条（无任务时自动隐藏，不占终端空间）。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("TransferStrip")
        self.setFixedHeight(56)
        self._records: Dict[str, TransferRecord] = {}
        self._order: List[str] = []
        self._cards: Dict[str, _TransferCardWidget] = {}
        self._workers: List[QThread] = []
        self._worker_by_task: Dict[str, QThread] = {}

        self._build_ui()
        self.setVisible(False)  # 默认隐藏，有传输时自动弹出

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 5, 10, 5)
        root.setSpacing(8)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(46)

        self.card_container = QWidget(self.scroll)
        self.card_container.setObjectName("TransferScrollContent")
        self.card_layout = QHBoxLayout(self.card_container)
        self.card_layout.setContentsMargins(0, 0, 0, 0)
        self.card_layout.setSpacing(8)
        self.card_layout.addStretch()
        self.scroll.setWidget(self.card_container)
        root.addWidget(self.scroll, 1)

        self.btn_all = QPushButton("全部记录", self)
        self.btn_all.setObjectName("MiniAction")
        self.btn_all.clicked.connect(self.open_history_dialog)

        self.btn_hide = QPushButton("收起", self)
        self.btn_hide.setObjectName("MiniAction")
        self.btn_hide.clicked.connect(lambda: self.setVisible(False))

        root.addWidget(self.btn_all)
        root.addWidget(self.btn_hide)

    def start_upload(
        self,
        session: RemoteSession,
        local_paths: List[str],
        remote_dir: str,
        conflict_mode: str = "overwrite",
        on_completed=None,
    ) -> None:
        self.setVisible(True)
        worker = UploadBatchWorker(session, local_paths, remote_dir, conflict_mode, self)
        worker.task_added.connect(lambda rec, w=worker: self._add_record(rec, w))
        worker.task_progress.connect(self._update_progress)
        worker.task_finished.connect(self._finish_record)
        if on_completed is not None:
            worker.batch_completed.connect(on_completed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._workers.append(worker)
        worker.start()

    def start_download(
        self,
        session: RemoteSession,
        remote_paths: List[str],
        local_target: str,
        single_file_direct: bool = False,
    ) -> None:
        self.setVisible(True)
        worker = DownloadBatchWorker(session, remote_paths, local_target, single_file_direct, self)
        worker.task_added.connect(lambda rec, w=worker: self._add_record(rec, w))
        worker.task_progress.connect(self._update_progress)
        worker.task_finished.connect(self._finish_record)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._workers.append(worker)
        worker.start()

    def _cleanup_worker(self, worker: QThread) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def _add_record(self, rec: TransferRecord, worker: QThread) -> None:
        self._records[rec.task_id] = rec
        self._order.insert(0, rec.task_id)
        self._worker_by_task[rec.task_id] = worker

        card = _TransferCardWidget(rec, self._cancel_task, self._open_local_folder, self.card_container)
        self._cards[rec.task_id] = card
        self.card_layout.insertWidget(0, card)
        self.setVisible(True)
        self._refresh_button_label()

    def _update_progress(self, task_id: str, done: int, total: int, speed: float) -> None:
        rec = self._records.get(task_id)
        if rec is None:
            return
        rec.done_bytes = done
        rec.total_bytes = total
        rec.speed_bps = speed
        rec.status = "传输中"
        card = self._cards.get(task_id)
        if card is not None:
            card.update_progress(done, total, speed)

    def _finish_record(self, task_id: str, status: str, message: str) -> None:
        rec = self._records.get(task_id)
        if rec is None:
            return
        rec.status = status
        rec.message = message
        rec.speed_bps = 0.0
        card = self._cards.get(task_id)
        if card is not None:
            card.mark_finished(status, message)
        self._worker_by_task.pop(task_id, None)
        self._refresh_button_label()

    def _cancel_task(self, task_id: str) -> None:
        rec = self._records.get(task_id)
        if rec is not None:
            rec.cancel_event.set()
        worker = self._worker_by_task.get(task_id)
        if worker is not None and hasattr(worker, "cancel_task"):
            worker.cancel_task(task_id)

    def _open_local_folder(self, local_path: str) -> None:
        target = local_path if os.path.isdir(local_path) else os.path.dirname(local_path)
        if target and os.path.exists(target):
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))

    def _refresh_button_label(self) -> None:
        total = len(self._records)
        self.btn_all.setText(f"全部记录（{total}）" if total > 0 else "全部记录")

    def open_history_dialog(self) -> None:
        ordered = [self._records[tid] for tid in self._order if tid in self._records]
        dlg = _TransferHistoryDialog(ordered, self._cancel_task, self._open_local_folder, self.clear_finished, self)
        dlg.exec()

    def clear_finished(self) -> None:
        removable = [tid for tid, rec in self._records.items() if rec.status in ("已完成", "已取消", "传输失败")]
        for tid in removable:
            self._records.pop(tid, None)
            if tid in self._order:
                self._order.remove(tid)
            card = self._cards.pop(tid, None)
            if card is not None:
                self.card_layout.removeWidget(card)
                card.deleteLater()
        self._refresh_button_label()
        if not self._records:
            self.setVisible(False)

    def has_active_transfers(self) -> bool:
        return bool(self._workers)

    def shutdown_all(self) -> None:
        for rec in self._records.values():
            rec.cancel_event.set()
        for w in list(self._workers):
            w.wait(1000)
