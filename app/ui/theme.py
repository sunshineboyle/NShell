"""NShell 旗舰视觉主题引擎：3 套主推旗舰皮肤（深空黑曜/钛金纯白/午夜琥珀）+ 3 套拓展皮肤 + 10 套终端配色 + 中文精细排版。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPen

# ---------- 离线内嵌现代字体加载器（Inter + HarmonyOS Sans SC + JetBrains Mono） ----------

_BUNDLED_FONTS_LOADED: bool = False
_LOADED_FONT_FILES: List[str] = []
_UI_FONT_CACHE: str = ""


def get_bundled_fonts_dir() -> Path:
    """定位离线内嵌字体目录（同时兼容源码运行与 PyInstaller 单文件打包运行）。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        p = Path(sys._MEIPASS) / "assets" / "fonts"
        if p.exists():
            return p
    return Path(__file__).resolve().parents[2] / "assets" / "fonts"


def load_bundled_fonts() -> List[str]:
    """将 assets/fonts 下的离线等宽字体（JetBrains Mono）注册到 Qt，确保终端与 IP 等宽显示 100% 离线生效。"""
    global _BUNDLED_FONTS_LOADED, _UI_FONT_CACHE
    if _BUNDLED_FONTS_LOADED:
        return list(_LOADED_FONT_FILES)
    if QGuiApplication.instance() is None:
        return []

    fonts_dir = get_bundled_fonts_dir()
    if fonts_dir.exists():
        for font_file in sorted(fonts_dir.glob("*.ttf")) + sorted(fonts_dir.glob("*.otf")):
            fid = QFontDatabase.addApplicationFont(str(font_file))
            if fid >= 0:
                _LOADED_FONT_FILES.append(font_file.name)

    QFont.insertSubstitutions("Segoe UI", ["Microsoft YaHei", "Microsoft YaHei UI"])
    QFont.insertSubstitutions("JetBrains Mono", ["Consolas", "Microsoft YaHei"])
    _BUNDLED_FONTS_LOADED = True
    _UI_FONT_CACHE = ""
    return list(_LOADED_FONT_FILES)


def get_ui_font_families() -> List[str]:
    """采用与 VS Code Windows 版一致的原生清晰 UI 字体栈（Segoe UI + Microsoft YaHei）。"""
    load_bundled_fonts()
    return ["Segoe UI", "Microsoft YaHei", "Microsoft YaHei UI"]


def get_mono_font_families() -> List[str]:
    """返回等宽字体优先级栈（离线内嵌 JetBrains Mono + Consolas）。"""
    load_bundled_fonts()
    return ["JetBrains Mono", "Cascadia Mono", "Consolas"]


def pick_best_ui_font() -> str:
    """返回 VS Code Windows 风格主 UI 字体。"""
    return "Segoe UI"


# ---------- 10 套经典高颜值终端配色 ----------

