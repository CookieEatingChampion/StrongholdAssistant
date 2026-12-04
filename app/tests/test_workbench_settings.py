"""验证设备切换、托盘行为和重启时的任务收尾。"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from weishu_app.infrastructure import adb_capture, capture_devices, restart
from weishu_app.infrastructure.capture_devices import CaptureDevice
from weishu_app.infrastructure.paths import APP_DIR
from weishu_app.infrastructure.workbench_settings import WorkbenchSettings
from weishu_app.presentation import main_window


def main() -> None:
    assert adb_capture._ldplayer_addresses(
        "0,雷电模拟器,0,0,0,0,0\n2,名字,带逗号,30,40,1,123,456"
    ) == ["127.0.0.1:5559"]
    assert adb_capture._is_mumu_address("127.0.0.1:16416")
    assert not adb_capture._is_mumu_address("127.0.0.1:5555")
    native = SimpleNamespace(hwnd=7, class_name="UnityWndClass", window_name="明日方舟")
    emulator = SimpleNamespace(hwnd=8, class_name="Qt6QWindowIcon", window_name="明日方舟")
    assert capture_devices._pc_windows([emulator, native]) == [native]
    with patch.object(adb_capture, "capture_ldplayer") as capture:
        assert capture_devices.capture_arknights(CaptureDevice.LDPLAYER) is capture.return_value
    with patch.object(capture_devices, "capture_pc") as capture:
        assert capture_devices.capture_arknights(CaptureDevice.PC) is capture.return_value

    app = QApplication([])
    with patch.object(restart, "FROZEN", True), patch.object(restart, "QProcess") as process_type:
        process = process_type.return_value
        for result, expected in ((True, True), (False, False), ((True, 123), True), ((False, 0), False)):
            process.startDetached.return_value = result
            assert restart.start_workbench() is expected
        assert process.setProcessEnvironment.call_args.args[0].value("PYINSTALLER_RESET_ENVIRONMENT") == "1"
    app.setQuitOnLastWindowClosed(False)
    path = Path(APP_DIR) / "debug" / f"test-workbench-{uuid4().hex}.ini"
    try:
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), patch.object(
            QSystemTrayIcon, "show"
        ):
            window = main_window.MainWindow(settings=WorkbenchSettings(path))
        tray = window.tray
        assert tray is not None
        assert {"显示主窗口", "设置", "重启", "退出"} <= {
            action.text() for action in tray.contextMenu().actions()
        }
        window.show()
        window._open_settings()
        assert window.stack.currentWidget() is window.settings_page
        for device in (CaptureDevice.LDPLAYER, CaptureDevice.PC):
            combo = window.settings_page.device
            combo.setCurrentIndex(combo.findData(device.value))
            assert window.analysis.capture_device == device
            assert WorkbenchSettings(path).capture_device == device

        with patch.object(tray, "isVisible", return_value=True):
            window.showMinimized()
            app.processEvents()
            assert not window.isVisible()
            window._tray_activated(QSystemTrayIcon.Trigger)
            assert window.isVisible() and not window.isMinimized()
            window.settings_page.to_tray.setChecked(False)
            window.showMinimized()
            app.processEvents()
            assert window.isVisible() and window.isMinimized()
        assert not WorkbenchSettings(path).minimize_to_tray

        closed = Mock()
        window.exit_requested.connect(closed)
        with patch.object(main_window, "start_workbench", return_value=True) as launch, patch.object(
            window.analysis, "background_active", side_effect=[True, False, False]
        ):
            window.settings_page.restart.click()
            launch.assert_not_called()
            window._close_when_idle()
            launch.assert_called_once_with()
            closed.assert_called_once_with()
    finally:
        path.unlink(missing_ok=True)
    print("设备持久化、托盘最小化与恢复、重启等待后台任务测试通过")


if __name__ == "__main__":
    main()
