"""矢量线性图标、程序图标与主机徽章生成引擎（高分屏 2x 抗锯齿，零外部图片依赖）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

_APP_ICON_CACHE: Optional[QIcon] = None


def create_app_pixmap(size: int = 64) -> QPixmap:
    """绘制现代旗舰应用图标：深靛蓝微光圆角底座 + 简洁终端提示符。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pad = size * 0.06
    rect = QRectF(pad, pad, size - pad * 2, size - pad * 2)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#181C2E"))
    grad.setColorAt(0.5, QColor("#434DA8"))
    grad.setColorAt(1.0, QColor("#5E6AD2"))
    painter.setBrush(grad)
    painter.setPen(QPen(QColor(255, 255, 255, 55), max(1.0, size * 0.025)))
    painter.drawRoundedRect(rect, size * 0.24, size * 0.24)

    pen = QPen(
        QColor("#FFFFFF"),
        max(2.0, size * 0.08),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    path = QPainterPath()
    path.moveTo(size * 0.25, size * 0.34)
    path.lineTo(size * 0.44, size * 0.50)
    path.lineTo(size * 0.25, size * 0.66)
    painter.drawPath(path)

    painter.drawLine(QPointF(size * 0.50, size * 0.66), QPointF(size * 0.72, size * 0.66))
    painter.end()
    return pm


def create_app_icon() -> QIcon:
    global _APP_ICON_CACHE
    if _APP_ICON_CACHE is not None:
        return _APP_ICON_CACHE
    icon = QIcon()
    for sz in (16, 24, 32, 48):
        icon.addPixmap(create_app_pixmap(sz))
    _APP_ICON_CACHE = icon
    return icon


def clear_icon_caches() -> None:
    """主题切换或闲置回收时清理矢量图标缓存，防止长期驻留冗余位图。"""
    create_line_icon.cache_clear()
    create_badge_icon.cache_clear()
    create_monogram_pixmap.cache_clear()


@lru_cache(maxsize=96)
def create_line_icon(kind: str, color: str, size: int = 16) -> QIcon:
    """绘制 Lucide 风格 24x24 精细线性矢量图标（2x 高清离屏渲染，随主题自动变色）。"""
    scale = 2
    px = size * scale
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)

    c = QColor(color)
    pen = QPen(c, 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "hosts":
        p.drawRoundedRect(QRectF(3, 3, 7.5, 7.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(13.5, 3, 7.5, 7.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(3, 13.5, 7.5, 7.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(13.5, 13.5, 7.5, 7.5), 1.6, 1.6)
    elif kind == "server_stack":
        p.drawRoundedRect(QRectF(3, 3.5, 18, 6.8), 1.8, 1.8)
        p.drawRoundedRect(QRectF(3, 13.7, 18, 6.8), 1.8, 1.8)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(6.8, 6.9), 1.1, 1.1)
        p.drawEllipse(QPointF(6.8, 17.1), 1.1, 1.1)
    elif kind == "plus":
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif kind == "search":
        p.drawEllipse(QRectF(3.5, 3.5, 13, 13))
        p.drawLine(QPointF(15, 15), QPointF(20.5, 20.5))
    elif kind == "snippets":
        path = QPainterPath()
        path.moveTo(4.5, 7)
        path.lineTo(10, 12)
        path.lineTo(4.5, 17)
        p.drawPath(path)
        p.drawLine(QPointF(12, 18), QPointF(19.5, 18))
    elif kind == "broadcast":
        p.drawEllipse(QPointF(12, 12), 2.1, 2.1)
        p.drawArc(QRectF(6.5, 6.5, 11, 11), 35 * 16, 110 * 16)
        p.drawArc(QRectF(6.5, 6.5, 11, 11), 215 * 16, 110 * 16)
        p.drawArc(QRectF(3, 3, 18, 18), 40 * 16, 100 * 16)
        p.drawArc(QRectF(3, 3, 18, 18), 220 * 16, 100 * 16)
    elif kind == "batch":
        p.drawRoundedRect(QRectF(2.5, 4, 19, 6), 1.5, 1.5)
        p.drawRoundedRect(QRectF(2.5, 14, 19, 6), 1.5, 1.5)
        p.drawLine(QPointF(6.5, 7), QPointF(6.6, 7))
        p.drawLine(QPointF(6.5, 17), QPointF(6.6, 17))
        p.drawLine(QPointF(11, 7), QPointF(17.5, 7))
        p.drawLine(QPointF(11, 17), QPointF(17.5, 17))
    elif kind == "transfer" or kind == "upload":
        p.drawLine(QPointF(12, 4), QPointF(12, 15.5))
        path = QPainterPath()
        path.moveTo(7.5, 8.5)
        path.lineTo(12, 4)
        path.lineTo(16.5, 8.5)
        p.drawPath(path)
        tray = QPainterPath()
        tray.moveTo(4, 15.5)
        tray.lineTo(4, 18.5)
        tray.quadTo(4, 20, 5.5, 20)
        tray.lineTo(18.5, 20)
        tray.quadTo(20, 20, 20, 18.5)
        tray.lineTo(20, 15.5)
        p.drawPath(tray)
    elif kind == "download" or kind == "import_cfg":
        p.drawLine(QPointF(12, 4), QPointF(12, 15.5))
        path = QPainterPath()
        path.moveTo(7.5, 11)
        path.lineTo(12, 15.5)
        path.lineTo(16.5, 11)
        p.drawPath(path)
        tray = QPainterPath()
        tray.moveTo(4, 15.5)
        tray.lineTo(4, 18.5)
        tray.quadTo(4, 20, 5.5, 20)
        tray.lineTo(18.5, 20)
        tray.quadTo(20, 20, 20, 18.5)
        tray.lineTo(20, 15.5)
        p.drawPath(tray)
    elif kind == "theme":
        p.drawEllipse(QRectF(4, 4, 16, 16))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPie(QRectF(4, 4, 16, 16), 90 * 16, 180 * 16)
    elif kind == "settings":
        p.drawEllipse(QPointF(12, 12), 3.2, 3.2)
        p.drawEllipse(QPointF(12, 12), 7.6, 7.6)
        for dx, dy in ((0, -9.8), (0, 9.8), (-9.8, 0), (9.8, 0), (-6.9, -6.9), (6.9, 6.9), (-6.9, 6.9), (6.9, -6.9)):
            p.drawLine(QPointF(12 + dx * 0.78, 12 + dy * 0.78), QPointF(12 + dx, 12 + dy))
    elif kind == "sftp":
        p.drawRoundedRect(QRectF(3, 3.5, 18, 17), 2.2, 2.2)
        p.drawLine(QPointF(9, 3.5), QPointF(9, 20.5))
    elif kind == "split":
        p.drawRoundedRect(QRectF(3, 3.5, 18, 17), 2.2, 2.2)
        p.drawLine(QPointF(12, 3.5), QPointF(12, 20.5))
    elif kind == "tunnel":
        path = QPainterPath()
        path.moveTo(14, 4)
        path.lineTo(20, 4)
        path.lineTo(20, 10)
        p.drawPath(path)
        p.drawLine(QPointF(10.5, 13.5), QPointF(20, 4))
        box = QPainterPath()
        box.moveTo(18, 13.5)
        box.lineTo(18, 18.5)
        box.quadTo(18, 20, 16.5, 20)
        box.lineTo(5.5, 20)
        box.quadTo(4, 20, 4, 18.5)
        box.lineTo(4, 7.5)
        box.quadTo(4, 6, 5.5, 6)
        box.lineTo(10.5, 6)
        p.drawPath(box)
    elif kind == "shield":
        path = QPainterPath()
        path.moveTo(12, 3)
        path.lineTo(19.5, 6)
        path.lineTo(19.5, 12)
        path.quadTo(19.5, 17.8, 12, 21)
        path.quadTo(4.5, 17.8, 4.5, 12)
        path.lineTo(4.5, 6)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "more":
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(5.5, 12), 1.6, 1.6)
        p.drawEllipse(QPointF(12, 12), 1.6, 1.6)
        p.drawEllipse(QPointF(18.5, 12), 1.6, 1.6)
    elif kind == "play":
        path = QPainterPath()
        path.moveTo(7, 4.5)
        path.lineTo(19, 12)
        path.lineTo(7, 19.5)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "edit":
        p.drawLine(QPointF(12.5, 20), QPointF(20.5, 20))
        path = QPainterPath()
        path.moveTo(16.5, 4.2)
        path.lineTo(19.8, 7.5)
        path.lineTo(8.5, 18.8)
        path.lineTo(4.2, 19.8)
        path.lineTo(5.2, 15.5)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "star":
        pts = [
            QPointF(12, 3.2), QPointF(14.7, 8.7), QPointF(20.8, 9.6),
            QPointF(16.4, 13.8), QPointF(17.4, 19.9), QPointF(12, 17.0),
            QPointF(6.6, 19.9), QPointF(7.6, 13.8), QPointF(3.2, 9.6), QPointF(9.3, 8.7),
        ]
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 30 * 16, 290 * 16)
        p.drawLine(QPointF(19.5, 4.5), QPointF(19.5, 9.5))
        p.drawLine(QPointF(19.5, 9.5), QPointF(14.5, 9.5))
    elif kind == "cards":
        p.drawRoundedRect(QRectF(3.5, 3.5, 7, 7), 1.4, 1.4)
        p.drawRoundedRect(QRectF(13.5, 3.5, 7, 7), 1.4, 1.4)
        p.drawRoundedRect(QRectF(3.5, 13.5, 7, 7), 1.4, 1.4)
        p.drawRoundedRect(QRectF(13.5, 13.5, 7, 7), 1.4, 1.4)
    elif kind == "list":
        p.drawLine(QPointF(8.5, 6.5), QPointF(20, 6.5))
        p.drawLine(QPointF(8.5, 12), QPointF(20, 12))
        p.drawLine(QPointF(8.5, 17.5), QPointF(20, 17.5))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(4.8, 6.5), 1.2, 1.2)
        p.drawEllipse(QPointF(4.8, 12), 1.2, 1.2)
        p.drawEllipse(QPointF(4.8, 17.5), 1.2, 1.2)
    elif kind == "backup":
        p.drawRoundedRect(QRectF(4.5, 11, 15, 9.5), 2, 2)
        p.drawArc(QRectF(7.5, 4, 9, 11), 0, 180 * 16)
        p.drawLine(QPointF(7.5, 9.5), QPointF(7.5, 11))
        p.drawLine(QPointF(16.5, 9.5), QPointF(16.5, 11))
    elif kind == "folder_line":
        path = QPainterPath()
        path.moveTo(3, 7)
        path.quadTo(3, 5, 5, 5)
        path.lineTo(9.5, 5)
        path.lineTo(11.5, 7.5)
        path.lineTo(19, 7.5)
        path.quadTo(21, 7.5, 21, 9.5)
        path.lineTo(21, 17.5)
        path.quadTo(21, 19.5, 19, 19.5)
        path.lineTo(5, 19.5)
        path.quadTo(3, 19.5, 3, 17.5)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "file_line":
        path = QPainterPath()
        path.moveTo(6, 3.5)
        path.lineTo(14, 3.5)
        path.lineTo(18.5, 8)
        path.lineTo(18.5, 19.5)
        path.quadTo(18.5, 20.5, 17.5, 20.5)
        path.lineTo(6, 20.5)
        path.quadTo(5, 20.5, 5, 19.5)
        path.lineTo(5, 4.5)
        path.quadTo(5, 3.5, 6, 3.5)
        p.drawPath(path)
        p.drawLine(QPointF(13.8, 3.5), QPointF(13.8, 8.2))
        p.drawLine(QPointF(13.8, 8.2), QPointF(18.5, 8.2))
    elif kind == "win_min":
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif kind == "win_max":
        p.drawRoundedRect(QRectF(5.5, 5.5, 13, 13), 1.4, 1.4)
    elif kind == "win_restore":
        p.drawRoundedRect(QRectF(4.5, 7.5, 11.5, 11.5), 1.2, 1.2)
        path = QPainterPath()
        path.moveTo(8, 7.5)
        path.lineTo(8, 5.5)
        path.lineTo(19, 5.5)
        path.lineTo(19, 16)
        path.lineTo(16, 16)
        p.drawPath(path)
    elif kind == "win_close":
        p.drawLine(QPointF(6, 6), QPointF(18, 18))
        p.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif kind == "bolt":
        path = QPainterPath()
        path.moveTo(13, 2.5)
        path.lineTo(4.5, 13.5)
        path.lineTo(11.5, 13.5)
        path.lineTo(10.5, 21.5)
        path.lineTo(19.5, 10.5)
        path.lineTo(12.5, 10.5)
        path.closeSubpath()
        p.drawPath(path)

    p.end()
    return QIcon(pm)