TERMINAL_THEMES: Dict[str, Dict[str, str]] = {
    "night": {
        "label": "曜石炭黑",
        "bg": "#0A0B0F",
        "fg": "#E6E9F0",
        "cursor": "#34D399",
        "selection": "#264B6B",
        "black": "#1D2029",
        "red": "#F87171",
        "green": "#34D399",
        "yellow": "#FBBF24",
        "blue": "#60A5FA",
        "magenta": "#C084FC",
        "cyan": "#2DD4BF",
        "white": "#C7CDD9",
        "bright_black": "#6B7280",
        "bright_red": "#FCA5A5",
        "bright_green": "#6EE7B7",
        "bright_yellow": "#FDE047",
        "bright_blue": "#93C5FD",
        "bright_magenta": "#D8B4FE",
        "bright_cyan": "#5EEAD4",
        "bright_white": "#F9FAFB",
    },
    "tokyo_night": {
        "label": "东京之夜 (Tokyo Night)",
        "bg": "#1A1B26",
        "fg": "#C0CAF5",
        "cursor": "#7AA2F7",
        "selection": "#33467C",
        "black": "#15161E",
        "red": "#F7768E",
        "green": "#9ECE6A",
        "yellow": "#E0AF68",
        "blue": "#7AA2F7",
        "magenta": "#BB9AF7",
        "cyan": "#7DCFFF",
        "white": "#A9B1D6",
        "bright_black": "#565F89",
        "bright_red": "#FF899D",
        "bright_green": "#B9F27C",
        "bright_yellow": "#FF9E64",
        "bright_blue": "#8DB6FF",
        "bright_magenta": "#C7A9FF",
        "bright_cyan": "#A4DAFF",
        "bright_white": "#C0CAF5",
    },
    "dracula": {
        "label": "德古拉紫 (Dracula)",
        "bg": "#282A36",
        "fg": "#F8F8F2",
        "cursor": "#BD93F9",
        "selection": "#44475A",
        "black": "#21222C",
        "red": "#FF5555",
        "green": "#50FA7B",
        "yellow": "#F1FA8C",
        "blue": "#BD93F9",
        "magenta": "#FF79C6",
        "cyan": "#8BE9FD",
        "white": "#F8F8F2",
        "bright_black": "#6272A4",
        "bright_red": "#FF6E6E",
        "bright_green": "#69FF94",
        "bright_yellow": "#FFFFA5",
        "bright_blue": "#D6ACFF",
        "bright_magenta": "#FF92DF",
        "bright_cyan": "#A4FFFF",
        "bright_white": "#FFFFFF",
    },
    "catppuccin": {
        "label": "猫布奇诺 (Catppuccin)",
        "bg": "#1E1E2E",
        "fg": "#CDD6F4",
        "cursor": "#F5E0DC",
        "selection": "#45475A",
        "black": "#45475A",
        "red": "#F38BA8",
        "green": "#A6E3A1",
        "yellow": "#F9E2AF",
        "blue": "#89B4FA",
        "magenta": "#F5C2E7",
        "cyan": "#94E2D5",
        "white": "#BAC2DE",
        "bright_black": "#585B70",
        "bright_red": "#F38BA8",
        "bright_green": "#A6E3A1",
        "bright_yellow": "#F9E2AF",
        "bright_blue": "#89B4FA",
        "bright_magenta": "#F5C2E7",
        "bright_cyan": "#94E2D5",
        "bright_white": "#A6ADC8",
    },
    "nord": {
        "label": "北极霜蓝 (Nord)",
        "bg": "#2E3440",
        "fg": "#D8DEE9",
        "cursor": "#88C0D0",
        "selection": "#434C5E",
        "black": "#3B4252",
        "red": "#BF616A",
        "green": "#A3BE8C",
        "yellow": "#EBCB8B",
        "blue": "#81A1C1",
        "magenta": "#B48EAD",
        "cyan": "#88C0D0",
        "white": "#E5E9F0",
        "bright_black": "#4C566A",
        "bright_red": "#D08770",
        "bright_green": "#A3BE8C",
        "bright_yellow": "#EBCB8B",
        "bright_blue": "#81A1C1",
        "bright_magenta": "#B48EAD",
        "bright_cyan": "#8FBCBB",
        "bright_white": "#ECEFF4",
    },
    "one_dark": {
        "label": "One Dark",
        "bg": "#21252B",
        "fg": "#ABB2BF",
        "cursor": "#528BFF",
        "selection": "#3E4451",
        "black": "#282C34",
        "red": "#E06C75",
        "green": "#98C379",
        "yellow": "#E5C07B",
        "blue": "#61AFEF",
        "magenta": "#C678DD",
        "cyan": "#56B6C2",
        "white": "#ABB2BF",
        "bright_black": "#5C6370",
        "bright_red": "#E06C75",
        "bright_green": "#98C379",
        "bright_yellow": "#E5C07B",
        "bright_blue": "#61AFEF",
        "bright_magenta": "#C678DD",
        "bright_cyan": "#56B6C2",
        "bright_white": "#FFFFFF",
    },
    "monokai": {
        "label": "Monokai 经典",
        "bg": "#272822",
        "fg": "#F8F8F2",
        "cursor": "#F8F8F0",
        "selection": "#49483E",
        "black": "#272822",
        "red": "#F92672",
        "green": "#A6E22E",
        "yellow": "#F4BF75",
        "blue": "#66D9EF",
        "magenta": "#AE81FF",
        "cyan": "#A1EFE4",
        "white": "#F8F8F2",
        "bright_black": "#75715E",
        "bright_red": "#F92672",
        "bright_green": "#A6E22E",
        "bright_yellow": "#F4BF75",
        "bright_blue": "#66D9EF",
        "bright_magenta": "#AE81FF",
        "bright_cyan": "#A1EFE4",
        "bright_white": "#F9F8F5",
    },
    "forest": {
        "label": "护眼松绿",
        "bg": "#101916",
        "fg": "#DCECE4",
        "cursor": "#34D399",
        "selection": "#1D4D3B",
        "black": "#162620",
        "red": "#F87171",
        "green": "#4ADE80",
        "yellow": "#FACC15",
        "blue": "#60A5FA",
        "magenta": "#C084FC",
        "cyan": "#2DD4BF",
        "white": "#CBD5E1",
        "bright_black": "#64748B",
        "bright_red": "#FCA5A5",
        "bright_green": "#86EFAC",
        "bright_yellow": "#FDE047",
        "bright_blue": "#93C5FD",
        "bright_magenta": "#D8B4FE",
        "bright_cyan": "#5EEAD4",
        "bright_white": "#F8FAFC",
    },
    "warm": {
        "label": "柔白纸张",
        "bg": "#FAF8F3",
        "fg": "#2B2D33",
        "cursor": "#059669",
        "selection": "#BFDBFE",
        "black": "#2B2D33",
        "red": "#DC2626",
        "green": "#15803D",
        "yellow": "#B45309",
        "blue": "#1D4ED8",
        "magenta": "#7E22CE",
        "cyan": "#0E7490",
        "white": "#6B7280",
        "bright_black": "#52525B",
        "bright_red": "#EF4444",
        "bright_green": "#16A34A",
        "bright_yellow": "#D97706",
        "bright_blue": "#2563EB",
        "bright_magenta": "#9333EA",
        "bright_cyan": "#0891B2",
        "bright_white": "#111827",
    },
    "light_clean": {
        "label": "浅灰清风",
        "bg": "#FFFFFF",
        "fg": "#1F2937",
        "cursor": "#2563EB",
        "selection": "#DBEAFE",
        "black": "#111827",
        "red": "#DC2626",
        "green": "#059669",
        "yellow": "#D97706",
        "blue": "#2563EB",
        "magenta": "#7C3AED",
        "cyan": "#0891B2",
        "white": "#6B7280",
        "bright_black": "#4B5563",
        "bright_red": "#EF4444",
        "bright_green": "#10B981",
        "bright_yellow": "#F59E0B",
        "bright_blue": "#3B82F6",
        "bright_magenta": "#8B5CF6",
        "bright_cyan": "#06B6D4",
        "bright_white": "#111827",
    },
}


# ---------- 3 套旗舰主推皮肤（深空黑曜 / 钛金纯白 / 午夜琥珀）+ 3 套拓展皮肤 ----------

