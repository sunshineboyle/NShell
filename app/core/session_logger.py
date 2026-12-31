"""会话操作日志自动归档器：流式剥离 ANSI 控制符并落盘，便于故障回溯。"""

from __future__ import annotations

import codecs
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

# 剥离常见 ANSI 转义序列（CSI 颜色/光标控制、OSC 窗口标题、字符集切换与振铃控制符）
_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_CSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_ESC_OTHER_RE = re.compile(r"\x1b[@-Z\\-_]|\x1b[()#][A-Za-z0-9]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def strip_ansi_text(text: str) -> str:
    """将终端原始输出清洗为可读纯文本（保留换行与制表符）。"""
    if not text:
        return ""
    cleaned = _OSC_RE.sub("", text)
    cleaned = _CSI_RE.sub("", cleaned)
    cleaned = _ESC_OTHER_RE.sub("", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CTRL_RE.sub("", cleaned)
    return cleaned


def _safe_filename_part(raw: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", (raw or "").strip())
    return s[:40] or "session"


class SessionArchiveLogger:
    """线程安全的单会话流式日志归档器。"""

    def __init__(self, log_dir: Path, host_label: str, address: str) -> None:
        self._lock = threading.Lock()
        self._closed = False
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = _safe_filename_part(host_label)
        safe_addr = _safe_filename_part(address)
        self.file_path = self.log_dir / f"{ts}_{safe_name}_{safe_addr}.log"
        self._fp = self.file_path.open("a", encoding="utf-8", buffering=1)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._fp.write(
            f"================ NShell 会话自动归档日志 ================\n"
            f"主机名称：{host_label}\n"
            f"连接地址：{address}\n"
            f"开始时间：{now_str}\n"
            f"=========================================================\n\n"
        )
        self._fp.flush()

    def write_bytes(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            if self._closed or self._fp is None:
                return
            try:
                text = self._decoder.decode(data, final=False)
                cleaned = strip_ansi_text(text)
                if cleaned:
                    self._fp.write(cleaned)
            except Exception:
                pass

    def write_event(self, tag: str, message: str) -> None:
        with self._lock:
            if self._closed or self._fp is None:
                return
            try:
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self._fp.write(f"\n[{now_str}] [{tag}] {message}\n")
                self._fp.flush()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._fp is not None:
                try:
                    tail = self._decoder.decode(b"", final=True)
                    if tail:
                        self._fp.write(strip_ansi_text(tail))
                    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self._fp.write(f"\n[{now_str}] [系统] 会话归档结束\n")
                    self._fp.flush()
                    self._fp.close()
                except Exception:
                    pass
                self._fp = None
