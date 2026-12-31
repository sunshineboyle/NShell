"""轻量内存与工作集优化工具：释放闲置对象并通知 Windows 回收冷启动内存页。"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import gc
import sys

from PySide6.QtGui import QPixmapCache


class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


_WIN_READY = False
_k32 = None
_psapi = None


def _init_win_api() -> bool:
    global _WIN_READY, _k32, _psapi
    if sys.platform != "win32":
        return False
    if _WIN_READY:
        return True
    try:
        _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _k32.GetCurrentProcess.restype = wt.HANDLE
        _k32.SetProcessWorkingSetSize.argtypes = [wt.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
        _k32.SetProcessWorkingSetSize.restype = wt.BOOL

        _psapi = ctypes.WinDLL("psapi", use_last_error=True)
        _psapi.EmptyWorkingSet.argtypes = [wt.HANDLE]
        _psapi.EmptyWorkingSet.restype = wt.BOOL
        _psapi.GetProcessMemoryInfo.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
            wt.DWORD,
        ]
        _psapi.GetProcessMemoryInfo.restype = wt.BOOL
        _WIN_READY = True
        return True
    except Exception:
        return False


def trim_process_memory(clear_pixmap_cache: bool = False, run_gc: bool = True) -> None:
    """安全触发 Python 垃圾回收并修剪 Windows 进程冷内存工作集。"""
    if clear_pixmap_cache:
        try:
            QPixmapCache.clear()
        except Exception:
            pass
    if run_gc:
        try:
            gc.collect()
        except Exception:
            pass
    if _init_win_api():
        try:
            h_proc = _k32.GetCurrentProcess()
            if not _psapi.EmptyWorkingSet(h_proc):
                _k32.SetProcessWorkingSetSize(h_proc, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        except Exception:
            pass


def get_working_set_mb() -> float:
    """获取当前进程的工作集内存占用（MB）。"""
    if not _init_win_api():
        return 0.0
    try:
        counters = _PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(counters)
        ok = _psapi.GetProcessMemoryInfo(
            _k32.GetCurrentProcess(),
            ctypes.byref(counters),
            counters.cb,
        )
        if ok:
            return counters.WorkingSetSize / (1024 * 1024)
    except Exception:
        pass
    return 0.0


def get_private_memory_mb() -> float:
    """获取当前进程的私有提交内存（MB）。"""
    if not _init_win_api():
        return 0.0
    try:
        counters = _PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(counters)
        ok = _psapi.GetProcessMemoryInfo(
            _k32.GetCurrentProcess(),
            ctypes.byref(counters),
            counters.cb,
        )
        if ok:
            return counters.PrivateUsage / (1024 * 1024)
    except Exception:
        pass
    return 0.0