UI_THEMES: Dict[str, Dict[str, str]] = {
    "dark": {
        "label": "深空黑曜 (Linear × Termius)",
        "is_dark": "1",
        "bg": "#0F1117",
        "chrome": "#0C0E14",
        "sidebar": "#12151D",
        "surface": "#151923",
        "surface_2": "#1C2230",
        "card": "#161A23",
        "card_hover": "#1B202C",
        "input_bg": "#0D1016",
        "border": "rgba(255, 255, 255, 0.08)",
        "border_strong": "rgba(255, 255, 255, 0.15)",
        "text": "#CCCCCC",
        "text_strong": "#FFFFFF",
        "muted": "#9D9D9D",
        "subtle": "#808080",
        "sep": "rgba(255, 255, 255, 0.24)",
        "badge_bg": "rgba(255, 255, 255, 0.07)",
        "badge_border": "rgba(255, 255, 255, 0.12)",
        "badge_val": "#FFFFFF",
        "badge_unit": "#9D9D9D",
        "accent": "#6366F1",
        "accent_hover": "#818CF8",
        "accent_soft": "rgba(99, 102, 241, 0.18)",
        "accent_border": "rgba(99, 102, 241, 0.44)",
        "accent_text": "#C7D2FE",
        "cta_bg": "#E8ECF2",
        "cta_fg": "#0F1117",
        "cta_hover": "#FFFFFF",
        "cta_pressed": "#D1D5DB",
        "online": "#34D399",
        "online_soft": "rgba(52, 211, 153, 0.15)",
        "btn_bg": "#181D29",
        "btn_hover": "#212838",
        "btn_pressed": "#131720",
        "icon_color": "#9AA4B6",
        "icon_active": "#F0F2F7",
        "arrow_color": "#9AA4B6",
    },
    "light": {
        "label": "钛金纯白 (Vercel × macOS)",
        "is_dark": "0",
        "bg": "#FFFFFF",
        "chrome": "#F3F5F8",
        "sidebar": "#F7F8FA",
        "surface": "#FFFFFF",
        "surface_2": "#EEF1F6",
        "card": "#FFFFFF",
        "card_hover": "#F9FAFC",
        "input_bg": "#FFFFFF",
        "border": "#E2E6EE",
        "border_strong": "#CBD2DF",
        "text": "#263244",
        "text_strong": "#0F172A",
        "muted": "#526075",
        "subtle": "#7B879B",
        "sep": "rgba(15, 23, 42, 0.24)",
        "badge_bg": "rgba(15, 23, 42, 0.045)",
        "badge_border": "rgba(15, 23, 42, 0.12)",
        "badge_val": "#0F172A",
        "badge_unit": "#526075",
        "accent": "#1E293B",
        "accent_hover": "#334155",
        "accent_soft": "rgba(15, 23, 42, 0.08)",
        "accent_border": "rgba(15, 23, 42, 0.20)",
        "accent_text": "#0F172A",
        "cta_bg": "#111318",
        "cta_fg": "#FFFFFF",
        "cta_hover": "#272B36",
        "cta_pressed": "#000000",
        "online": "#10B981",
        "online_soft": "rgba(16, 185, 129, 0.13)",
        "btn_bg": "#FFFFFF",
        "btn_hover": "#F1F3F6",
        "btn_pressed": "#E2E6EE",
        "icon_color": "#526075",
        "icon_active": "#0F172A",
        "arrow_color": "#475569",
    },
    "amber": {
        "label": "午夜琥珀 (Warp × 暗金极客)",
        "is_dark": "1",
        "bg": "#0E0C09",
        "chrome": "#090806",
        "sidebar": "#14110D",
        "surface": "#1A1611",
        "surface_2": "#241E17",
        "card": "#17140F",
        "card_hover": "#201B14",
        "input_bg": "#0F0D0A",
        "border": "rgba(245, 185, 95, 0.12)",
        "border_strong": "rgba(245, 185, 95, 0.22)",
        "text": "#EAE2D5",
        "text_strong": "#FAF6EE",
        "muted": "#B0A594",
        "subtle": "#847968",
        "sep": "rgba(245, 200, 130, 0.28)",
        "badge_bg": "rgba(245, 158, 11, 0.10)",
        "badge_border": "rgba(245, 158, 11, 0.24)",
        "badge_val": "#FDE68A",
        "badge_unit": "#C2B59E",
        "accent": "#F59E0B",
        "accent_hover": "#FBBF24",
        "accent_soft": "rgba(245, 158, 11, 0.18)",
        "accent_border": "rgba(245, 158, 11, 0.42)",
        "accent_text": "#FCD34D",
        "cta_bg": "#F59E0B",
        "cta_fg": "#120E07",
        "cta_hover": "#FBBF24",
        "cta_pressed": "#D97706",
        "online": "#34D399",
        "online_soft": "rgba(52, 211, 153, 0.16)",
        "btn_bg": "#1D1812",
        "btn_hover": "#282118",
        "btn_pressed": "#15120E",
        "icon_color": "#B0A594",
        "icon_active": "#FAF6EE",
        "arrow_color": "#B0A594",
    },
    "midnight": {
        "label": "深海靛蓝",
        "is_dark": "1",
        "bg": "#070B14",
        "chrome": "#04070E",
        "sidebar": "#0A101D",
        "surface": "#0E1626",
        "surface_2": "#141F35",
        "card": "#0D1422",
        "card_hover": "#131D31",
        "input_bg": "#060912",
        "border": "rgba(148, 163, 184, 0.12)",
        "border_strong": "rgba(148, 163, 184, 0.20)",
        "text": "rgba(226, 232, 240, 0.80)",
        "text_strong": "rgba(248, 250, 252, 0.92)",
        "muted": "rgba(148, 163, 184, 0.65)",
        "subtle": "rgba(148, 163, 184, 0.40)",
        "sep": "rgba(148, 163, 184, 0.22)",
        "badge_bg": "rgba(148, 163, 184, 0.08)",
        "badge_border": "rgba(148, 163, 184, 0.14)",
        "badge_val": "rgba(248, 250, 252, 0.88)",
        "badge_unit": "rgba(148, 163, 184, 0.60)",
        "accent": "#3B82F6",
        "accent_hover": "#60A5FA",
        "accent_soft": "rgba(59, 130, 246, 0.16)",
        "accent_border": "rgba(59, 130, 246, 0.40)",
        "accent_text": "#93C5FD",
        "cta_bg": "#3B82F6",
        "cta_fg": "#FFFFFF",
        "cta_hover": "#60A5FA",
        "cta_pressed": "#2563EB",
        "online": "#34D399",
        "online_soft": "rgba(52, 211, 153, 0.14)",
        "btn_bg": "#111A2C",
        "btn_hover": "#192640",
        "btn_pressed": "#0C1320",
        "icon_color": "#8CA0C0",
        "icon_active": "#F1F5F9",
        "arrow_color": "#8CA0C0",
    },
    "purple": {
        "label": "暗夜紫曜",
        "is_dark": "1",
        "bg": "#0B0A14",
        "chrome": "#07060D",
        "sidebar": "#100E1C",
        "surface": "#141224",
        "surface_2": "#1D1932",
        "card": "#131122",
        "card_hover": "#1A172E",
        "input_bg": "#080710",
        "border": "rgba(196, 181, 253, 0.10)",
        "border_strong": "rgba(196, 181, 253, 0.18)",
        "text": "rgba(237, 233, 254, 0.80)",
        "text_strong": "rgba(250, 245, 255, 0.92)",
        "muted": "rgba(196, 181, 253, 0.52)",
        "subtle": "rgba(196, 181, 253, 0.34)",
        "sep": "rgba(196, 181, 253, 0.22)",
        "badge_bg": "rgba(196, 181, 253, 0.07)",
        "badge_border": "rgba(196, 181, 253, 0.12)",
        "badge_val": "rgba(250, 245, 255, 0.88)",
        "badge_unit": "rgba(196, 181, 253, 0.50)",
        "accent": "#8B5CF6",
        "accent_hover": "#A78BFA",
        "accent_soft": "rgba(139, 92, 246, 0.18)",
        "accent_border": "rgba(139, 92, 246, 0.42)",
        "accent_text": "#C4B5FD",
        "cta_bg": "#8B5CF6",
        "cta_fg": "#FFFFFF",
        "cta_hover": "#A78BFA",
        "cta_pressed": "#7C3AED",
        "online": "#34D399",
        "online_soft": "rgba(52, 211, 153, 0.14)",
        "btn_bg": "#18152B",
        "btn_hover": "#221E3C",
        "btn_pressed": "#121020",
        "icon_color": "#9E94BF",
        "icon_active": "#F5F3FF",
        "arrow_color": "#9E94BF",
    },
    "emerald": {
        "label": "石墨松绿",
        "is_dark": "1",
        "bg": "#090F0D",
        "chrome": "#060A09",
        "sidebar": "#0D1512",
        "surface": "#111C18",
        "surface_2": "#182722",
        "card": "#101A16",
        "card_hover": "#16241F",
        "input_bg": "#070C0A",
        "border": "rgba(167, 243, 208, 0.09)",
        "border_strong": "rgba(167, 243, 208, 0.16)",
        "text": "rgba(220, 238, 229, 0.80)",
        "text_strong": "rgba(240, 253, 244, 0.92)",
        "muted": "rgba(167, 243, 208, 0.48)",
        "subtle": "rgba(167, 243, 208, 0.30)",
        "sep": "rgba(167, 243, 208, 0.20)",
        "badge_bg": "rgba(167, 243, 208, 0.06)",
        "badge_border": "rgba(167, 243, 208, 0.11)",
        "badge_val": "rgba(240, 253, 244, 0.88)",
        "badge_unit": "rgba(167, 243, 208, 0.46)",
        "accent": "#10B981",
        "accent_hover": "#34D399",
        "accent_soft": "rgba(16, 185, 129, 0.16)",
        "accent_border": "rgba(16, 185, 129, 0.40)",
        "accent_text": "#6EE7B7",
        "cta_bg": "#10B981",
        "cta_fg": "#05140E",
        "cta_hover": "#34D399",
        "cta_pressed": "#059669",
        "online": "#34D399",
        "online_soft": "rgba(52, 211, 153, 0.16)",
        "btn_bg": "#13201B",
        "btn_hover": "#1B2E27",
        "btn_pressed": "#0E1814",
        "icon_color": "#82A396",
        "icon_active": "#ECFDF5",
        "arrow_color": "#82A396",
    },
}


