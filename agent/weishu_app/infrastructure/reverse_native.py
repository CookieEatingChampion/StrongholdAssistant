"""Foreground Win32 gestures in unscaled physical client coordinates. No capture."""
import ctypes
from ctypes import wintypes
from time import sleep


def send(hwnd, gesture, method, op, speed, check_window, *, single_click=False):
    user = ctypes.WinDLL("user32", use_last_error=True)
    window = wintypes.HWND(hwnd)
    post = method == "PostMessageWithCursorPos"
    start, end = gesture["start"], gesture["end"]
    origin = wintypes.POINT()
    if not user.GetCursorPos(ctypes.byref(origin)):
        raise ctypes.WinError(ctypes.get_last_error())
    position = start
    held = False

    def message(code, buttons):
        x, y = position
        if not user.PostMessageW(window, code, buttons, (y << 16) | x):
            raise ctypes.WinError(ctypes.get_last_error())

    def move(point):
        nonlocal position
        check_window(hwnd, gesture, dragging=held)
        pixel = wintypes.POINT(*point)
        if not user.ClientToScreen(window, ctypes.byref(pixel)) or not user.SetCursorPos(pixel.x, pixel.y):
            raise ctypes.WinError(ctypes.get_last_error())
        position = point
        if post:
            message(0x0200, int(held))  # WM_MOUSEMOVE

    def button(down):
        nonlocal held
        if post:
            message(0x0201 if down else 0x0202, int(down))
        else:
            user.mouse_event(0x0002 if down else 0x0004, 0, 0, 0, 0)
        held = down

    try:
        move(start)
        purchase = op in ("buy", "reward")
        sleep(.008 if purchase else .012)
        if end is None:
            for index in range(2 if purchase and not single_click else 1):
                if index:
                    sleep(.040)
                check_window(hwnd, gesture)
                button(True)
                sleep(.020 if purchase else .025)
                button(False)
            if not purchase:
                sleep(.012)
            return
        check_window(hwnd, gesture)
        button(True)
        speed = max(.5, min(3., float(speed))) if op == "equip" else 1.
        sleep(.08 / speed)
        for i in range(1, 13):
            move(tuple(round(a + (b-a)*i/12) for a, b in zip(start, end)))
            # The board zooms as soon as the pointer leaves the source cell.
            sleep((.16 if i == 2 else .022) / speed)
        sleep(.20 / speed)
    finally:
        if held:
            button(False)
        if post:
            sleep(.016)
            user.SetCursorPos(origin.x, origin.y)
