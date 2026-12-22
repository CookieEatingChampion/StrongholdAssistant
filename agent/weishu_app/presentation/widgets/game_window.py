"""把已校验的游戏画面坐标映射到 Windows 窗口。"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from itertools import product
from ntpath import basename

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QImage

from ...infrastructure.ban_image import _load_rgb
from ...infrastructure.capture_devices import CaptureDevice


class GameWindow:
    def __init__(self) -> None:
        self.api = ctypes.WinDLL("user32") if sys.platform == "win32" else None
        if self.api is None:
            return
        self.kernel = ctypes.WinDLL("kernel32")
        self._enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.api.GetAsyncKeyState.restype = ctypes.c_short
        self.api.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
        self.api.IsWindowVisible.argtypes = (wintypes.HWND,)
        self.api.IsIconic.argtypes = (wintypes.HWND,)
        self.api.EnumWindows.argtypes = (self._enum_proc, wintypes.LPARAM)
        self.api.EnumChildWindows.argtypes = (wintypes.HWND, self._enum_proc, wintypes.LPARAM)
        self.api.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        self.api.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.api.GetClassNameW.argtypes = self.api.GetWindowTextW.argtypes
        self.api.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        self.api.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        self.api.SetWindowPos.argtypes = (
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        )
        self.kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.QueryFullProcessImageNameW.argtypes = (
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        )
        self.kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    def _executable(self, hwnd: int) -> str:
        pid = wintypes.DWORD()
        self.api.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = self.kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        try:
            path = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(path))
            if self.kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                return basename(path.value).casefold()
            return ""
        finally:
            self.kernel.CloseHandle(handle)

    def foreground(self, device: CaptureDevice) -> int | None:
        if self.api is None:
            return None
        hwnd = self.api.GetForegroundWindow()
        return hwnd if self.matches(hwnd, device) else None

    def calibration_window(self, device: CaptureDevice) -> int | None:
        if not self.api:
            return None
        found = []

        @self._enum_proc
        def collect(hwnd, _):
            if self.api.IsWindowVisible(hwnd) and self.matches(hwnd, device):
                bounds = self.client(hwnd)
                if bounds.width() >= 480 and bounds.height() >= 270:
                    found.append((bounds.width() * bounds.height(), hwnd))
            return True

        self.api.EnumWindows(collect, 0)
        return max(found)[1] if found else None

    def matches(self, hwnd, device):
        if not hwnd or not self.api.IsWindowVisible(hwnd) or self.api.IsIconic(hwnd):
            return False
        title = ctypes.create_unicode_buffer(256)
        window_class = ctypes.create_unicode_buffer(256)
        self.api.GetWindowTextW(hwnd, title, len(title))
        self.api.GetClassNameW(hwnd, window_class, len(window_class))
        name = title.value.casefold()
        game = any(word in name for word in ("明日方舟", "arknights", "アークナイツ", "명일방주"))
        unity = window_class.value == "UnityWndClass"
        executable = self._executable(hwnd)
        if device == CaptureDevice.PC:
            return game and (unity or executable == "arknights.exe")
        emulator = ("mumu", "nemu") if device == CaptureDevice.MUMU else ("雷电", "ldplayer", "dnplayer")
        branded = any(word in title_part for word in emulator
                      for title_part in (executable, name, window_class.value.casefold()))
        return (game or branded) and not unity

    def shop_pointer(self, hwnd: int, bounds: QRect) -> tuple[bool, int, int] | None:
        """仅在已对齐的游戏前台窗口采样左键，使用客户区物理像素。"""
        if not self.api or self.api.GetForegroundWindow() != hwnd or bounds.isEmpty():
            return None
        down = bool(self.api.GetAsyncKeyState(1) & 0x8000)
        point = wintypes.POINT()
        if not self.api.GetCursorPos(ctypes.byref(point)):
            return None
        scale = 720 / bounds.height()
        return down, round((point.x - bounds.x()) * scale), round((point.y - bounds.y()) * scale)

    def render_windows(self, hwnd: int) -> list[int]:
        """优先尝试模拟器渲染子窗口，再试整个客户区。"""
        root = self.client(hwnd)
        children = []
        if root.isEmpty():
            return []

        @self._enum_proc
        def collect(child, _):
            if self.api.IsWindowVisible(child):
                bounds = self.client(child)
                if (root.contains(bounds) and bounds.width() >= .55 * root.width()
                        and bounds.height() >= .55 * root.height()):
                    children.append((bounds.width() * bounds.height(), child))
            return True

        self.api.EnumChildWindows(hwnd, collect, 0)
        children.sort()
        return [child for _, child in children[:4]] + [hwnd]

    def client(self, hwnd: int) -> QRect:
        bounds = wintypes.RECT()
        origin = wintypes.POINT()
        if not self.api.GetClientRect(hwnd, ctypes.byref(bounds)):
            return QRect()
        if not self.api.ClientToScreen(hwnd, ctypes.byref(origin)):
            return QRect()
        return QRect(origin.x, origin.y, bounds.right, bounds.bottom)

    def position_overlay(self, hwnd: int, bounds: QRect) -> bool:
        # 使用 Win32 客户区的物理像素直接定位，Qt 在窗口内处理高 DPI 绘制。
        no_activate = 0x0010
        return bool(self.api.SetWindowPos(hwnd, -1, bounds.x(), bounds.y(),
                                          bounds.width(), bounds.height(), no_activate))


def locate_frame(frame: QImage, desktop: QImage) -> QRect:
    """用画面中上部验证窗口，并搜索模拟器工具栏造成的留边。"""
    import numpy as np

    if desktop.width() < 2 or desktop.height() < 2 or frame.width() < 2 or frame.height() < 2:
        return QRect()

    xs = np.linspace(.08, .92, 28, dtype=np.float32)
    ys = np.linspace(.12, .66, 16, dtype=np.float32)
    screen = _load_rgb(desktop.scaledToWidth(min(480, desktop.width()), Qt.SmoothTransformation))
    source = _load_rgb(frame.scaledToWidth(min(420, frame.width()), Qt.SmoothTransformation))
    expected = _sample_colors(source, xs[None] * source.shape[1] - .5,
                              ys[None] * source.shape[0] - .5)[0]
    if expected.std() < 12:
        return QRect()

    def best(candidates):
        boxes = np.asarray(candidates, dtype=np.float32)
        x, y, w, h = boxes.T
        valid = (x >= 0) & (y >= 0) & (w > 1) & (h > 1) & (
            x + w <= desktop.width()) & (y + h <= desktop.height())
        positions = boxes[valid]
        x, y, w, h = positions.T
        px = (x[:, None] + w[:, None] * xs) * (screen.shape[1] / desktop.width()) - .5
        py = (y[:, None] + h[:, None] * ys) * (screen.shape[0] / desktop.height()) - .5
        errors = np.abs(_sample_colors(screen, px, py) - expected).mean(axis=(1, 2, 3))
        index = errors.argmin()
        return tuple(int(value) for value in positions[index]), float(errors[index])

    candidates = []
    for percent in range(100, 83, -2):
        factor = percent / 100
        available = QSize(round(desktop.width() * factor), round(desktop.height() * factor))
        size = frame.size().scaled(available, Qt.KeepAspectRatio)
        if size.width() < 2 or size.height() < 2:
            continue
        w, h = size.toTuple()
        for horizontal, vertical in product((0, .125, .25, .375, .5, .625, .75, .875, 1), repeat=2):
            x = round((desktop.width() - w) * horizontal)
            y = round((desktop.height() - h) * vertical)
            candidates.append((x, y, w, h))
    if not candidates:
        return QRect()
    match, error = best(candidates)
    if error >= 32:
        return QRect()

    ratio = frame.height() / frame.width()
    # 同时细化中心和缩放，工具栏偏在一侧也能对齐。
    step = max(3, desktop.width() // 220)
    for stride in (step, max(2, step // 2), 1):
        x, y, w, h = match
        candidates = [match]
        for dx, dy, dw in product(range(-2, 3), range(-2, 3), range(-5, 6)):
            width = w + dw * stride
            height = round(width * ratio)
            candidates.append((x + dx * stride - round((width - w) / 2),
                               y + dy * stride - round((height - h) / 2), width, height))
        match, error = best(candidates)
    return QRect(*match) if error < 22 else QRect()


def _sample_colors(image, xs, ys):
    """批量取样，避免对每个候选单独裁整张大图。"""
    import numpy as np

    x = np.floor(xs).astype(np.intp).clip(0, image.shape[1] - 2)
    y = np.floor(ys).astype(np.intp).clip(0, image.shape[0] - 2)
    dx = (xs - x)[:, None, :, None]
    dy = (ys - y)[:, :, None, None]
    x = x[:, None, :]
    y = y[:, :, None]
    upper = image[y, x] * (1 - dx) + image[y, x + 1] * dx
    lower = image[y + 1, x] * (1 - dx) + image[y + 1, x + 1] * dx
    return upper * (1 - dy) + lower * dy
