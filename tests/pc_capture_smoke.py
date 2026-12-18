"""Windows 桌面手动冒烟测试。只采集本进程创建的目标窗口，不读写截图文件。"""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import Qt
from weishu_app.infrastructure.capture_devices import CaptureSession, CaptureDevice, prepare_maa


def main():
    prepare_maa()
    from maa.toolkit import Toolkit

    app = QApplication([])
    target, cover = QWidget(), QWidget()
    cover.setWindowFlag(Qt.WindowStaysOnTopHint)
    for widget, color in ((target, "#22cc44"), (cover, "#cc2244")):
        widget.setWindowTitle("StrongholdAssistant 窗口截图测试")
        widget.setAttribute(Qt.WA_ShowWithoutActivating)
        widget.setGeometry(120, 120, 480, 270)
        widget.setStyleSheet(f"background: {color}")
        widget.show()
    cover.raise_()
    hwnd = int(target.winId())
    window = SimpleNamespace(hwnd=hwnd, class_name="UnityWndClass", window_name="明日方舟")
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    user.WindowFromPoint.restype = wintypes.HWND
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    session = CaptureSession()
    def pump(seconds):
        end = monotonic() + seconds
        while monotonic() < end:
            app.processEvents()
            sleep(.01)

    def read():
        frame, source = session.capture_with_window(CaptureDevice.PC)
        assert source == hwnd
        color = frame.pixelColor(frame.width() // 2, frame.height() // 2)
        assert color.green() > color.red() + 60, color.name()
        return color.name()

    try:
        with patch.object(Toolkit, "find_desktop_windows", return_value=[window]), ThreadPoolExecutor(1) as pool:
            pump(.5)
            rect = wintypes.RECT()
            user.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
            point = wintypes.POINT((rect.left + rect.right)//2, (rect.top + rect.bottom)//2)
            for method in ("FramePool", "PrintWindow"):
                session.pc_method = method
                assert user.GetForegroundWindow() != hwnd
                assert user.WindowFromPoint(point) == int(cover.winId()), "测试窗口未被遮挡"
                job = pool.submit(read)
                while not job.done():
                    pump(.05)
                print(method, job.result(), flush=True)
            # 按正式版日志重放 WGC 成功、切换失败、切回 WGC 的过程。
            session.pc_method = "FramePool"
            job = pool.submit(read)
            while not job.done():
                pump(.05)
            job.result()
            with patch("weishu_app.infrastructure.capture_devices._connect_pc",
                       side_effect=RuntimeError("模拟连接失败")) as connect:
                session.pc_method = "PrintWindow"
                failed = pool.submit(read)
                while not failed.done():
                    pump(.05)
                assert isinstance(failed.exception(), RuntimeError)
                session.pc_method = "FramePool"
                job = pool.submit(read)
                while not job.done():
                    pump(.05)
                print("WGC retained", job.result(), flush=True)
                connect.assert_called_once()
            session.pc_method = "PrintWindow"
            # 强制 MAA 连接失败，验证 Windows 直接取图路径和后续复用。
            pool.submit(session.close, "断开 MAA").result()
            with patch("maa.controller.Win32Controller") as controller:
                controller.return_value.post_connection.return_value.wait.return_value.succeeded = False
                for _ in range(2):
                    job = pool.submit(read)
                    while not job.done():
                        pump(.05)
                    print("Native PrintWindow", job.result(), flush=True)
                assert controller.return_value.post_connection.call_count == 3
            pool.submit(session.close, "测试完成").result()
    finally:
        cover.close()
        target.close()


if __name__ == "__main__":
    main()
