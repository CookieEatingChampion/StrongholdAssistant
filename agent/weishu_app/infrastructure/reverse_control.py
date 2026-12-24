"""Two-phase PC input: only a freshly located action may be committed once."""
import ctypes
from time import monotonic

from .capture_devices import _CAPTURE_LOCK, _connect_pc, _wait_for_pc_window
from .reverse_points import locate
from .window_capture import client_size

_pending = None


def _check_window(hwnd, gesture):
    if _wait_for_pc_window({hwnd}, 0) != hwnd:
        raise RuntimeError("游戏已失去焦点，取消操作")
    if client_size(hwnd) != (gesture["width"], gesture["height"]):
        raise RuntimeError("游戏窗口尺寸已变化，请重新定位")
    key = ctypes.WinDLL("user32").GetAsyncKeyState
    if key(27) & 0x8000 or key(1) & 0x8000:
        raise RuntimeError("Esc 或鼠标左键已按下，取消操作")


def reverse_request(request):
    global _pending
    with _CAPTURE_LOCK:
        pending, _pending = _pending, None
        if request["action"] == "reverseLocate":
            method = request["method"]
            if method not in ("Seize", "PostMessageWithCursorPos"):
                raise ValueError("未知 Maa 鼠标控制方式")
            frame, reader, hwnd = _connect_pc(pc_hwnd=request["hwnd"],
                                              method_name=request["pcMethod"], mouse_method=method)
            if hwnd != request["hwnd"]:
                raise RuntimeError("游戏窗口已切换，请重新执行")
            gesture = locate(frame, request["op"], request["slot"])
            _check_window(hwnd, gesture)
            _pending = (request["id"], monotonic(), hwnd, reader.input_controller, gesture)
            return dict(gesture, ticket=request["id"])

        if request["action"] != "reverseExecute" or not pending or pending[0] != request["ticket"]:
            raise RuntimeError("定位已失效，请重新执行")
        _, created, hwnd, controller, gesture = pending
        if monotonic() - created > 1.5:
            raise RuntimeError("定位已过期，未发送输入")
        _check_window(hwnd, gesture)
        start, end = gesture["start"], gesture["end"]
        for x, y in (start, end) if end else (start,):
            if not (0 <= x < gesture["width"] and 0 <= y < gesture["height"]):
                raise ValueError("目标超出游戏客户区")
        job = controller.post_swipe(*start, *end, 500) if end else controller.post_click(*start)
        if not job.wait().succeeded:
            raise RuntimeError("Maa 鼠标操作失败，请检查窗口权限或切换控制方式")
        return True
