"""快捷截图设备选择与 MAA 后端。"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from enum import StrEnum
from threading import Lock
from time import monotonic, sleep

from PySide6.QtGui import QImage

from . import adb_capture
from .maa_runtime import capture_image, prepare_maa


class CaptureDevice(StrEnum):
    MUMU = "mumu"
    LDPLAYER = "ldplayer"
    PC = "pc"


DEVICE_LABELS = {
    CaptureDevice.MUMU: "MuMu ADB",
    CaptureDevice.LDPLAYER: "雷电模拟器 ADB",
    CaptureDevice.PC: "明日方舟 PC 端",
}

_PC_TITLES = {"明日方舟", "明日方舟 pc", "arknights", "アークナイツ", "명일방주"}
_CAPTURE_LOCK = Lock()


def _pc_windows(windows):
    # Unity 的窗口类用于区分同样可能叫「明日方舟」的模拟器窗口。
    return [window for window in windows if window.hwnd
            and window.class_name == "UnityWndClass"
            and window.window_name.strip().casefold() in _PC_TITLES]


def _wait_for_pc_window(handles: set[int], timeout: float) -> int | None:
    get_foreground = ctypes.WinDLL("user32").GetForegroundWindow
    get_foreground.restype = wintypes.HWND
    deadline = monotonic() + timeout
    while True:
        hwnd = get_foreground()
        if hwnd in handles:
            return hwnd
        if monotonic() >= deadline:
            return None
        sleep(.1)


def capture_pc(*, wait_for_foreground: bool = False) -> QImage:
    if sys.platform != "win32":
        raise RuntimeError("明日方舟 PC 端截图需要 Windows")
    prepare_maa()
    from maa.controller import Win32Controller
    from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
    from maa.toolkit import Toolkit

    windows = _pc_windows(Toolkit.find_desktop_windows())
    if not windows:
        raise RuntimeError("未找到明日方舟 PC 游戏窗口，请先启动 Windows 客户端并进入游戏")

    def grab(hwnd: int, method: MaaWin32ScreencapMethodEnum) -> QImage:
        controller = Win32Controller(
            hwnd, screencap_method=method,
            mouse_method=MaaWin32InputMethodEnum.Null,
            keyboard_method=MaaWin32InputMethodEnum.Null,
        )
        if not controller.set_screenshot_use_raw_size(True):
            raise RuntimeError("无法启用原始分辨率截图")
        if not controller.post_connection().wait().succeeded:
            raise RuntimeError("MAA 无法连接 PC 游戏窗口")
        return capture_image(controller, reject_black=True)

    errors = []
    for window in windows:
        for method in (MaaWin32ScreencapMethodEnum.FramePool, MaaWin32ScreencapMethodEnum.PrintWindow):
            try:
                return grab(window.hwnd, method)
            except (OSError, RuntimeError) as exc:
                errors.append(str(exc))

    hwnd = _wait_for_pc_window({window.hwnd for window in windows}, 6 if wait_for_foreground else 0)
    if hwnd is None:
        raise RuntimeError("后台截图不可用，请在点击截图后切到 PC 游戏窗口并保持画面可见")
    for method in (MaaWin32ScreencapMethodEnum.DXGI_DesktopDup_Window,
                   MaaWin32ScreencapMethodEnum.ScreenDC):
        if _wait_for_pc_window({hwnd}, 0) is None:
            raise RuntimeError("截图过程中 PC 游戏窗口失去焦点")
        try:
            image = grab(hwnd, method)
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))
            continue
        if _wait_for_pc_window({hwnd}, 0) is None:
            raise RuntimeError("截图过程中 PC 游戏窗口失去焦点")
        return image
    reason = "；".join(dict.fromkeys(errors))
    raise RuntimeError(f"PC 游戏窗口截图失败（{reason}）")


def capture_arknights(device: CaptureDevice, *, require_game: bool = True,
                      wait_for_foreground: bool = False) -> QImage:
    with _CAPTURE_LOCK:
        if device == CaptureDevice.MUMU:
            return adb_capture.capture_mumu(require_game=require_game)
        if device == CaptureDevice.LDPLAYER:
            return adb_capture.capture_ldplayer(require_game=require_game)
        return capture_pc(wait_for_foreground=wait_for_foreground)
