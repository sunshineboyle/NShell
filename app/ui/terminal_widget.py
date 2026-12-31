"""高颜值高性能交互式终端控件：优选清晰等宽字体、完整Tab补全、划选自动复制、双击选词、中键粘贴与直接拖拽上传。"""

from __future__ import annotations

import socket
import threading
import time
import unicodedata
from typing import Callable, Dict, List, Optional, Tuple

import paramiko
import pyte
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QInputMethodEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollBar,
    QVBoxLayout,
    QWidget,
)

from app.core.session_logger import SessionArchiveLogger

from app.core.smart_features import (
    DangerMatch,
    compute_ip_spans,
    compute_line_highlights,
    detect_dangerous_command,
    is_prompt_command_line,
)
from app.ui.theme import TERMINAL_THEMES, load_bundled_fonts

# 字体风格预设（全部中文描述，自动匹配本机已安装的最佳等宽字体）
FONT_STYLES: Dict[str, Tuple[str, List[str]]] = {
    "default": (
        "清晰等宽（推荐）",
        ["JetBrains Mono", "Cascadia Mono", "Cascadia Code", "Sarasa Mono SC", "Fira Code", "Consolas", "DejaVu Sans Mono"],
    ),
    "modern": (
        "圆润等宽",
        ["DejaVu Sans Mono", "Consolas", "Lucida Console"],
    ),
    "compact": (
        "紧凑等宽",
        ["Lucida Console", "Consolas", "DejaVu Sans Mono"],
    ),
}


def pick_best_mono_font(style_key: str = "default") -> str:
    """从离线内嵌字体与本机字体中挑选最清晰的等宽字体（优先 JetBrains Mono）。"""
    load_bundled_fonts()
    installed = set(QFontDatabase.families())
    candidates = FONT_STYLES.get(style_key, FONT_STYLES["default"])[1]
    for name in candidates:
        if name in installed:
            return name
    for fallback in ("Consolas", "DejaVu Sans Mono", "Lucida Console"):
        if fallback in installed:
            return fallback
    return "Consolas"


def _char_display_width(ch: str) -> int:
    if not ch:
        return 1
    eaw = unicodedata.east_asian_width(ch)
    return 2 if eaw in ("W", "F") else 1


def _is_word_char(ch: str) -> bool:
    if not ch or ch.isspace():
        return False
    return ch.isalnum() or ch in ("_", "-", ".", "/", ":", "~", "@", "+")


def _build_xterm_256_palette() -> Dict[int, str]:
    palette: Dict[int, str] = {}
    steps = (0, 95, 135, 175, 215, 255)
    idx = 16
    for r in steps:
        for g in steps:
            for b in steps:
                palette[idx] = f"#{r:02x}{g:02x}{b:02x}"
                idx += 1
    for i in range(24):
        v = 8 + i * 10
        palette[232 + i] = f"#{v:02x}{v:02x}{v:02x}"
    return palette


_XTERM_256 = _build_xterm_256_palette()


class _CompactHistoryScreen(pyte.HistoryScreen):
    """低内存终端历史缓冲：自动裁剪尾部空白单元格并驻留复用相同 Char 对象，将历史行压缩为稀疏 dict。"""

    _char_pool: Dict[object, object] = {}

    def __init__(self, columns: int, lines: int, history: int = 800, ratio: float = 0.5) -> None:
        super().__init__(columns, lines, history=history, ratio=ratio)

    def _compact_row(self, row) -> dict:
        if not row:
            return {}
        dch = self.default_char
        pool = self._char_pool
        if len(pool) > 4096:
            pool.clear()
        out = {}
        for col, ch in row.items():
            if ch != dch:
                cached = pool.get(ch)
                if cached is None:
                    pool[ch] = ch
                    cached = ch
                out[col] = cached
        return out

    def index(self) -> None:
        top = self.history.top
        prev_last = top[-1] if top else None
        super().index()
        if top:
            newest = top[-1]
            if newest is not prev_last and type(newest) is not dict:
                top[-1] = self._compact_row(newest)

    def compact_history(self) -> None:
        top = self.history.top
        for i in range(len(top)):
            row = top[i]
            if type(row) is not dict:
                top[i] = self._compact_row(row)


