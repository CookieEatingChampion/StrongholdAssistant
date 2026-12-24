"""快捷截图设备选择与 MAA 后端。"""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from enum import StrEnum
from threading import RLock
from time import monotonic, sleep

from PySide6.QtGui import QImage

from . import adb_capture
from .window_capture import client_size, print_client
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

PC_METHODS = ("FramePool", "PrintWindow", "DXGI_DesktopDup_Window", "ScreenDC")
_PC_TITLES = {"明日方舟", "明日方舟 pc", "arknights", "アークナイツ", "명일방주"}
_CAPTURE_LOCK = RLock()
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
                pc_hwnd: int | None = None, method_name: str = "FramePool",
                mouse_method: str = "Null") -> tuple[QImage, CaptureReader, int]:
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
            mouse_method=MaaWin32InputMethodEnum[mouse_method],
            keyboard_method=MaaWin32InputMethodEnum.Null,
        )
        if not controller.set_screenshot_use_raw_size(True):
            raise RuntimeError("无法启用原始分辨率截图")
        # 连接阶段就可能因首帧未就绪而失败，此时还没有进入 read。
        attempts = 1 if foreground_only else 3
        started = monotonic()
        for attempt in range(attempts):
            if controller.post_connection().wait().succeeded:
                break
            width, height = client_size(hwnd)
            if attempt + 1 == attempts or monotonic() - started >= 2:
                raise RuntimeError(f"MAA 连接失败（客户区 {width} × {height}，已尝试 {attempt + 1} 次）")
            sleep(.15 * (attempt + 1))

        def read(_check_game: bool, wait: bool) -> QImage:
            if not is_window(hwnd):
                raise RuntimeError("原 PC 游戏窗口已关闭")
            if foreground_only and _wait_for_pc_window({hwnd}, 6 if wait else 0) is None:
                raise GameNotForeground("请将 PC 游戏窗口切到前台")
            image = capture_image(controller, reject_black=True)
            if foreground_only and _wait_for_pc_window({hwnd}, 0) is None:
                raise GameNotForeground("截图过程中 PC 游戏窗口失去焦点")
            return image

        # 窗口捕获刚初始化时可能还没有第一帧。复用同一控制器短暂等待。
        for attempt in range(3):
            try:
                frame = read(False, False)
                break
            except (RuntimeError, OSError):
                if method != MaaWin32ScreencapMethodEnum.FramePool or attempt == 2 or not is_window(hwnd):
                    raise
                sleep(.12)
        if mouse_method == "Null":
            _LOG.info("PC 游戏窗口已连接 · %s · %d × %d", method.name, frame.width(), frame.height())
        if mouse_method != "Null":
            read.input_controller = controller
        return frame, read, hwnd

    if method_name not in PC_METHODS:
        raise ValueError("未知 PC 截图方式")
    method = MaaWin32ScreencapMethodEnum[method_name]
    foreground = method_name in ("DXGI_DesktopDup_Window", "ScreenDC")
    handles = [window.hwnd for window in windows]
    if foreground:
        current = _wait_for_pc_window(set(handles), 6 if wait_for_foreground else 0)
        if current is None:
            raise GameNotForeground(f"{method_name} 需要游戏在前台，后台截图请选择 WGC")
        handles = [current]
    errors = []
    for hwnd in handles:
        try:
            return grab(hwnd, method, foreground_only=foreground)
        except GameNotForeground:
            raise
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))
            if method_name == "PrintWindow" and mouse_method == "Null":
                try:
                    def native_read(_check_game: bool, _wait: bool, target=hwnd) -> QImage:
                        return print_client(target)

                    native_read.capture_method = "NativePrintWindow"
                    frame = native_read(False, False)
                    _LOG.info("PC 游戏窗口已连接 · Windows 原生 PrintWindow · %d × %d", frame.width(), frame.height())
                    return frame, native_read, hwnd
                except (OSError, RuntimeError) as native_error:
                    errors.append(f"原生 PrintWindow · {native_error}")
    reason = "；".join(dict.fromkeys(errors))
    _LOG.info("PC 截图失败 · %s · %s", method_name, reason)
    raise RuntimeError(f"{method_name} · {reason}")