def get_theme_tokens(theme_name: str = "dark") -> Dict[str, str]:
    """返回指定皮肤的色彩令牌（兼容旧配置键名）。"""
    if theme_name == "warm_light":
        theme_name = "light"
    return UI_THEMES.get(theme_name, UI_THEMES["dark"])


# ---------- 矢量细线条下拉箭头与勾选图标（缓存至临时目录） ----------

_ICON_DIR = Path(tempfile.gettempdir()) / "nshell_ui_icons_v3"
_ICON_CACHE: Dict[Tuple[str, str], str] = {}


def _ensure_control_icon(kind: str, color_hex: str) -> str:
    key = (kind, color_hex)
    cached = _ICON_CACHE.get(key)
    if cached and Path(cached).exists():
        return cached

    _ICON_DIR.mkdir(parents=True, exist_ok=True)
    safe = color_hex.replace("#", "")
    path = _ICON_DIR / f"{kind}_{safe}.png"

    img = QImage(24, 24, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color_hex), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    if kind == "chevron_down":
        p.drawLine(QPointF(6.5, 9.5), QPointF(12.0, 15.0))
        p.drawLine(QPointF(12.0, 15.0), QPointF(17.5, 9.5))
    elif kind == "chevron_up":
        p.drawLine(QPointF(6.5, 14.5), QPointF(12.0, 9.0))
        p.drawLine(QPointF(12.0, 9.0), QPointF(17.5, 14.5))
    elif kind == "check":
        p.drawLine(QPointF(5.5, 12.2), QPointF(10.0, 16.8))
        p.drawLine(QPointF(10.0, 16.8), QPointF(18.5, 7.5))

    p.end()
    img.save(str(path), "PNG")
    url_path = path.as_posix()
    _ICON_CACHE[key] = url_path
    return url_path