class ShellReaderThread(QThread):
    """后台线程持续读取远程交互终端输出。"""

    data_received = Signal(bytes)
    channel_closed = Signal()

    def __init__(self, channel: paramiko.Channel, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._channel = channel
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        while self._running:
            if self._channel.closed or self._channel.eof_received:
                break
            try:
                chunk = self._channel.recv(4096)
                if not chunk:
                    break
                self.data_received.emit(chunk)
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                break
        self.channel_closed.emit()


class TerminalCanvas(QWidget):
    """终端核心画布：清晰等宽字体渲染、Tab补全拦截、划词自动复制、双/三击选中、拖拽文件上传。"""

    scroll_changed = Signal(int, int)
    size_cells_changed = Signal(int, int)
    files_dropped = Signal(list)
    copied_notice = Signal(str)
    user_input_sent = Signal(str)
    cd_command_executed = Signal(str)
    search_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.IBeamCursor)

        self._theme_key = "night"
        self._theme = TERMINAL_THEMES["night"]
        self._font_style = "default"
        self._font_size = 11
        self._font = QFont()
        self._cjk_font = QFont()
        self._apply_font()

        self._cols = 110
        self._rows = 30
        # 800 行稀疏压缩滚动历史，相比原始 1500 行稠密 defaultdict 降低约 80% 终端历史内存占用
        self._screen = _CompactHistoryScreen(self._cols, self._rows, history=800)
        self._screen.set_mode(pyte.modes.LNM)
        self._stream = pyte.ByteStream(self._screen)
        self._color_cache: Dict[Tuple[str, bool], QColor] = {}

        self._channel: Optional[paramiko.Channel] = None
        self._send_lock = threading.Lock()
        self._scroll_offset = 0

        self._sel_start: Optional[Tuple[int, int]] = None
        self._sel_end: Optional[Tuple[int, int]] = None
        self._selecting = False
        self._last_click_time = 0.0
        self._click_count = 0
        self._preedit_text = ""

        # 拖拽文件悬停提示状态
        self._drag_hovering = False
        self._drop_target_dir = "/"

        # 智能交互配置项（可在系统设置中随时修改并实时生效）
        self._auto_copy_on_select = True
        self._right_click_mode = "smart"  # menu | copy | smart
        self._cursor_style = "bar"  # bar(竖线默认) | block(方块)
        self._smart_highlight = True
        self._custom_highlight_rules: List = []
        self._safety_shield = True
        self._danger_confirm_cb: Optional[Callable[[DangerMatch], bool]] = None
        self._cmd_buffer = ""

        # Ctrl+F 终端全文搜索状态
        self._search_query: str = ""
        self._search_case: bool = False
        self._search_matches: List[Tuple[int, int, int]] = []  # (abs_row, col_start, col_end)
        self._search_index: int = -1

        self._cursor_visible = True
        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._toggle_cursor)
        self._blink_timer.start(530)

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._apply_pending_resize)

    def _apply_font(self) -> None:
        best_mono = pick_best_mono_font(self._font_style)
        self._font = QFont()
        self._font.setFamilies([best_mono, "Microsoft YaHei UI", "SimHei"])
        self._font.setPointSize(self._font_size)
        self._font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        self._font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)

        self._cjk_font = QFont("Microsoft YaHei UI", max(9, self._font_size - 1))
        self._cjk_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)

        fm = QFontMetrics(self._font)
        # 严格采用等宽西文字符步宽，确保英文与数字排列紧凑利落（不再松散）
        self._char_w = max(7, fm.horizontalAdvance("0"))
        self._char_h = max(17, fm.height() + 5)
        self._ascent = fm.ascent() + 2

    def set_theme(self, theme_key: str) -> None:
        self._theme_key = theme_key if theme_key in TERMINAL_THEMES else "night"
        self._theme = TERMINAL_THEMES[self._theme_key]
        self._color_cache.clear()
        self.update()

    def set_font_style(self, style_key: str) -> None:
        self._font_style = style_key if style_key in FONT_STYLES else "default"
        self._apply_font()
        self._apply_pending_resize()
        self.update()

    def font_style(self) -> str:
        return self._font_style

    def set_font_size(self, size: int) -> None:
        # 兼容设置里的 10~26 字号，映射到清晰舒适的磅值（9~22 磅）
        pt = max(9, min(22, size - 2 if size >= 13 else size))
        self._font_size = pt
        self._apply_font()
        self._apply_pending_resize()
        self.update()

    def set_font_point_size(self, pt: int) -> None:
        self._font_size = max(9, min(22, pt))
        self._apply_font()
        self._apply_pending_resize()
        self.update()

    def font_point_size(self) -> int:
        return self._font_size

    def set_drop_target_dir(self, remote_dir: str) -> None:
        self._drop_target_dir = remote_dir or "/"

    def set_auto_copy_on_select(self, enabled: bool) -> None:
        self._auto_copy_on_select = bool(enabled)

    def set_right_click_mode(self, mode: str) -> None:
        self._right_click_mode = mode if mode in ("menu", "copy", "smart") else "smart"

    def set_cursor_style(self, style: str) -> None:
        self._cursor_style = "block" if style == "block" else "bar"
        self._cursor_visible = True
        self.update()

    def cursor_style(self) -> str:
        return self._cursor_style

    def set_smart_highlight(self, enabled: bool) -> None:
        self._smart_highlight = bool(enabled)
        self.update()

    def set_custom_highlight_rules(self, rules: Optional[List] = None) -> None:
        self._custom_highlight_rules = list(rules or [])
        self.update()

    def set_safety_shield(self, enabled: bool, confirm_cb: Optional[Callable[[DangerMatch], bool]] = None) -> None:
        self._safety_shield = bool(enabled)
        if confirm_cb is not None:
            self._danger_confirm_cb = confirm_cb

    def export_history_text(self) -> str:
        """导出终端全部历史滚动缓冲区与当前屏幕的纯文本内容。"""
        dch = self._screen.default_char
        all_rows = list(self._screen.history.top) + [self._screen.buffer.get(r, {}) for r in range(self._rows)]
        lines: List[str] = []
        for line_buf in all_rows:
            if not line_buf:
                lines.append("")
                continue
            chars: List[str] = []
            c = 0
            while c < self._cols:
                cell = line_buf.get(c, dch)
                ch = cell.data or " "
                chars.append(ch)
                c += max(1, _char_display_width(ch))
            lines.append("".join(chars).rstrip())
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines)

    def attach_channel(self, channel: Optional[paramiko.Channel]) -> None:
        self._channel = channel
        if channel is not None:
            self._apply_pending_resize()
            self._resize_remote_pty()

    def release_memory(self) -> None:
        """释放滚动历史缓冲区并停止定时器，防止关闭标签后残留内存占用。"""
        self._blink_timer.stop()
        self._resize_timer.stop()
        try:
            self._screen.history.top.clear()
            self._screen.history.bottom.clear()
            self._screen.reset()
        except Exception:
            pass
        self._sel_start = None
        self._sel_end = None
        self._cmd_buffer = ""
        self._search_query = ""
        self._search_matches.clear()
        self._search_index = -1

    def compact_memory(self) -> None:
        """压缩历史滚动缓冲并限制临时颜色缓存大小，用于切走标签或空闲时降内存。"""
        try:
            self._screen.compact_history()
        except Exception:
            pass
        if len(self._color_cache) > 256:
            self._color_cache.clear()

    # ---------- Ctrl+F 终端全文搜索与前后跳转 ----------

    def _all_buffer_rows(self) -> List:
        return list(self._screen.history.top) + [self._screen.buffer.get(r, {}) for r in range(self._rows)]

    def _row_to_text(self, line_buf) -> str:
        if not line_buf:
            return " " * self._cols
        dch = self._screen.default_char
        return "".join((line_buf.get(i, dch).data or " ") for i in range(self._cols))

    def _recompute_search_matches(self) -> None:
        self._search_matches.clear()
        q = self._search_query
        if not q:
            self._search_index = -1
            return
        needle = q if self._search_case else q.lower()
        n_len = len(needle)
        all_rows = self._all_buffer_rows()
        for abs_r, line_buf in enumerate(all_rows):
            text = self._row_to_text(line_buf)
            hay = text if self._search_case else text.lower()
            pos = 0
            while True:
                idx = hay.find(needle, pos)
                if idx < 0:
                    break
                self._search_matches.append((abs_r, idx, idx + n_len))
                pos = idx + max(1, n_len)

    def _scroll_to_abs_row(self, abs_row: int) -> None:
        hist_len = len(self._screen.history.top)
        total = hist_len + self._rows
        desired_top = max(0, min(hist_len, abs_row - self._rows // 2))
        new_offset = max(0, min(hist_len, total - self._rows - desired_top))
        self._scroll_offset = new_offset
        self._emit_scroll_state()

    def set_search(self, query: str, case_sensitive: bool = False) -> Tuple[int, int]:
        """执行终端全量历史搜索并跳转到最新一条匹配项，返回 (当前序号1基, 总匹配数)。"""
        self._search_query = query or ""
        self._search_case = bool(case_sensitive)
        self._recompute_search_matches()
        total = len(self._search_matches)
        if total == 0:
            self._search_index = -1
            self.update()
            return 0, 0
        self._search_index = total - 1
        self._scroll_to_abs_row(self._search_matches[self._search_index][0])
        self.update()
        return self._search_index + 1, total

    def find_next(self) -> Tuple[int, int]:
        if not self._search_query:
            return 0, 0
        self._recompute_search_matches()
        total = len(self._search_matches)
        if total == 0:
            self._search_index = -1
            self.update()
            return 0, 0
        self._search_index = (self._search_index + 1) % total
        self._scroll_to_abs_row(self._search_matches[self._search_index][0])
        self.update()
        return self._search_index + 1, total

    def find_prev(self) -> Tuple[int, int]:
        if not self._search_query:
            return 0, 0
        self._recompute_search_matches()
        total = len(self._search_matches)
        if total == 0:
            self._search_index = -1
            self.update()
            return 0, 0
        self._search_index = (self._search_index - 1) % total
        self._scroll_to_abs_row(self._search_matches[self._search_index][0])
        self.update()
        return self._search_index + 1, total

    def clear_search(self) -> None:
        self._search_query = ""
        self._search_matches.clear()
        self._search_index = -1
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._blink_timer.isActive():
            self._blink_timer.start(530)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._blink_timer.isActive():
            self._blink_timer.stop()
        self.compact_memory()

    def feed_bytes(self, data: bytes) -> None:
        if not data:
            return
        try:
            self._stream.feed(data)
        except Exception:
            try:
                self._stream.feed(data.decode("utf-8", errors="replace").encode("utf-8"))
            except Exception:
                pass
        if self._scroll_offset > 0:
            max_hist = len(self._screen.history.top)
            self._scroll_offset = min(self._scroll_offset, max_hist)
        self._emit_scroll_state()
        self.update()

    def write_local_notice(self, text: str) -> None:
        formatted = text.replace("\n", "\r\n")
        self.feed_bytes(formatted.encode("utf-8"))

    def clear_screen(self) -> None:
        self._screen.reset()
        self._scroll_offset = 0
        self._sel_start = None
        self._sel_end = None
        self._emit_scroll_state()
        self.update()

    def send_text(self, text: str, broadcast: bool = True) -> bool:
        if self._channel is None or self._channel.closed:
            return False
        try:
            with self._send_lock:
                self._channel.sendall(text.encode("utf-8"))
            self._scroll_offset = 0
            self._emit_scroll_state()
            if broadcast:
                self.user_input_sent.emit(text)
            return True
        except Exception:
            return False

    def _emit_cd_if_any(self, candidate: str) -> None:
        cmd = candidate.strip()
        if cmd == "cd":
            self.cd_command_executed.emit("~")
        elif cmd.startswith("cd "):
            target = cmd[3:].strip().split("&&")[0].split(";")[0].strip().strip("'\"")
            if target and target != "-":
                self.cd_command_executed.emit(target)

    def _track_and_send_user_text(self, text: str) -> bool:
        """在用户输入或粘贴发送前执行危险命令安全护盾检测与目录跟随识别。"""
        if not text:
            return False

        # 检查是否包含回车提交
        if "\r" in text or "\n" in text:
            normalized = text.replace("\r\n", "\r").replace("\n", "\r")
            segments = normalized.split("\r")
            submitted_cmds: List[str] = []
            for idx, seg in enumerate(segments):
                if idx < len(segments) - 1:
                    candidate = (self._cmd_buffer + seg).strip()
                    if self._safety_shield:
                        match = detect_dangerous_command(candidate)
                        if match is not None and self._danger_confirm_cb is not None:
                            allowed = self._danger_confirm_cb(match)
                            if not allowed:
                                self._cmd_buffer = ""
                                self.send_text("\x15", broadcast=False)
                                self.copied_notice.emit(f"安全护盾已拦截高危指令：{match.title}")
                                return False
                    if candidate:
                        submitted_cmds.append(candidate)
                    self._cmd_buffer = ""
                else:
                    self._cmd_buffer += seg
            ok = self.send_text(text)
            if ok:
                for c in submitted_cmds:
                    self._emit_cd_if_any(c)
            return ok

        # 非回车输入：同步维护命令缓冲
        for ch in text:
            if ch in ("\x03", "\x04", "\x15"):
                self._cmd_buffer = ""
            elif ch in ("\x7f", "\b"):
                self._cmd_buffer = self._cmd_buffer[:-1]
            elif ord(ch) >= 32:
                self._cmd_buffer += ch
        return self.send_text(text)

    def set_scroll_offset(self, offset: int) -> None:
        max_hist = len(self._screen.history.top)
        self._scroll_offset = max(0, min(offset, max_hist))
        self.update()

    def _emit_scroll_state(self) -> None:
        max_hist = len(self._screen.history.top)
        self.scroll_changed.emit(max_hist, max_hist - self._scroll_offset)

    def _toggle_cursor(self) -> None:
        if self.hasFocus():
            self._cursor_visible = not self._cursor_visible
            self.update()
        elif not self._cursor_visible:
            self._cursor_visible = True
            self.update()

    def _resolve_color(self, color_val: str, is_bg: bool) -> QColor:
        cache_key = (str(color_val or ""), is_bg)
        cached = self._color_cache.get(cache_key)
        if cached is not None:
            return cached
        if not color_val or color_val == "default":
            col = QColor(self._theme["bg"] if is_bg else self._theme["fg"])
        else:
            named = {
                "black": "black",
                "red": "red",
                "green": "green",
                "brown": "yellow",
                "yellow": "yellow",
                "blue": "blue",
                "magenta": "magenta",
                "cyan": "cyan",
                "white": "white",
                "brightblack": "bright_black",
                "brightred": "bright_red",
                "brightgreen": "bright_green",
                "brightyellow": "bright_yellow",
                "brightblue": "bright_blue",
                "brightmagenta": "bright_magenta",
                "brightcyan": "bright_cyan",
                "brightwhite": "bright_white",
            }
            low = str(color_val).lower()
            if low in named:
                col = QColor(self._theme[named[low]])
            elif low.isdigit() and int(low) in _XTERM_256:
                col = QColor(_XTERM_256[int(low)])
            elif len(low) == 6 and all(c in "0123456789abcdef" for c in low):
                col = QColor("#" + low)
            elif low.startswith("#") and len(low) in (4, 7):
                col = QColor(low)
            else:
                col = QColor(self._theme["bg"] if is_bg else self._theme["fg"])
        if len(self._color_cache) < 512:
            self._color_cache[cache_key] = col
        return col

    def _get_visible_rows(self):
        hist_list = list(self._screen.history.top)
        total_hist = len(hist_list)
        if self._scroll_offset <= 0 or total_hist == 0:
            return [self._screen.buffer.get(r, {}) for r in range(self._rows)]
        start_idx = max(0, total_hist - self._scroll_offset)
        combined = hist_list[start_idx:] + [self._screen.buffer.get(r, {}) for r in range(self._rows)]
        return combined[: self._rows]

    def _normalized_selection(self) -> Optional[Tuple[Tuple[int, int], Tuple[int, int]]]:
        if self._sel_start is None or self._sel_end is None:
            return None
        if self._sel_start == self._sel_end:
            return None
        return (self._sel_start, self._sel_end) if self._sel_start <= self._sel_end else (self._sel_end, self._sel_start)

    def _is_cell_selected(self, row: int, col: int, sel: Optional[Tuple[Tuple[int, int], Tuple[int, int]]]) -> bool:
        if sel is None:
            return False
        (sr, sc), (er, ec) = sel
        if row < sr or row > er:
            return False
        if sr == er:
            return sc <= col <= ec
        if row == sr:
            return col >= sc
        if row == er:
            return col <= ec
        return True

    def get_selected_text(self) -> str:
        sel = self._normalized_selection()
        if sel is None:
            return ""
        (sr, sc), (er, ec) = sel
        rows = self._get_visible_rows()
        dch = self._screen.default_char
        lines = []
        for r in range(max(0, sr), min(len(rows) - 1, er) + 1):
            line_buf = rows[r]
            c_start = sc if r == sr else 0
            c_end = ec if r == er else self._cols - 1
            chars = []
            c = c_start
            while c <= c_end:
                cell = line_buf.get(c, dch)
                ch = cell.data or " "
                chars.append(ch)
                c += max(1, _char_display_width(ch))
            lines.append("".join(chars).rstrip())
        return "\n".join(lines).strip("\n")

    def copy_selection(self, notify: bool = True) -> bool:
        txt = self.get_selected_text()
        if txt:
            QGuiApplication.clipboard().setText(txt)
            if notify:
                self.copied_notice.emit(f"已复制 {len(txt)} 个字符到剪贴板")
            return True
        return False

    def paste_clipboard(self) -> None:
        txt = QGuiApplication.clipboard().text()
        if txt:
            self._track_and_send_user_text(txt.replace("\r\n", "\r").replace("\n", "\r"))

    def select_word_at(self, row: int, col: int) -> None:
        rows = self._get_visible_rows()
        if not (0 <= row < len(rows)):
            return
        dch = self._screen.default_char
        line_buf = rows[row]
        ch = line_buf.get(col, dch).data or " "
        if not _is_word_char(ch):
            return
        left = col
        while left > 0 and _is_word_char(line_buf.get(left - 1, dch).data or " "):
            left -= 1
        right = col
        while right < self._cols - 1 and _is_word_char(line_buf.get(right + 1, dch).data or " "):
            right += 1
        self._sel_start = (row, left)
        self._sel_end = (row, right)
        self.update()
        self.copy_selection(notify=True)

    def select_line_at(self, row: int) -> None:
        rows = self._get_visible_rows()
        if not (0 <= row < len(rows)):
            return
        dch = self._screen.default_char
        line_buf = rows[row]
        last_non_space = self._cols - 1
        while last_non_space > 0 and (line_buf.get(last_non_space, dch).data or " ") == " ":
            last_non_space -= 1
        self._sel_start = (row, 0)
        self._sel_end = (row, last_non_space)
        self.update()
        self.copy_selection(notify=True)

    # ---------- 关键修复：拦截 Tab 与 Shift+Tab 键，防止被界面焦点切换吞掉 ----------

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            if isinstance(event, QKeyEvent) and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self.keyPressEvent(event)
                return True
        return super().event(event)

    # ---------- 直接拖拽本地文件/文件夹到终端框上传 ----------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            self._drag_hovering = True
            self.update()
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
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drag_hovering = False
        self.update()
        if event.mimeData().hasUrls():
            local_paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile() and u.toLocalFile()]
            if local_paths:
                self.files_dropped.emit(local_paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    # ---------- 画面绘制 ----------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        bg_default = QColor(self._theme["bg"])
        sel_color = QColor(self._theme["selection"])
        painter.fillRect(self.rect(), bg_default)

        pad_x = 12
        pad_y = 8
        rows = self._get_visible_rows()
        sel = self._normalized_selection()

        # 若用户当前选中了单个非空白词（2~64 字符），在屏幕上联动高亮所有相同词！
        match_token = ""
        if sel is not None and sel[0][0] == sel[1][0]:
            cand = self.get_selected_text().strip()
            if 2 <= len(cand) <= 64 and "\n" not in cand:
                match_token = cand

        is_dark_term = bg_default.lightness() < 128
        prompt_row_bg = QColor(255, 255, 255, 11) if is_dark_term else QColor(15, 23, 42, 10)
        same_word_bg = QColor(255, 255, 255, 34) if is_dark_term else QColor(16, 185, 129, 42)
        same_word_border = QColor(255, 255, 255, 65) if is_dark_term else QColor(16, 185, 129, 110)
        search_other_bg = QColor(250, 204, 21, 78) if is_dark_term else QColor(251, 191, 36, 95)
        search_active_bg = QColor(249, 115, 22, 205)
        search_active_border = QColor(253, 186, 116, 240)

        # 计算当前可见视口对应的绝对行号起点（用于精准映射 Ctrl+F 搜索匹配项）
        hist_len = len(self._screen.history.top)
        vis_abs_start = max(0, hist_len - self._scroll_offset)
        vis_matches_by_row: Dict[int, List[Tuple[int, int, bool]]] = {}
        if self._search_matches:
            for m_idx, (abs_r, cs, ce) in enumerate(self._search_matches):
                vr = abs_r - vis_abs_start
                if 0 <= vr < len(rows):
                    vis_matches_by_row.setdefault(vr, []).append((cs, ce, m_idx == self._search_index))

        dch = self._screen.default_char
        for r_idx, line_buf in enumerate(rows):
            y = pad_y + r_idx * self._char_h
            if line_buf:
                raw_chars = [(line_buf.get(i, dch).data or " ") for i in range(self._cols)]
                raw_line = "".join(raw_chars)
            else:
                raw_line = ""

            # 命令行提示符行柔和底条（方便在长日志中一眼区分每条命令起点）
            if self._smart_highlight and is_prompt_command_line(raw_line):
                painter.fillRect(QRect(0, y, self.width(), self._char_h), prompt_row_bg)

            # Ctrl+F 搜索匹配高亮框（当前激活匹配为橙色高亮，其余匹配为暖黄高亮）
            if r_idx in vis_matches_by_row:
                for cs, ce, is_cur in vis_matches_by_row[r_idx]:
                    mx = pad_x + cs * self._char_w
                    mw = max(1, ce - cs) * self._char_w
                    if is_cur:
                        painter.fillRect(QRect(mx, y + 1, mw, self._char_h - 2), search_active_bg)
                        painter.setPen(search_active_border)
                        painter.drawRect(QRect(mx, y + 1, mw - 1, self._char_h - 3))
                    else:
                        painter.fillRect(QRect(mx, y + 1, mw, self._char_h - 2), search_other_bg)

            # 同词联动高亮背景框
            if match_token:
                start_pos = 0
                tok_len = len(match_token)
                while True:
                    found = raw_line.find(match_token, start_pos)
                    if found < 0:
                        break
                    # 跳过主选区本身，只给其他匹配处绘制柔和联动框
                    if not (sel is not None and r_idx == sel[0][0] and found == sel[0][1]):
                        mx = pad_x + found * self._char_w
                        mw = tok_len * self._char_w
                        painter.fillRect(QRect(mx, y + 1, mw, self._char_h - 2), same_word_bg)
                        painter.setPen(same_word_border)
                        painter.drawRect(QRect(mx, y + 1, mw - 1, self._char_h - 3))
                    start_pos = found + tok_len

            # 智能语法与日志关键词着色（仅对未自带彩色的默认前景色生效）
            smart_col_map: Dict[int, str] = {}
            ip_underline_cols: set[int] = set()
            if self._smart_highlight:
                smart_col_map = compute_line_highlights(raw_line, self._custom_highlight_rules)
                for s_col, e_col in compute_ip_spans(raw_line):
                    for k in range(s_col, e_col):
                        ip_underline_cols.add(k)

            if not line_buf and sel is None:
                continue

            c_idx = 0
            while c_idx < self._cols:
                cell = line_buf.get(c_idx, dch)
                ch = cell.data if cell.data else " "
                w_cells = _char_display_width(ch)
                x = pad_x + c_idx * self._char_w
                cell_w = self._char_w * w_cells

                fg = self._resolve_color(cell.fg, False)
                smart_underlined = False
                if self._smart_highlight and (not cell.fg or cell.fg == "default") and c_idx in smart_col_map:
                    fg = QColor(smart_col_map[c_idx])
                    if c_idx in ip_underline_cols:
                        smart_underlined = True
                bg = self._resolve_color(cell.bg, True)
                if cell.reverse:
                    fg, bg = bg, fg
                if self._is_cell_selected(r_idx, c_idx, sel):
                    bg = sel_color

                if bg != bg_default:
                    painter.fillRect(QRect(x, y, cell_w, self._char_h), bg)

                if ch != " ":
                    base_font = self._cjk_font if w_cells == 2 else self._font
                    if cell.bold or cell.italics or cell.underscore or smart_underlined:
                        font = QFont(base_font)
                        if cell.bold:
                            font.setBold(True)
                        if cell.italics:
                            font.setItalic(True)
                        if cell.underscore or smart_underlined:
                            font.setUnderline(True)
                        painter.setFont(font)
                    else:
                        painter.setFont(base_font)
                    painter.setPen(fg)
                    if w_cells == 2:
                        painter.drawText(QRectF(x, y, cell_w, self._char_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, ch)
                    else:
                        painter.drawText(x, y + self._ascent, ch)

                c_idx += max(1, w_cells)

        # 绘制精致光标（支持「竖线（默认）」与「方块」两种可配置形态，方块模式自动反色重绘底层字符）
        if self._scroll_offset == 0 and not self._screen.cursor.hidden and self._cursor_visible:
            cur_x = self._screen.cursor.x
            cur_y = self._screen.cursor.y
            cx = pad_x + cur_x * self._char_w
            cy = pad_y + cur_y * self._char_h
            cur_color = QColor(self._theme["cursor"])
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if self._cursor_style == "block":
                if self.hasFocus():
                    cur_color.setAlpha(225)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(cur_color)
                    painter.drawRoundedRect(QRectF(cx, cy + 1, self._char_w, self._char_h - 2), 1.5, 1.5)
                    # 方块覆盖字符时以背景反色重绘，确保编辑命令行或 vim 中字符清晰可读
                    if 0 <= cur_y < len(rows):
                        under_cell = rows[cur_y].get(cur_x, dch)
                        under_ch = under_cell.data if under_cell.data else " "
                        if under_ch != " ":
                            uw = _char_display_width(under_ch)
                            painter.setFont(self._cjk_font if uw == 2 else self._font)
                            painter.setPen(bg_default)
                            if uw == 2:
                                painter.drawText(
                                    QRectF(cx, cy, self._char_w * 2, self._char_h),
                                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                                    under_ch,
                                )
                            else:
                                painter.drawText(cx, cy + self._ascent, under_ch)
                else:
                    cur_color.setAlpha(165)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(cur_color, 1.2))
                    painter.drawRoundedRect(QRectF(cx + 0.5, cy + 1.5, self._char_w - 1, self._char_h - 3), 1.5, 1.5)
            else:
                # 竖线光标（默认）：纤细 2px 圆角竖条，类似 VS Code / Termius 精致观感
                cur_color.setAlpha(235 if self.hasFocus() else 125)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(cur_color)
                painter.drawRoundedRect(QRectF(cx, cy + 2, 2.0, self._char_h - 4), 1.0, 1.0)

        # 绘制中文输入法候选预编辑文本
        if self._preedit_text and self._scroll_offset == 0:
            cx = pad_x + self._screen.cursor.x * self._char_w
            cy = pad_y + self._screen.cursor.y * self._char_h
            fm = QFontMetrics(self._cjk_font)
            pw = fm.horizontalAdvance(self._preedit_text) + 10
            painter.fillRect(QRect(cx, cy, pw, self._char_h), QColor("#10B981"))
            painter.setFont(self._cjk_font)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRectF(cx + 5, cy, pw, self._char_h), Qt.AlignmentFlag.AlignVCenter, self._preedit_text)

        # 拖拽文件悬停时的半透明上传引导蒙层
        if self._drag_hovering:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.fillRect(self.rect(), QColor(15, 23, 38, 185))
            box = self.rect().adjusted(28, 28, -28, -28)
            pen = QPen(QColor("#10B981"), 2.0, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(QColor(16, 185, 129, 24))
            painter.drawRoundedRect(box, 14, 14)

            hint_font = QFont("Microsoft YaHei UI", 14, QFont.Weight.DemiBold)
            painter.setFont(hint_font)
            painter.setPen(QColor("#ECFDF5"))
            painter.drawText(
                box,
                Qt.AlignmentFlag.AlignCenter,
                f"松开鼠标即可上传文件或文件夹\n目标远程目录：{self._drop_target_dir}",
            )

        painter.end()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._resize_timer.start(70)

    def _safe_resize_screen(self, new_rows: int, new_cols: int) -> None:
        """安全调整终端缓冲区尺寸，修复 pyte 缩小行数时误删顶部内容并导致光标错位的问题。"""
        old_rows = self._screen.lines
        if new_rows < old_rows:
            drop = max(0, (self._screen.cursor.y + 1) - new_rows)
            old_buf = self._screen.buffer
            new_buf = {}
            for r in range(drop):
                self._screen.history.top.append(self._screen._compact_row(old_buf.get(r, {})))
            for r in range(new_rows):
                src_r = r + drop
                if src_r in old_buf:
                    new_buf[r] = old_buf[src_r]
            self._screen.buffer.clear()
            for r, line in new_buf.items():
                self._screen.buffer[r] = line
            self._screen.lines = new_rows
            self._screen.columns = new_cols
            self._screen.cursor.y = max(0, min(new_rows - 1, self._screen.cursor.y - drop))
            self._screen.cursor.x = max(0, min(new_cols - 1, self._screen.cursor.x))
            self._screen.margins = None
            self._screen.dirty.update(range(new_rows))
        else:
            self._screen.resize(new_rows, new_cols)

    def _apply_pending_resize(self) -> None:
        usable_w = max(80, self.width() - 24)
        usable_h = max(60, self.height() - 16)
        new_cols = max(20, usable_w // self._char_w)
        new_rows = max(5, usable_h // self._char_h)
        if new_cols != self._cols or new_rows != self._rows:
            self._cols = new_cols
            self._rows = new_rows
            self._safe_resize_screen(self._rows, self._cols)
            self._sel_start = None
            self._sel_end = None
            self._resize_remote_pty()
            self.size_cells_changed.emit(self._cols, self._rows)
            self.update()

    def _resize_remote_pty(self) -> None:
        if self._channel is not None and not self._channel.closed:
            try:
                self._channel.resize_pty(width=self._cols, height=self._rows)
            except Exception:
                pass

    def _pos_to_cell(self, pos: QPoint) -> Tuple[int, int]:
        col = max(0, min(self._cols - 1, (pos.x() - 12) // self._char_w))
        row = max(0, min(self._rows - 1, (pos.y() - 8) // self._char_h))
        return (row, col)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        if event.button() == Qt.MouseButton.MiddleButton:
            self.paste_clipboard()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            now = time.monotonic()
            cell = self._pos_to_cell(event.position().toPoint())
            if now - self._last_click_time < 0.35:
                self._click_count += 1
            else:
                self._click_count = 1
            self._last_click_time = now

            if self._click_count == 2:
                self._selecting = False
                self.select_word_at(cell[0], cell[1])
                return
            if self._click_count >= 3:
                self._selecting = False
                self.select_line_at(cell[0])
                self._click_count = 0
                return

            self._sel_start = cell
            self._sel_end = cell
            self._selecting = True
            self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._selecting:
            self._sel_end = self._pos_to_cell(event.position().toPoint())
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._selecting:
            self._selecting = False
            if self._auto_copy_on_select and self._normalized_selection() is not None:
                self.copy_selection(notify=True)
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_font_point_size(self._font_size + (1 if delta > 0 else -1))
            return
        step = 3 if delta > 0 else -3
        self.set_scroll_offset(self._scroll_offset + step)
        self._emit_scroll_state()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        # 按住上档键右键始终弹出完整菜单；否则按系统设置中的右键行为执行
        force_menu = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not force_menu:
            if self._right_click_mode == "copy":
                if self.copy_selection(notify=True):
                    self._sel_start = None
                    self._sel_end = None
                    self.update()
                    return
                # 无选中内容时降级打开菜单方便操作
            elif self._right_click_mode == "smart":
                if self.get_selected_text():
                    self.copy_selection(notify=True)
                    self._sel_start = None
                    self._sel_end = None
                    self.update()
                    return
                self.paste_clipboard()
                return

        menu = QMenu(self)
        act_paste = menu.addAction("粘贴剪贴板内容")
        act_copy = menu.addAction("复制选中内容")
        act_copy.setEnabled(bool(self.get_selected_text()))
        act_find = menu.addAction("搜索终端内容 (Ctrl+F)")
        menu.addSeparator()
        act_clear = menu.addAction("清空终端屏幕")
        menu.addSeparator()
        font_menu = menu.addMenu("终端字体风格")
        for key, (label, _) in FONT_STYLES.items():
            a = font_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(self._font_style == key)
            a.triggered.connect(lambda _=False, k=key: self.set_font_style(k))
        cursor_menu = menu.addMenu("终端光标样式")
        for c_key, c_label in (("bar", "竖线（默认）"), ("block", "方块")):
            ca = cursor_menu.addAction(c_label)
            ca.setCheckable(True)
            ca.setChecked(self._cursor_style == c_key)
            ca.triggered.connect(lambda _=False, ck=c_key: self.set_cursor_style(ck))
        act_zoom_in = menu.addAction("放大终端字号")
        act_zoom_out = menu.addAction("缩小终端字号")
        act_zoom_reset = menu.addAction("恢复默认字号")

        chosen = menu.exec(event.globalPos())
        if chosen == act_copy:
            self.copy_selection(notify=True)
        elif chosen == act_paste:
            self.paste_clipboard()
        elif chosen == act_find:
            self.search_requested.emit()
        elif chosen == act_clear:
            self.clear_screen()
        elif chosen == act_zoom_in:
            self.set_font_point_size(self._font_size + 1)
        elif chosen == act_zoom_out:
            self.set_font_point_size(self._font_size - 1)
        elif chosen == act_zoom_reset:
            self.set_font_point_size(11)

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        commit = event.commitString()
        self._preedit_text = event.preeditString()
        if commit:
            self.send_text(commit)
        self.update()

    def inputMethodQuery(self, query: Qt.InputMethodQuery):
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            cx = 12 + self._screen.cursor.x * self._char_w
            cy = 8 + self._screen.cursor.y * self._char_h
            return QRect(cx, cy, self._char_w, self._char_h)
        return super().inputMethodQuery(query)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()

        # 复制与粘贴快捷键（全面兼容终端与桌面习惯）
        if mods & Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_Insert:
                self.copy_selection(notify=True)
                return
            if (mods & Qt.KeyboardModifier.ShiftModifier) and key == Qt.Key.Key_C:
                self.copy_selection(notify=True)
                return
            if (mods & Qt.KeyboardModifier.ShiftModifier) and key == Qt.Key.Key_V:
                self.paste_clipboard()
                return
            if key == Qt.Key.Key_C and self.get_selected_text():
                self.copy_selection(notify=True)
                self._sel_start = None
                self._sel_end = None
                self.update()
                return
            if key == Qt.Key.Key_V:
                self.paste_clipboard()
                return
            if key == Qt.Key.Key_F:
                self.search_requested.emit()
                return
            if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
                ctrl_char = chr(key - Qt.Key.Key_A + 1)
                self._track_and_send_user_text(ctrl_char)
                return

        if (mods & Qt.KeyboardModifier.ShiftModifier) and key == Qt.Key.Key_Insert:
            self.paste_clipboard()
            return

        special_map = {
            Qt.Key.Key_Return: "\r",
            Qt.Key.Key_Enter: "\r",
            Qt.Key.Key_Backspace: "\x7f",
            Qt.Key.Key_Tab: "\t",
            Qt.Key.Key_Backtab: "\x1b[Z",
            Qt.Key.Key_Escape: "\x1b",
            Qt.Key.Key_Up: "\x1b[A",
            Qt.Key.Key_Down: "\x1b[B",
            Qt.Key.Key_Right: "\x1b[C",
            Qt.Key.Key_Left: "\x1b[D",
            Qt.Key.Key_Home: "\x1b[H",
            Qt.Key.Key_End: "\x1b[F",
            Qt.Key.Key_Insert: "\x1b[2~",
            Qt.Key.Key_Delete: "\x1b[3~",
            Qt.Key.Key_PageUp: "\x1b[5~",
            Qt.Key.Key_PageDown: "\x1b[6~",
            Qt.Key.Key_F1: "\x1bOP",
            Qt.Key.Key_F2: "\x1bOQ",
            Qt.Key.Key_F3: "\x1bOR",
            Qt.Key.Key_F4: "\x1bOS",
            Qt.Key.Key_F5: "\x1b[15~",
            Qt.Key.Key_F6: "\x1b[17~",
            Qt.Key.Key_F7: "\x1b[18~",
            Qt.Key.Key_F8: "\x1b[19~",
            Qt.Key.Key_F9: "\x1b[20~",
            Qt.Key.Key_F10: "\x1b[21~",
            Qt.Key.Key_F11: "\x1b[23~",
            Qt.Key.Key_F12: "\x1b[24~",
        }
        if key in special_map:
            self._track_and_send_user_text(special_map[key])
            return

        txt = event.text()
        if txt:
            self._track_and_send_user_text(txt)


class _SearchLineEdit(QLineEdit):
    """支持 Enter 下一个、Shift+Enter 上一个、Esc 关闭的终端搜索输入框。"""

    next_requested = Signal()
    prev_requested = Signal()
    close_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_requested.emit()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.prev_requested.emit()
            else:
                self.next_requested.emit()
            return
        super().keyPressEvent(event)


class TerminalWidget(QWidget):
    """带垂直历史滚动条、Ctrl+F 快捷搜索条与会话自动归档的完整远程终端组件。"""

    disconnected = Signal()
    files_dropped = Signal(list)
    copied_notice = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.canvas = TerminalCanvas(self)
        self.setFocusProxy(self.canvas)
        self.scrollbar = QScrollBar(Qt.Orientation.Vertical, self)
        self.scrollbar.setRange(0, 0)

        # 内嵌式 Ctrl+F 搜索微条（默认隐藏，零占用高度）
        self.search_bar = QFrame(self)
        self.search_bar.setObjectName("TerminalSearchBar")
        self.search_bar.setFixedHeight(36)
        sb_lay = QHBoxLayout(self.search_bar)
        sb_lay.setContentsMargins(10, 4, 10, 4)
        sb_lay.setSpacing(6)

        self.inp_search = _SearchLineEdit(self.search_bar)
        self.inp_search.setPlaceholderText("搜索终端历史内容（Enter 下一处 / Shift+Enter 上一处 / Esc 关闭）")
        self.inp_search.setFixedHeight(26)
        self.inp_search.textChanged.connect(self._run_live_search)
        self.inp_search.next_requested.connect(self.find_next)
        self.inp_search.prev_requested.connect(self.find_prev)
        self.inp_search.close_requested.connect(self.close_search)

        self.lbl_search_count = QLabel("", self.search_bar)
        self.lbl_search_count.setObjectName("MutedText")
        self.lbl_search_count.setMinimumWidth(52)
        self.lbl_search_count.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._case_sensitive = False
        self.btn_search_case = QPushButton("Aa", self.search_bar)
        self.btn_search_case.setObjectName("SegBtn")
        self.btn_search_case.setToolTip("区分大小写")
        self.btn_search_case.clicked.connect(self._toggle_search_case)

        btn_prev = QPushButton("上一处", self.search_bar)
        btn_prev.setObjectName("MiniAction")
        btn_prev.clicked.connect(self.find_prev)

        btn_next = QPushButton("下一处", self.search_bar)
        btn_next.setObjectName("MiniAction")
        btn_next.clicked.connect(self.find_next)

        btn_close_search = QPushButton("×", self.search_bar)
        btn_close_search.setObjectName("TabCloseBtn")
        btn_close_search.setFixedSize(22, 22)
        btn_close_search.setToolTip("关闭搜索 (Esc)")
        btn_close_search.clicked.connect(self.close_search)

        sb_lay.addWidget(self.inp_search, 1)
        sb_lay.addWidget(self.lbl_search_count)
        sb_lay.addWidget(self.btn_search_case)
        sb_lay.addWidget(btn_prev)
        sb_lay.addWidget(btn_next)
        sb_lay.addWidget(btn_close_search)
        self.search_bar.setVisible(False)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.canvas, 1)
        body.addWidget(self.scrollbar)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.search_bar)
        outer.addLayout(body, 1)

        self._reader: Optional[ShellReaderThread] = None
        self._channel: Optional[paramiko.Channel] = None
        self._archive_logger: Optional[SessionArchiveLogger] = None
        self._syncing_bar = False

        self.canvas.scroll_changed.connect(self._on_scroll_state)
        self.canvas.files_dropped.connect(self.files_dropped.emit)
        self.canvas.copied_notice.connect(self.copied_notice.emit)
        self.canvas.search_requested.connect(self.open_search)
        self.scrollbar.valueChanged.connect(self._on_bar_moved)

    def open_search(self) -> None:
        self.search_bar.setVisible(True)
        sel_txt = self.canvas.get_selected_text().strip()
        if sel_txt and "\n" not in sel_txt and len(sel_txt) <= 80:
            self.inp_search.setText(sel_txt)
        self.inp_search.setFocus()
        self.inp_search.selectAll()
        self._run_live_search()

    def close_search(self) -> None:
        self.search_bar.setVisible(False)
        self.canvas.clear_search()
        self.lbl_search_count.setText("")
        self.canvas.setFocus()

    def _toggle_search_case(self) -> None:
        self._case_sensitive = not self._case_sensitive
        self.btn_search_case.setProperty("active", "true" if self._case_sensitive else "false")
        self.btn_search_case.style().unpolish(self.btn_search_case)
        self.btn_search_case.style().polish(self.btn_search_case)
        self._run_live_search()

    def _update_search_badge(self, cur: int, total: int) -> None:
        if not self.inp_search.text():
            self.lbl_search_count.setText("")
        elif total == 0:
            self.lbl_search_count.setText("无匹配")
        else:
            self.lbl_search_count.setText(f"{cur} / {total}")

    def _run_live_search(self) -> None:
        cur, total = self.canvas.set_search(self.inp_search.text(), self._case_sensitive)
        self._update_search_badge(cur, total)

    def find_next(self) -> None:
        cur, total = self.canvas.find_next()
        self._update_search_badge(cur, total)

    def find_prev(self) -> None:
        cur, total = self.canvas.find_prev()
        self._update_search_badge(cur, total)

    def set_archive_logger(self, logger: Optional[SessionArchiveLogger]) -> None:
        self._archive_logger = logger

    def _on_shell_bytes(self, data: bytes) -> None:
        if self._archive_logger is not None:
            self._archive_logger.write_bytes(data)
        self.canvas.feed_bytes(data)

    def _on_scroll_state(self, max_hist: int, bar_val: int) -> None:
        self._syncing_bar = True
        self.scrollbar.setRange(0, max_hist)
        self.scrollbar.setValue(bar_val)
        self._syncing_bar = False

    def _on_bar_moved(self, val: int) -> None:
        if self._syncing_bar:
            return
        max_hist = self.scrollbar.maximum()
        self.canvas.set_scroll_offset(max_hist - val)

    def set_theme(self, theme_key: str) -> None:
        self.canvas.set_theme(theme_key)

    def set_font_style(self, style_key: str) -> None:
        self.canvas.set_font_style(style_key)

    def set_font_size(self, size: int) -> None:
        self.canvas.set_font_size(size)

    def font_size(self) -> int:
        return self.canvas.font_point_size() + 2

    def set_drop_target_dir(self, remote_dir: str) -> None:
        self.canvas.set_drop_target_dir(remote_dir)

    def clear_screen(self) -> None:
        self.canvas.clear_screen()

    def write_notice(self, text: str) -> None:
        self.canvas.write_local_notice(text)

    def send_command(self, cmd: str, auto_run: bool = True, broadcast: bool = True) -> bool:
        suffix = "\r" if auto_run and not cmd.endswith(("\r", "\n")) else ""
        if auto_run:
            return self.canvas._track_and_send_user_text(cmd + suffix)
        return self.canvas.send_text(cmd + suffix, broadcast=broadcast)

    def send_raw_broadcast(self, raw_text: str) -> bool:
        return self.canvas.send_text(raw_text, broadcast=False)

    def set_cursor_style(self, style: str) -> None:
        self.canvas.set_cursor_style(style)

    def cursor_style(self) -> str:
        return self.canvas.cursor_style()

    def apply_interaction_settings(
        self,
        settings,
        confirm_cb: Optional[Callable[[DangerMatch], bool]] = None,
        custom_rules: Optional[List] = None,
    ) -> None:
        self.canvas.set_auto_copy_on_select(settings.auto_copy_on_select)
        self.canvas.set_right_click_mode(settings.right_click_mode)
        self.canvas.set_cursor_style(getattr(settings, "cursor_style", "bar"))
        self.canvas.set_smart_highlight(settings.enable_smart_highlight)
        if custom_rules is not None:
            self.canvas.set_custom_highlight_rules(custom_rules)
        self.canvas.set_safety_shield(settings.enable_safety_shield, confirm_cb=confirm_cb)

    def export_history_text(self) -> str:
        return self.canvas.export_history_text()

    def attach_channel(self, channel: paramiko.Channel) -> None:
        self.detach_channel()
        self._channel = channel
        self.canvas.attach_channel(channel)
        self._reader = ShellReaderThread(channel, self)
        self._reader.data_received.connect(self._on_shell_bytes)
        self._reader.channel_closed.connect(self._on_channel_closed)
        self._reader.start()
        self.canvas.setFocus()

    def _on_channel_closed(self) -> None:
        self.canvas.write_local_notice("\n【系统提示】远程终端会话已结束。\n")
        self.disconnected.emit()

    def detach_channel(self) -> None:
        if self._reader is not None:
            self._reader.stop()
            self._reader.wait(500)
            self._reader = None
        if self._channel is not None:
            try:
                self._channel.close()
            except Exception:
                pass
            self._channel = None
        self.canvas.attach_channel(None)

    def compact_memory(self) -> None:
        self.canvas.compact_memory()

    def release_memory(self) -> None:
        self.detach_channel()
        self.canvas.release_memory()
