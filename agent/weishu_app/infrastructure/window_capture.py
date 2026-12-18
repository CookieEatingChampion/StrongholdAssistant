"""仅针对指定游戏 HWND 的 Windows 客户区截图，不读取桌面像素。"""
import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache

from PySide6.QtGui import QImage


class _BitmapInfoHeader(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
        ("planes", wt.WORD), ("depth", wt.WORD), ("compression", wt.DWORD),
        ("image_size", wt.DWORD), ("xppm", wt.LONG), ("yppm", wt.LONG),
        ("colors", wt.DWORD), ("important", wt.DWORD),
    ]


@lru_cache(maxsize=1)
def _api():
    user = ct.WinDLL("user32", use_last_error=True)
    gdi = ct.WinDLL("gdi32", use_last_error=True)
    for func, result, args in (
        (user.IsWindow, wt.BOOL, [wt.HWND]),
        (user.IsIconic, wt.BOOL, [wt.HWND]),
        (user.GetClientRect, wt.BOOL, [wt.HWND, ct.POINTER(wt.RECT)]),
        (user.PrintWindow, wt.BOOL, [wt.HWND, wt.HDC, wt.UINT]),
        (gdi.CreateCompatibleDC, wt.HDC, [wt.HDC]),
        (gdi.CreateDIBSection, wt.HANDLE, [wt.HDC, ct.POINTER(_BitmapInfoHeader),
            wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]),
        (gdi.SelectObject, wt.HANDLE, [wt.HDC, wt.HANDLE]),
        (gdi.DeleteObject, wt.BOOL, [wt.HANDLE]),
        (gdi.DeleteDC, wt.BOOL, [wt.HDC]),
        (gdi.GdiFlush, wt.BOOL, []),
    ):
        func.argtypes, func.restype = args, result
    return user, gdi


def client_size(hwnd: int) -> tuple[int, int]:
    user, _ = _api()
    if not user.IsWindow(hwnd):
        raise RuntimeError("游戏窗口已关闭或重建")
    if user.IsIconic(hwnd):
        raise RuntimeError("游戏窗口已最小化，请还原窗口，可继续被其他窗口遮挡")
    rect = wt.RECT()
    if not user.GetClientRect(hwnd, ct.byref(rect)):
        raise ct.WinError(ct.get_last_error())
    if rect.right <= 0 or rect.bottom <= 0:
        raise RuntimeError("游戏客户区为空")
    return rect.right, rect.bottom


def print_client(hwnd: int) -> QImage:
    import numpy as np

    user, gdi = _api()
    width, height = client_size(hwnd)
    header = _BitmapInfoHeader(ct.sizeof(_BitmapInfoHeader), width, -height, 1, 32)
    bits = ct.c_void_p()
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        raise ct.WinError(ct.get_last_error())
    bitmap = old = None
    try:
        bitmap = gdi.CreateDIBSection(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
        if not bitmap or not bits.value:
            raise ct.WinError(ct.get_last_error())
        old = gdi.SelectObject(dc, bitmap)
        if not old:
            raise ct.WinError(ct.get_last_error())
        # PW_CLIENTONLY | PW_RENDERFULLCONTENT
        ct.set_last_error(0)
        if not user.PrintWindow(hwnd, dc, 3):
            code = ct.get_last_error()
            if code:
                raise ct.WinError(code)
            raise RuntimeError("Windows 未能渲染该窗口")
        gdi.GdiFlush()
        raw = ct.string_at(bits.value, width * height * 4)
        if np.frombuffer(raw, dtype=np.uint8).reshape(-1, 4)[:, :3].max() <= 12:
            raise RuntimeError("Windows 返回黑帧，游戏可能不支持 PrintWindow")
        return QImage(raw, width, height, width * 4, QImage.Format_RGB32).copy()
    finally:
        if old:
            gdi.SelectObject(dc, old)
        if bitmap:
            gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
