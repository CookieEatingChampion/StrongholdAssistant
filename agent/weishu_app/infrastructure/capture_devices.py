"""快捷截图设备选择与 MAA 后端。"""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from enum import StrEnum
from threading import Lock
from time import monotonic, sleep

from PySide6.QtGui import QImage

from . import adb_capture
from .maa_runtime import CaptureReader, GameNotForeground, capture_image, prepare_maa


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
_LOG = logging.getLogger("stronghold.capture")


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
    return capture_arknights(CaptureDevice.PC, wait_for_foreground=wait_for_foreground)


def _connect_pc(*, wait_for_foreground: bool = False,
                pc_hwnd: int | None = None) -> tuple[QImage, CaptureReader, int]:
    if sys.platform != "win32":
        raise RuntimeError("明日方舟 PC 端截图需要 Windows")
    prepare_maa()
    from maa.controller import Win32Controller
    from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
    from maa.toolkit import Toolkit

    windows = _pc_windows(Toolkit.find_desktop_windows())
    if pc_hwnd is not None:
        windows = [window for window in windows if window.hwnd == pc_hwnd]
    if not windows:
        raise RuntimeError("未找到明日方舟 PC 游戏窗口，请先启动 Windows 客户端并进入游戏")

    is_window = ctypes.WinDLL("user32").IsWindow
    is_window.argtypes = (wintypes.HWND,)
    is_window.restype = wintypes.BOOL

    def grab(hwnd: int, method: MaaWin32ScreencapMethodEnum, *,
             foreground_only: bool = False) -> tuple[QImage, CaptureReader, int]:
        controller = Win32Controller(
            hwnd, screencap_method=method,
            mouse_method=MaaWin32InputMethodEnum.Null,
            keyboard_method=MaaWin32InputMethodEnum.Null,
        )
        if not controller.set_screenshot_use_raw_size(True):
            raise RuntimeError("无法启用原始分辨率截图")
        if not controller.post_connection().wait().succeeded:
            raise RuntimeError("MAA 无法连接 PC 游戏窗口")
        def read(_check_game: bool, wait: bool) -> QImage:
            if not is_window(hwnd):
                raise RuntimeError("原 PC 游戏窗口已关闭")
            if foreground_only and _wait_for_pc_window({hwnd}, 6 if wait else 0) is None:
                raise GameNotForeground("请将 PC 游戏窗口切到前台")
            image = capture_image(controller, reject_black=True)
            if foreground_only and _wait_for_pc_window({hwnd}, 0) is None:
                raise GameNotForeground("截图过程中 PC 游戏窗口失去焦点")
            return image

        frame = read(False, False)
        _LOG.info("PC 游戏窗口已连接 · %s · %d × %d", method.name, frame.width(), frame.height())
        return frame, read, hwnd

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
        try:
            return grab(hwnd, method, foreground_only=True)
        except GameNotForeground:
            raise
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))
    reason = "；".join(dict.fromkeys(errors))
    raise RuntimeError(f"PC 游戏窗口截图失败（{reason}）")


class CaptureSession:
    """Own the current Maa controller and serialize access across screenshot callers."""

    def __init__(self) -> None:
        self._device: CaptureDevice | None = None
        self._reader: CaptureReader | None = None
        self._pc_hwnd: int | None = None

    def capture(self, device: CaptureDevice, *, require_game: bool = True,
                wait_for_foreground: bool = False, log_reuse: bool = False,
                pc_hwnd: int | None = None) -> QImage:
        return self.capture_with_window(device, require_game=require_game,
                                        wait_for_foreground=wait_for_foreground, log_reuse=log_reuse,
                                        pc_hwnd=pc_hwnd)[0]

    def capture_with_window(self, device: CaptureDevice, *, require_game: bool = True,
                            wait_for_foreground: bool = False, log_reuse: bool = False,
                            pc_hwnd: int | None = None) -> tuple[QImage, int | None]:
        # 在同一把锁下取得帧与来源窗口，避免重连后把旧帧画到另一客户端。
        with _CAPTURE_LOCK:
            if self._reader is not None and self._device != device:
                self._release("截图设备已切换")
            if device == CaptureDevice.PC and pc_hwnd is not None and self._pc_hwnd != pc_hwnd:
                self._release("PC 游戏窗口已切换")
            if self._reader is not None:
                try:
                    frame = self._reader(require_game, wait_for_foreground)
                except GameNotForeground:
                    if device != CaptureDevice.PC:
                        raise
                    self._release("重新尝试后台窗口截图")
                except (OSError, RuntimeError) as error:
                    self._release(f"连接失效，将重新连接 · {error}")
                else:
                    if log_reuse:
                        _LOG.info("已复用 %s 截图连接", DEVICE_LABELS[device])
                    return frame, self._pc_hwnd

            self._device = device
            _LOG.info("正在查找 %s 截图设备", DEVICE_LABELS[device])
            if device == CaptureDevice.MUMU:
                frame, self._reader = adb_capture.connect_mumu(require_game=require_game, continuous=True)
            elif device == CaptureDevice.LDPLAYER:
                frame, self._reader = adb_capture.connect_ldplayer(require_game=require_game, continuous=True)
            else:
                frame, self._reader, self._pc_hwnd = _connect_pc(
                    wait_for_foreground=wait_for_foreground, pc_hwnd=pc_hwnd)
            return frame, self._pc_hwnd

    def _release(self, reason: str) -> None:
        if self._reader is None:
            return
        device = self._device
        self._reader = None
        self._pc_hwnd = None
        self._device = None
        _LOG.info("已释放 %s 截图控制器 · %s", DEVICE_LABELS[device], reason)

    def close(self, reason: str) -> None:
        with _CAPTURE_LOCK:
            self._release(reason)


CAPTURE_SESSION = CaptureSession()


def capture_arknights(device: CaptureDevice, *, require_game: bool = True,
                      wait_for_foreground: bool = False) -> QImage:
    return CAPTURE_SESSION.capture(device, require_game=require_game,
                                   wait_for_foreground=wait_for_foreground, log_reuse=True)
