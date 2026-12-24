"""Two-phase PC input: only a freshly located action may be committed once."""
import ctypes
from time import monotonic, sleep

from .capture_devices import _CAPTURE_LOCK, _connect_pc, _wait_for_pc_window
from .reverse_points import locate
from .window_capture import client_size

_pending = None


def _check_window(hwnd, gesture, *, dragging=False):
    if _wait_for_pc_window({hwnd}, 0) != hwnd:
        raise RuntimeError("游戏已失去焦点，取消操作")
    if client_size(hwnd) != (gesture["width"], gesture["height"]):
        raise RuntimeError("游戏窗口尺寸已变化，请重新定位")
    key = ctypes.WinDLL("user32").GetAsyncKeyState
    if key(27) & 0x8000 or (not dragging and key(1) & 0x8000):
        raise RuntimeError("Esc 或鼠标左键已按下，取消操作")


def _drag_coin(controller, hwnd, gesture):
    x, y = gesture["start"]
    ex, ey = gesture["end"]

    def wait(job, phase):
        if not job.wait().succeeded:
            raise RuntimeError(f"Maa 拖动装备失败 · {phase}")

    wait(controller.post_touch_down(x, y), "按下")
    try:
        sleep(.08)
        for i in range(1, 21):
            _check_window(hwnd, gesture, dragging=True)
            wait(controller.post_touch_move(round(x+(ex-x)*i/20), round(y+(ey-y)*i/20)), "移动")
            # Allow the bench to expand after the first visible motion.
            sleep(.16 if i == 3 else .014)
        sleep(.20)  # Hold over the unit until the equipment slots appear.
    finally:
        wait(controller.post_touch_up(), "松开")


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
            gesture = locate(frame, request["op"], request["slot"], request.get("benchTiers"),
                             request.get("targets"), request.get("loose"), request.get("fieldTiers"))
            _check_window(hwnd, gesture)
            _pending = (request["id"], monotonic(), hwnd, reader.input_controller, gesture, request["op"])
            return dict(gesture, ticket=request["id"])

        if request["action"] != "reverseExecute" or not pending or pending[0] != request["ticket"]:
            raise RuntimeError("定位已失效，请重新执行")
        _, created, hwnd, controller, gesture, op = pending
        if monotonic() - created > 1.5:
            raise RuntimeError("定位已过期，未发送输入")
        _check_window(hwnd, gesture)
        start, end = gesture["start"], gesture["end"]
        for x, y in (start, end) if end else (start,):
            if not (0 <= x < gesture["width"] and 0 <= y < gesture["height"]):
                raise ValueError("目标超出游戏客户区")
        if op in ("equip", "discard"):
            _drag_coin(controller, hwnd, gesture)
            return True
        if op in ("buy", "reward"):
            if not controller.post_click(*start).wait().succeeded:
                raise RuntimeError("Maa 购买第一次点击失败，已取消第二次点击")
            sleep(.08)
            _check_window(hwnd, gesture)
        job = controller.post_swipe(*start, *end, 500) if end else controller.post_click(*start)
        if not job.wait().succeeded:
            raise RuntimeError("Maa 鼠标操作失败，请检查窗口权限或切换控制方式")
        return True
