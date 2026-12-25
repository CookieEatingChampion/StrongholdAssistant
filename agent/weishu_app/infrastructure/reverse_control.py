"""Two-phase PC input: only a freshly located action may be committed once."""
import ctypes
from ctypes import wintypes
from time import monotonic, sleep

from .capture_devices import _CAPTURE_LOCK, _connect_pc, _wait_for_pc_window
from .reverse_points import locate, replacement_point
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


def _afa_sell(hwnd, gesture, keys):
    # AFA OneClickSell performs its own click. Position the real cursor only.
    user = ctypes.WinDLL("user32")
    point = wintypes.POINT(*gesture["start"])
    if not user.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(point)) or not user.SetCursorPos(point.x, point.y):
        raise RuntimeError("AFA 鼠标定位失败")
    sleep(.045)
    _check_window(hwnd, gesture)
    cursor = wintypes.POINT()
    if not user.GetCursorPos(ctypes.byref(cursor)) or (cursor.x, cursor.y) != (point.x, point.y):
        raise RuntimeError("鼠标已离开目标，未发送 AFA 按键")
    if any(user.GetAsyncKeyState(k) & 0x8000 for k in {16, 17, 18, 91, 92, *keys}):
        raise RuntimeError("正在按键，取消 AFA 操作")
    pressed = []
    try:
        for key in keys:
            user.keybd_event(key, user.MapVirtualKeyW(key, 0), 0, 0)
            pressed.append(key)
        sleep(.035)
    finally:
        for key in reversed(pressed):
            user.keybd_event(key, user.MapVirtualKeyW(key, 0), 2, 0)


def _drag_coin(controller, hwnd, gesture, speed=1):
    x, y = gesture["start"]
    ex, ey = gesture["end"]

    def wait(job, phase):
        if not job.wait().succeeded:
            raise RuntimeError(f"Maa 拖动装备失败 · {phase}")

    wait(controller.post_touch_down(x, y), "按下")
    try:
        sleep(.08 / speed)
        for i in range(1, 21):
            _check_window(hwnd, gesture, dragging=True)
            wait(controller.post_touch_move(round(x+(ex-x)*i/20), round(y+(ey-y)*i/20)), "移动")
            # Allow the bench to expand after the first visible motion.
            sleep((.16 if i == 3 else .014) / speed)
        sleep(.20 / speed)  # Hold over the unit until the equipment slots appear.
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
            worn = request.get("worn", [])
            if request["op"] == "give" and len(worn) == 2:
                if not any(n not in ("灵巧涡轮手套", "精准狙击镜", "未识别装备") for n in worn):
                    raise ValueError("没有可替换的装备")
            _pending = (request["id"], monotonic(), hwnd, reader, gesture, request["op"], worn)
            return dict(gesture, ticket=request["id"])

        if request["action"] != "reverseExecute" or not pending or pending[0] != request["ticket"]:
            raise RuntimeError("定位已失效，请重新执行")
        _, created, hwnd, reader, gesture, op, worn = pending
        controller = reader.input_controller
        if monotonic() - created > 1.5:
            raise RuntimeError("定位已过期，未发送输入")
        _check_window(hwnd, gesture)
        start, end = gesture["start"], gesture["end"]
        for x, y in (start, end) if end else (start,):
            if not (0 <= x < gesture["width"] and 0 <= y < gesture["height"]):
                raise ValueError("目标超出游戏客户区")
        if op in ("sell", "discard") and request.get("keys"):
            _afa_sell(hwnd, gesture, request["keys"])
            return True
        if op in ("equip", "discard", "give"):
            speed = max(.5, min(3., float(request.get("speed", 1)))) if op == "equip" else 1
            _drag_coin(controller, hwnd, gesture, speed)
            if op == "give" and len(worn) == 2:
                for _ in range(8):
                    sleep(.12)
                    _check_window(hwnd, gesture)
                    frame = reader(True, False)
                    if (frame.width(), frame.height()) != (gesture["width"], gesture["height"]):
                        raise RuntimeError("游戏尺寸已变化，取消替换")
                    point = replacement_point(frame, worn)
                    if point is not None:
                        _check_window(hwnd, gesture)
                        if not controller.post_click(*point).wait().succeeded:
                            raise RuntimeError("点击销毁并替换失败")
                        break
                else:
                    raise RuntimeError("未确认替换弹窗或原装备，未点击销毁")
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