@lru_cache(maxsize=64)
def create_monogram_pixmap(
    text: str,
    accent_hex: str,
    online: bool = False,
    card_bg: str = "#12151C",
    size: int = 36,
) -> QPixmap:
    """绘制 36x36 高质感半透明双字符主机徽章 + 可选右下角翡翠在线微光点。"""
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    accent = QColor(accent_hex)
    fill = QColor(accent)
    fill.setAlpha(34)
    border = QColor(accent)
    border.setAlpha(86)

    rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    p.setBrush(fill)
    p.setPen(QPen(border, 1.0))
    p.drawRoundedRect(rect, 8.0, 8.0)

    label = (text or "SH")[:3].upper()
    font = QFont("JetBrains Mono")
    font.setPixelSize(11 if len(label) >= 3 else 12)
    font.setWeight(QFont.Weight.Medium)
    p.setFont(font)
    p.setPen(accent)
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    if online:
        p.setBrush(QColor(card_bg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(size - 4.5, size - 4.5), 5.0, 5.0)
        p.setBrush(QColor("#34D399"))
        p.drawEllipse(QPointF(size - 4.5, size - 4.5), 3.3, 3.3)

    p.end()
    return pm


@lru_cache(maxsize=32)
def create_badge_icon(kind: str, size: int = 18) -> QIcon:
    """绘制文件夹、文件、链接与状态微圆点图标（保持原有接口完全兼容）。"""
    if kind == "folder":
        return create_line_icon("folder_line", "#F59E0B", size)
    if kind == "file":
        return create_line_icon("file_line", "#94A3B8", size)
    if kind == "symlink":
        return create_line_icon("tunnel", "#38BDF8", size)

    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    if kind == "server_online":
        p.setBrush(QColor("#34D399"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(size / 2.0, size / 2.0), size * 0.23, size * 0.23)
    elif kind == "server_idle":
        p.setBrush(QColor("#64748B"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(size / 2.0, size / 2.0), size * 0.21, size * 0.21)
    elif kind == "upload":
        p.end()
        return create_line_icon("upload", "#60A5FA", size)
    elif kind == "download":
        p.end()
        return create_line_icon("download", "#34D399", size)
    else:
        p.setBrush(QColor("#5E6AD2"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(3, 3, size - 6, size - 6), 3, 3)

    p.end()
    return QIcon(pm)


def generate_ico_file(output_path: Path) -> Path:
    """利用 Pillow 生成用于可执行文件打包的多分辨率图标文件。"""
    from PIL import Image, ImageDraw

    images = []
    for sz in (16, 24, 32, 48, 64, 128, 256):
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        pad = max(1, int(sz * 0.06))
        radius = max(3, int(sz * 0.24))
        draw.rounded_rectangle(
            [pad, pad, sz - pad - 1, sz - pad - 1],
            radius=radius,
            fill=(67, 77, 168, 255),
            outline=(132, 144, 240, 255),
            width=max(1, sz // 32),
        )
        stroke = max(2, sz // 11)
        draw.line(
            [(int(sz * 0.25), int(sz * 0.34)), (int(sz * 0.44), int(sz * 0.50)), (int(sz * 0.25), int(sz * 0.66))],
            fill=(255, 255, 255, 255),
            width=stroke,
            joint="curve",
        )
        draw.line(
            [(int(sz * 0.50), int(sz * 0.66)), (int(sz * 0.72), int(sz * 0.66))],
            fill=(255, 255, 255, 255),
            width=stroke,
        )
        images.append(img)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    images[-1].save(output_path, format="ICO", sizes=[(im.width, im.height) for im in images])
    return output_path
