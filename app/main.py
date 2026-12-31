"""远程连接助手（全中文原生桌面端入口）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTimer, QTranslator
from PySide6.QtGui import QFont, QGuiApplication, QPixmapCache
from PySide6.QtWidgets import QApplication

from app.core.memory_utils import trim_process_memory
from app.core.store import ConfigStore
from app.ui.main_window import MainWindow
from app.ui.theme import get_ui_font_families, load_bundled_fonts


def _install_chinese_qt_translator(app: QApplication) -> Optional[QTranslator]:
    """加载内置简体中文界面翻译包，确保系统自带控件菜单也显示为中文。"""
    translator = QTranslator(app)
    search_dirs = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        search_dirs.append(str(Path(sys._MEIPASS) / "qt_translations"))
    search_dirs.append(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))

    for trans_dir in search_dirs:
        for name in ("qtbase_zh_CN", "qt_zh_CN"):
            if translator.load(name, trans_dir):
                app.installTranslator(translator)
                return translator
    return None


def main() -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QLocale.setDefault(QLocale(QLocale.Language.Chinese, QLocale.Country.China))
    app = QApplication(sys.argv)
    app.setApplicationName("NShell")
    # 统一使用 Qt Fusion 渲染风格，彻底杜绝 WindowsVista 样式下动态按钮漏绘背景的问题
    app.setStyle("Fusion")

    # 限制 Qt 图标位图缓存上限（默认 10 MB -> 2 MB），显著降低常驻内存
    QPixmapCache.setCacheLimit(2048)

    # 离线加载内嵌字体（Inter 400/500/600 + HarmonyOS Sans SC 400/500 + JetBrains Mono 400/500）
    load_bundled_fonts()
    base_font = QFont()
    base_font.setFamilies(get_ui_font_families())
    base_font.setPixelSize(13)
    base_font.setWeight(QFont.Weight.Normal)
    base_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    base_font.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
    app.setFont(base_font)

    _translator = _install_chinese_qt_translator(app)
    _ = _translator  # 保持引用存活

    custom_dir = os.environ.get("REMOTE_CLIENT_DATA_DIR", "").strip()
    store = ConfigStore(Path(custom_dir) if custom_dir else None)

    window = MainWindow(store)
    window.show()
    # 启动稳定后回收冷启动/导入阶段闲置内存页，显著降低任务管理器常驻内存
    QTimer.singleShot(1500, lambda: trim_process_memory(clear_pixmap_cache=False, run_gc=True))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