def get_stylesheet(theme_name: str = "dark") -> str:
    t = get_theme_tokens(theme_name)
    is_dark = t["is_dark"] == "1"
    load_bundled_fonts()
    ui_stack = '"Segoe UI", "Microsoft YaHei", "Microsoft YaHei UI", sans-serif'
    mono_stack = '"JetBrains Mono", "Cascadia Mono", "Consolas", monospace'
    bs = t["border_strong"]

    down_icon = _ensure_control_icon("chevron_down", t["arrow_color"])
    up_icon = _ensure_control_icon("chevron_up", t["arrow_color"])
    check_icon = _ensure_control_icon("check", "#FFFFFF")

    danger_bg = "rgba(239, 68, 68, 0.14)" if is_dark else "rgba(220, 38, 38, 0.08)"
    danger_fg = "#FCA5A5" if is_dark else "#DC2626"
    danger_border = "rgba(239, 68, 68, 0.36)" if is_dark else "rgba(220, 38, 38, 0.28)"

    warn_bg = "rgba(245, 158, 11, 0.13)" if is_dark else "rgba(217, 119, 6, 0.09)"
    warn_fg = "#FCD34D" if is_dark else "#B45309"

    online_fg = t["online"] if is_dark else "#059669"

    row_sep = "rgba(255, 255, 255, 0.04)" if is_dark else "rgba(15, 23, 42, 0.06)"
    row_hover = "rgba(255, 255, 255, 0.045)" if is_dark else "rgba(15, 23, 42, 0.035)"
    scroll_handle = "rgba(255, 255, 255, 0.14)" if is_dark else "rgba(15, 23, 42, 0.16)"
    scroll_hover = "rgba(255, 255, 255, 0.26)" if is_dark else "rgba(15, 23, 42, 0.30)"

    return f"""
QWidget {{
    font-family: {ui_stack};
    font-size: 13px;
    font-weight: 400;
    color: {t["text"]};
}}
QMainWindow, QDialog {{
    background-color: {t["bg"]};
}}
QFrame#WindowShell {{
    background-color: {t["bg"]};
    border: 1px solid {bs};
}}

/* 1. 一体化 40px 无边框顶栏 */
QFrame#TopTabStrip {{
    background-color: {t["chrome"]};
    border-bottom: 1px solid {t["border"]};
}}
QPushButton#BrandBtn {{
    background-color: transparent;
    border: none;
    border-radius: 6px;
    color: {t["text_strong"]};
    padding: 3px 8px;
    font-size: 13px;
}}
QPushButton#BrandBtn:hover {{
    background-color: {t["surface_2"]};
}}
QFrame#BarDivider {{
    background-color: {t["border"]};
    min-width: 1px;
    max-width: 1px;
    margin-top: 10px;
    margin-bottom: 10px;
}}
QPushButton#CmdTrigger {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    color: {t["muted"]};
    padding: 0px 10px;
    font-size: 12px;
    min-height: 26px;
    max-height: 26px;
    text-align: left;
}}
QPushButton#CmdTrigger:hover {{
    border-color: {bs};
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}

/* 极简线性矢量图标按钮 & 窗口控制键 */
QPushButton#IconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}}
QPushButton#IconBtn:hover {{
    background-color: {t["surface_2"]};
}}
QPushButton#IconBtn[active="true"] {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent_border"]};
}}
QPushButton#IconBtnSm {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 0px;
    min-width: 24px;
    max-width: 24px;
    min-height: 24px;
    max-height: 24px;
}}
QPushButton#IconBtnSm:hover {{
    background-color: {t["surface_2"]};
}}
QPushButton#WinCtrlBtn {{
    background-color: transparent;
    border: none;
    border-radius: 5px;
    padding: 0px;
    min-width: 30px;
    max-width: 30px;
    min-height: 26px;
    max-height: 26px;
}}
QPushButton#WinCtrlBtn:hover {{
    background-color: {t["surface_2"]};
}}
QPushButton#WinCloseBtn {{
    background-color: transparent;
    border: none;
    border-radius: 5px;
    padding: 0px;
    min-width: 30px;
    max-width: 30px;
    min-height: 26px;
    max-height: 26px;
}}
QPushButton#WinCloseBtn:hover {{
    background-color: #DC2626;
}}

/* 胶囊式轻量顶栏标签页（与 40px 标题栏融为一体） */
QTabBar {{
    background-color: transparent;
}}
QTabBar::tab {{
    background-color: transparent;
    color: {t["muted"]};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0px 12px;
    margin: 6px 2px;
    height: 28px;
    min-width: 68px;
    max-width: 205px;
    font-size: 12px;
}}
QTabBar::tab:selected {{
    background-color: {t["surface"]};
    color: {t["text_strong"]};
    border: 1px solid {t["border"]};
}}
QTabBar::tab:hover:!selected {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QPushButton#TabCloseBtn {{
    background-color: transparent;
    border: none;
    color: {t["muted"]};
    border-radius: 4px;
    padding: 0px;
    font-size: 12px;
    min-height: 16px;
}}
QPushButton#TabCloseBtn:hover {{
    background-color: {danger_bg};
    color: {danger_fg};
}}

/* 2. 主机控制台左侧分组栏 + 精细卡片 */
QWidget#HostsHomePage, QWidget#HostsScrollContent {{
    background-color: {t["bg"]};
}}
QFrame#HostVaultSidebar {{
    background-color: {t["sidebar"]};
    border-right: 1px solid {t["border"]};
}}
QPushButton#VaultNavBtn {{
    background-color: transparent;
    border: none;
    border-radius: 6px;
    color: {t["muted"]};
    padding: 5px 10px;
    text-align: left;
    font-size: 13px;
}}
QPushButton#VaultNavBtn:hover {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QPushButton#VaultNavBtn[active="true"] {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QFrame#ViewToggleGroup {{
    background-color: {t["surface"]};
    border: 1px solid {bs};
    border-radius: 7px;
}}
QPushButton#ViewToggleBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 0px;
    min-width: 26px;
    max-width: 26px;
    min-height: 24px;
    max-height: 24px;
}}
QPushButton#ViewToggleBtn:hover {{
    background-color: {t["surface_2"]};
}}
QPushButton#ViewToggleBtn[active="true"] {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent_border"]};
}}
QFrame#HostCard {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}
QFrame#HostCard:hover {{
    background-color: {t["card_hover"]};
    border: 1px solid {bs};
}}
QFrame#HostCardDivider {{
    background-color: {t["border"]};
    min-height: 1px;
    max-height: 1px;
}}
QFrame#StatusCountBadge {{
    background-color: {t["badge_bg"]};
    border: 1px solid {t["badge_border"]};
    border-radius: 11px;
}}
QLabel#BadgeValue {{
    color: {t["badge_val"]};
    font-family: {mono_stack};
    font-size: 12px;
    font-weight: 500;
}}
QLabel#BadgeUnit {{
    color: {t["badge_unit"]};
    font-size: 12px;
}}

/* 3. 侧边抽屉 & 右侧滑出式新建主机面板 */
QFrame#SideDrawer {{
    background-color: {t["sidebar"]};
    border-right: 1px solid {t["border"]};
}}
QFrame#RightDrawer {{
    background-color: {t["sidebar"]};
    border-left: 1px solid {t["border"]};
}}
QFrame#SlideDrawer {{
    background-color: {t["surface"]};
    border-left: 1px solid {bs};
}}
QFrame#SlideDrawerHeader {{
    background-color: {t["surface"]};
    border-bottom: 1px solid {t["border"]};
}}
QFrame#SlideDrawerFooter {{
    background-color: {t["sidebar"]};
    border-top: 1px solid {t["border"]};
}}
QFrame#DrawerHeader {{
    background-color: {t["sidebar"]};
    border-bottom: 1px solid {t["border"]};
}}
QFrame#DrawerFooter {{
    background-color: {t["sidebar"]};
    border-top: 1px solid {t["border"]};
}}
QFrame#DrawerSubBar {{
    background-color: {t["sidebar"]};
    border-bottom: 1px solid {t["border"]};
}}
QWidget#DrawerScrollContent {{
    background-color: {t["sidebar"]};
}}

/* 4. 终端 36px 呼吸感顶栏 & 搜索条 */
QFrame#SessionMiniBar {{
    background-color: {t["surface"]};
    border-bottom: 1px solid {t["border"]};
}}
QFrame#TerminalSearchBar {{
    background-color: {t["sidebar"]};
    border-bottom: 1px solid {t["border"]};
}}
QLabel#HealthMetricLabel {{
    color: {t["muted"]};
    font-family: {mono_stack};
    font-size: 12px;
}}
QLabel#HealthMetricVal {{
    color: {t["text"]};
    font-family: {mono_stack};
    font-size: 12px;
}}
QLabel#HealthPill {{
    background-color: {t["badge_bg"]};
    color: {t["text"]};
    border: 1px solid {t["badge_border"]};
    border-radius: 5px;
    padding: 1px 6px;
    font-family: {mono_stack};
    font-size: 12px;
}}
QLabel#HealthPillWarn {{
    background-color: {warn_bg};
    color: {warn_fg};
    border: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 5px;
    padding: 1px 6px;
    font-family: {mono_stack};
    font-size: 12px;
}}
QLabel#HealthPillDanger {{
    background-color: {danger_bg};
    color: {danger_fg};
    border: 1px solid {danger_border};
    border-radius: 5px;
    padding: 1px 6px;
    font-family: {mono_stack};
    font-size: 12px;
}}
QPushButton#BreadcrumbBtn {{
    background-color: transparent;
    border: none;
    border-radius: 4px;
    color: {t["muted"]};
    padding: 2px 4px;
    font-size: 12px;
}}
QPushButton#BreadcrumbBtn:hover {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QPushButton#BreadcrumbCurrent {{
    background-color: transparent;
    border: none;
    border-radius: 4px;
    color: {t["text_strong"]};
    padding: 2px 4px;
    font-size: 12px;
}}
QPushButton#BreadcrumbCurrent:hover {{
    background-color: {t["surface_2"]};
}}

/* 5. 底部传输条与极细状态栏 */
QFrame#TransferStrip {{
    background-color: {t["sidebar"]};
    border-top: 1px solid {t["border"]};
}}
QWidget#TransferScrollContent {{
    background-color: {t["sidebar"]};
}}
QFrame#TransferCard {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
}}
QFrame#TransferCard:hover {{
    border-color: {bs};
}}
QStatusBar {{
    background-color: {t["chrome"]};
    color: {t["muted"]};
    border-top: 1px solid {t["border"]};
    font-size: 12px;
}}
QStatusBar::item {{
    border: none;
}}

/* 6. 表单卡片、指令卡片与弹窗容器 */
QFrame#HeroBanner, QFrame#FormCard {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}
QFrame#SnippetCard {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
}}
QFrame#SnippetCard:hover {{
    background-color: {t["card_hover"]};
    border-color: {bs};
}}
QFrame#EmptyStateCard {{
    background-color: {t["card"]};
    border: 1px dashed {bs};
    border-radius: 10px;
}}
QFrame#BroadcastBanner, QFrame#ReconnectBanner {{
    background-color: {warn_bg};
    border-bottom: 1px solid {t["border"]};
}}
QFrame#DangerBanner {{
    background-color: {danger_bg};
    border: 1px solid {danger_border};
    border-radius: 8px;
}}
QFrame#PaletteCard {{
    background-color: {t["surface"]};
    border: 1px solid {bs};
    border-radius: 12px;
}}

/* 7. 参考 VS Code Windows 清晰文字字阶（Segoe UI + 微软雅黑 400 常规字重，ClearType 零锯齿） */
QLabel#PageTitle {{
    font-size: 18px;
    font-weight: 400;
    color: {t["text_strong"]};
}}
QLabel#AppTitle {{
    font-size: 15px;
    font-weight: 400;
    color: {t["text_strong"]};
}}
QLabel#DrawerTitle {{
    font-size: 14px;
    font-weight: 400;
    color: {t["text_strong"]};
}}
QLabel#SectionTitle {{
    font-size: 13px;
    font-weight: 400;
    color: {t["text_strong"]};
}}
QLabel#GroupTitle {{
    font-size: 12px;
    font-weight: 400;
    color: {t["subtle"]};
}}
QLabel#CardTitle {{
    font-size: 14px;
    font-weight: 400;
    color: {t["text_strong"]};
}}
QLabel#CardTitleMono {{
    font-family: {mono_stack};
    font-size: 14px;
    font-weight: 400;
    color: {t["text_strong"]};
}}
QLabel#MutedText {{
    color: {t["muted"]};
    font-size: 12px;
}}
QLabel#SepDot {{
    color: {t["sep"]};
    font-size: 12px;
}}
QLabel#MonoMuted {{
    color: {t["muted"]};
    font-family: {mono_stack};
    font-size: 12px;
}}
QLabel#MonoStrong {{
    color: {t["text_strong"]};
    font-family: {mono_stack};
    font-size: 13px;
    font-weight: 400;
}}
QLabel#TagPill {{
    background-color: {t["badge_bg"]};
    color: {t["badge_unit"]};
    border: 1px solid {t["badge_border"]};
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 12px;
}}
QLabel#AccentPill {{
    background-color: {t["accent_soft"]};
    color: {t["accent_text"]};
    border: 1px solid {t["accent_border"]};
    border-radius: 5px;
    padding: 1px 6px;
    font-size: 12px;
}}
QLabel#OnlinePill {{
    background-color: {t["online_soft"]};
    color: {online_fg};
    border: 1px solid rgba(52, 211, 153, 0.30);
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 12px;
}}
QLabel#DangerPill {{
    background-color: {danger_bg};
    color: {danger_fg};
    border: 1px solid {danger_border};
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 12px;
}}
QLabel#StatusOnline {{
    color: {online_fg};
    font-size: 12px;
}}
QLabel#StatusConnecting {{
    color: {warn_fg};
    font-size: 12px;
}}
QLabel#StatusOffline {{
    color: {danger_fg};
    font-size: 12px;
}}

/* 8. 克制紧凑按钮系统（纤细比例 + 精致轻色微胶囊，告别肥大刺眼白块） */
QPushButton {{
    background-color: {t["btn_bg"]};
    color: {t["text"]};
    border: 1px solid {bs};
    border-radius: 6px;
    padding: 4px 12px;
    min-height: 20px;
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: {t["btn_hover"]};
    color: {t["text_strong"]};
}}
QPushButton:pressed {{
    background-color: {t["btn_pressed"]};
    color: {t["text_strong"]};
}}
QPushButton:disabled {{
    background-color: transparent;
    color: {t["subtle"]};
    border-color: {t["border"]};
}}
QPushButton::menu-indicator {{
    image: none;
    width: 0px;
}}
QPushButton#PrimaryButton {{
    background-color: {t["cta_bg"]};
    color: {t["cta_fg"]};
    border: 1px solid {t["cta_bg"]};
    border-radius: 6px;
    padding: 4px 14px;
    min-height: 20px;
    font-size: 13px;
}}
QPushButton#PrimaryButton:hover {{
    background-color: {t["cta_hover"]};
    border-color: {t["cta_hover"]};
    color: {t["cta_fg"]};
}}
QPushButton#PrimaryButton:pressed {{
    background-color: {t["cta_pressed"]};
    border-color: {t["cta_pressed"]};
    color: {t["cta_fg"]};
}}
QPushButton#DangerButton {{
    background-color: {danger_bg};
    color: {danger_fg};
    border: 1px solid {danger_border};
    border-radius: 6px;
}}
QPushButton#DangerButton:hover {{
    background-color: #DC2626;
    color: #FFFFFF;
    border-color: #DC2626;
}}
QPushButton#GhostButton, QPushButton#MiniAction {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t["muted"]};
    border-radius: 5px;
    padding: 1px 7px;
    font-size: 12px;
    min-height: 18px;
}}
QPushButton#GhostButton:hover, QPushButton#MiniAction:hover {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QWidget#TableActionCell {{
    background-color: transparent;
}}
QPushButton#MiniPrimary, QTableWidget QPushButton#MiniPrimary {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent_border"]};
    color: {t["accent_text"]};
    border-radius: 5px;
    padding: 1px 10px;
    font-size: 12px;
    min-height: 18px;
}}
QPushButton#MiniPrimary:hover, QTableWidget QPushButton#MiniPrimary:hover {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    color: {"#120E07" if theme_name == "amber" else "#FFFFFF"};
}}
QPushButton#MiniDanger {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {danger_fg};
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 12px;
    min-height: 20px;
}}
QPushButton#MiniDanger:hover {{
    background-color: {danger_bg};
    color: {danger_fg};
}}
QPushButton#SegBtn, QPushButton#FilterPill {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t["muted"]};
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    min-height: 20px;
}}
QPushButton#SegBtn:hover, QPushButton#FilterPill:hover {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QPushButton#SegBtn[active="true"], QPushButton#FilterPill[active="true"] {{
    background-color: {t["surface_2"]};
    border: 1px solid {bs};
    color: {t["text_strong"]};
}}
QPushButton#AuthSegBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    color: {t["muted"]};
    padding: 0px 8px;
    font-size: 12px;
    min-height: 24px;
    max-height: 24px;
}}
QPushButton#AuthSegBtn:hover {{
    color: {t["text_strong"]};
}}
QPushButton#AuthSegBtn[active="true"] {{
    background-color: {t["surface_2"]};
    border: 1px solid {bs};
    color: {t["text_strong"]};
}}

/* 9. 输入框、下拉框与步进框（清晰轮廓 + 品牌主色聚焦） */
QLineEdit, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit {{
    background-color: {t["input_bg"]};
    color: {t["text_strong"]};
    border: 1px solid {bs};
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 13px;
    selection-background-color: {t["accent"]};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border-color: {t["accent"]};
}}
QComboBox {{
    padding-right: 26px;
}}
QComboBox QLineEdit {{
    border: none;
    background: transparent;
    padding: 0px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: url("{down_icon}");
    width: 11px;
    height: 11px;
}}
QComboBox QAbstractItemView {{
    background-color: {t["surface"]};
    color: {t["text_strong"]};
    border: 1px solid {bs};
    border-radius: 7px;
    padding: 4px;
    outline: none;
    selection-background-color: {t["surface_2"]};
    selection-color: {t["text_strong"]};
}}
QSpinBox {{
    padding-right: 22px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 20px;
    border: none;
    background: transparent;
}}
QSpinBox::up-button {{
    subcontrol-position: top right;
    margin-top: 2px;
    margin-right: 2px;
}}
QSpinBox::down-button {{
    subcontrol-position: bottom right;
    margin-bottom: 2px;
    margin-right: 2px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: {t["surface_2"]};
}}
QSpinBox::up-arrow {{
    image: url("{up_icon}");
    width: 10px;
    height: 10px;
}}
QSpinBox::down-arrow {{
    image: url("{down_icon}");
    width: 10px;
    height: 10px;
}}

/* 10. 表格、列表、菜单、复选框与细滚动条 */
QTreeWidget, QListWidget {{
    background-color: {t["sidebar"]};
    border: none;
    outline: none;
    gridline-color: transparent;
}}
QTableWidget {{
    background-color: {t["card"]};
    border: none;
    outline: none;
    gridline-color: transparent;
}}
QTreeWidget::item, QTableWidget::item, QListWidget::item {{
    padding: 4px 8px;
    border-bottom: 1px solid {row_sep};
}}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{
    background-color: {t["accent_soft"]};
    color: {t["text_strong"]};
}}
QTreeWidget::item:hover:!selected, QTableWidget::item:hover:!selected, QListWidget::item:hover:!selected {{
    background-color: {row_hover};
}}
QHeaderView::section {{
    background-color: {t["sidebar"]};
    color: {t["muted"]};
    border: none;
    border-bottom: 1px solid {t["border"]};
    padding: 6px 8px;
    font-size: 12px;
}}
QSplitter::handle {{
    background-color: {t["border"]};
}}
QSplitter::handle:hover {{
    background-color: {t["accent"]};
}}
QProgressBar {{
    background-color: {t["surface_2"]};
    border: none;
    border-radius: 3px;
    min-height: 5px;
    max-height: 5px;
}}
QProgressBar::chunk {{
    background-color: {t["accent"]};
    border-radius: 3px;
}}
QMenu {{
    background-color: {t["surface"]};
    color: {t["text_strong"]};
    border: 1px solid {bs};
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 16px;
    border-radius: 5px;
    font-size: 12px;
}}
QMenu::item:selected {{
    background-color: {t["surface_2"]};
    color: {t["text_strong"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["border"]};
    margin: 4px 6px;
}}
QCheckBox {{
    spacing: 7px;
    font-size: 12px;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid {bs};
    background-color: {t["input_bg"]};
}}
QCheckBox::indicator:checked {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    image: url("{check_icon}");
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {scroll_handle};
    min-height: 24px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{
    background: {scroll_hover};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 0 2px;
}}
QScrollBar::handle:horizontal {{
    background: {scroll_handle};
    min-width: 24px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {scroll_hover};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
"""