class CaptureSession:
    """Own the current Maa controller and serialize access across screenshot callers."""

    def __init__(self) -> None:
        self._device: CaptureDevice | None = None
        self._reader: CaptureReader | None = None
        self._pc_hwnd: int | None = None
        self._pc_retry_at = 0.
        self._active_method = self.pc_method = "FramePool"
        self._failed_method = None
        self._retry_delay = 0.

    def capture(self, device: CaptureDevice, *, require_game: bool = True,
                wait_for_foreground: bool = False, log_reuse: bool = False,
                pc_hwnd: int | None = None) -> QImage:
        return self.capture_with_window(device, require_game=require_game,
                                        wait_for_foreground=wait_for_foreground, log_reuse=log_reuse,
                                        pc_hwnd=pc_hwnd)[0]

    def capture_with_window(self, device: CaptureDevice, *, require_game: bool = True,
                            wait_for_foreground: bool = False, log_reuse: bool = False,
                            pc_hwnd: int | None = None) -> tuple[QImage, int | None]:
        return self.capture_with_source(device, require_game=require_game,
                                        wait_for_foreground=wait_for_foreground,
                                        log_reuse=log_reuse, pc_hwnd=pc_hwnd)[:2]

    def capture_with_source(self, device, *, require_game=True, wait_for_foreground=False,
                            log_reuse=False, pc_hwnd=None):
        # 在同一把锁下取得帧、窗口和实际后端，避免重连后误标来源。
        def result(frame):
            actual = getattr(self._reader, "capture_method", method) if device == CaptureDevice.PC else "ADB"
            return frame, self._pc_hwnd, actual

        with _CAPTURE_LOCK:
            method = self.pc_method
            if self._reader is not None and self._device != device:
                self._release("截图设备已切换")
            if device == CaptureDevice.PC and pc_hwnd is not None and self._pc_hwnd != pc_hwnd:
                self._release("PC 游戏窗口已切换")
            # 切换方式时保留原控制器。只有新方式拿到有效帧才提交切换。
            switching = device == CaptureDevice.PC and self._active_method != method
            if self._reader is not None and not switching:
                try:
                    frame = self._reader(require_game, wait_for_foreground)
                except GameNotForeground:
                    # 前台模式只等待原窗口恢复，失焦不销毁连接。
                    raise
                except (OSError, RuntimeError) as error:
                    self._release(f"连接失效，将重新连接 · {error}")
                else:
                    if log_reuse:
                        _LOG.info("已复用 %s 截图连接", DEVICE_LABELS[device])
                    return result(frame)

            if (device == CaptureDevice.PC and self._failed_method == method
                    and not wait_for_foreground and monotonic() < self._pc_retry_at):
                raise RuntimeError(f"{method} 等待重试")
            self._device = device
            _LOG.info("正在查找 %s 截图设备", DEVICE_LABELS[device])
            if device == CaptureDevice.MUMU:
                frame, self._reader = adb_capture.connect_mumu(require_game=require_game, continuous=True)
            elif device == CaptureDevice.LDPLAYER:
                frame, self._reader = adb_capture.connect_ldplayer(require_game=require_game, continuous=True)
            else:
                try:
                    frame, self._reader, self._pc_hwnd = _connect_pc(
                        wait_for_foreground=wait_for_foreground, pc_hwnd=pc_hwnd, method_name=method)
                except GameNotForeground:
                    raise
                except (OSError, RuntimeError):
                    self._retry_delay = min(60., self._retry_delay * 2) if self._failed_method == method else 5.
                    self._failed_method = method
                    self._pc_retry_at = monotonic() + self._retry_delay
                    if switching and self._reader is not None and wait_for_foreground:
                        _LOG.info("PC 切换失败 · 已保留 %s 连接，切回该方式可重试", self._active_method)
                    raise
                self._active_method = method
                self._failed_method = None
                self._pc_retry_at = 0.
            return result(frame)

    def capture_scene(self, device, output, shop_output=None, *, opening=False, active=lambda: True,
                      panel_only=False):
        panel_only = panel_only and opening and device == CaptureDevice.PC
        try:
            return self._capture_scene(device, output, shop_output, opening, active, panel_only)
        except PermissionError as error:
            if not opening or device != CaptureDevice.PC or getattr(error, "winerror", None) != 5:
                raise
            return dict(width=0, height=0, openingBlocked=True,
                        captureNote="PC 读取游戏画面被拒绝 (WinError 5) · 请检查窗口权限或导入截图")

    def _capture_scene(self, device, output, shop_output, opening, active, panel_only):
        from ..application.scene_capture import capture_board
        if opening:
            from ..application.opening_capture import PcClickDenied, capture_opening

        # Pin the reader for the whole transaction. Never reconnect to another
        # emulator/window between detecting the button and sending the click.
        with _CAPTURE_LOCK:
            first, hwnd, actual = self.capture_with_source(
                device, require_game=True, wait_for_foreground=True, log_reuse=not panel_only)
            reader = self._reader

            def click(x, y):
                if device == CaptureDevice.PC:
                    from maa.toolkit import Toolkit
                    if hwnd not in {w.hwnd for w in _pc_windows(Toolkit.find_desktop_windows())}:
                        raise RuntimeError("原游戏窗口已切换")
                    if client_size(hwnd) != (first.width(), first.height()):
                        raise RuntimeError("游戏窗口尺寸发生变化")
                    post = ctypes.WinDLL("user32", use_last_error=True).PostMessageW
                    post.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                    post.restype = wintypes.BOOL
                    point = (y << 16) | x
                    # Address only this Unity client. Never move the system cursor.
                    for message, buttons in ((0x200, 0), (0x201, 1), (0x202, 0)):
                        if not post(hwnd, message, buttons, point):
                            code = ctypes.get_last_error()
                            _LOG.warning("PC PostMessageW 失败 · 消息 %#x · 坐标 (%d, %d) · WinError %d",
                                         message, x, y, code)
                            if code == 5 and opening:
                                raise PcClickDenied("PC 游戏窗口拒绝后台点击") from ctypes.WinError(code)
                            raise ctypes.WinError(code)
                        if buttons:
                            sleep(.06)
                else:
                    reader.collapse_shop(x, y)

            def read():
                return reader(True, False)

            if opening:
                result = capture_opening(first, read, click, output, active, panel_only=panel_only)
            else:
                result = capture_board(first, read, click, output, shop_output)
            return dict(result, actual=actual)

    def _release(self, reason: str) -> None:
        if self._reader is None:
            return
        device = self._device
        self._reader = None
        self._failed_method = None
        self._pc_hwnd = None
        self._device = None
        _LOG.info("已释放 %s 截图控制器 · %s", DEVICE_LABELS[device], reason)

    def close(self, reason: str) -> None:
        with _CAPTURE_LOCK:
            self._pc_retry_at = 0.
            self._release(reason)


CAPTURE_SESSION = CaptureSession()


def capture_arknights(device: CaptureDevice, *, require_game: bool = True,
                      wait_for_foreground: bool = False) -> QImage:
    return CAPTURE_SESSION.capture(device, require_game=require_game,
                                   wait_for_foreground=wait_for_foreground, log_reuse=True)
