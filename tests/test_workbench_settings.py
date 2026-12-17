"""验证设备切换、托盘行为和重启时的任务收尾。"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from maa.toolkit import Toolkit

from weishu_app.infrastructure import adb_capture, capture_devices, restart
from weishu_app.infrastructure.capture_devices import CaptureDevice
from weishu_app.infrastructure.maa_runtime import GameNotForeground
from weishu_app.infrastructure.paths import APP_DIR
from weishu_app.infrastructure.workbench_settings import WorkbenchSettings
from weishu_app.presentation import main_window


def test_shared_screenshots() -> None:
    session = capture_devices.CaptureSession()
    frame = object()
    ldplayer_reader = Mock(side_effect=[frame, GameNotForeground("game temporarily hidden"),
                                       RuntimeError("connection lost")])
    renewed_reader = Mock(return_value=frame)
    pc_reader = Mock(return_value=frame)
    with patch.object(capture_devices, "CAPTURE_SESSION", session), patch.object(
        adb_capture, "connect_ldplayer", side_effect=[(frame, ldplayer_reader), (frame, renewed_reader)]
    ) as ldplayer, patch.object(capture_devices, "_connect_pc", return_value=(frame, pc_reader, 7)) as pc:
        assert capture_devices.capture_arknights(CaptureDevice.LDPLAYER, require_game=False) is frame
        ldplayer.assert_called_once_with(require_game=False, continuous=True)
        assert session.capture(CaptureDevice.LDPLAYER, log_reuse=True) is frame
        ldplayer_reader.assert_called_once_with(True, False)
        try:
            session.capture(CaptureDevice.LDPLAYER)
        except GameNotForeground:
            pass
        else:
            raise AssertionError("a background game must still be detected as such")
        assert ldplayer.call_count == 1
        assert session.capture(CaptureDevice.LDPLAYER) is frame
        assert ldplayer.call_count == 2
        assert session.capture(CaptureDevice.PC) is frame
        assert capture_devices.capture_arknights(CaptureDevice.PC, wait_for_foreground=True) is frame
        pc.assert_called_once_with(wait_for_foreground=False, pc_hwnd=None)
        pc_reader.assert_called_once_with(True, True)
        assert session.capture(CaptureDevice.PC, pc_hwnd=7) is frame
        assert pc.call_count == 1
        pc.return_value = (frame, pc_reader, 8)
        assert session.capture(CaptureDevice.PC, pc_hwnd=8) is frame
        assert pc.call_count == 2
        pc.assert_called_with(wait_for_foreground=False, pc_hwnd=8)
        session.close("test finished")
        assert session._reader is None and session._pc_hwnd is None


def main() -> None:
    assert adb_capture._ldplayer_addresses(
        "0,雷电模拟器,0,0,0,0,0\n2,名字,带逗号,30,40,1,123,456"
    ) == ["127.0.0.1:5559"]
    assert adb_capture._is_mumu_address("127.0.0.1:16416")
    assert adb_capture._is_mumu_address("localhost:16385")
    assert adb_capture._is_mumu_address("127.0.0.1:16417")
    assert not adb_capture._is_mumu_address("127.0.0.1:5555")
    adb = Path("adb.exe")
    with patch.object(adb_capture, "_installed_tool", return_value=adb), patch.object(
        Toolkit, "find_adb_devices"
    ) as discover, patch.object(adb_capture, "_local_port_open") as listening, patch.object(
        adb_capture, "_connect_adb"
    ) as connect:
        discover.return_value = [SimpleNamespace(address="localhost:16385", config={"extras": {}})]
        listening.return_value = False
        adb_capture.capture_mumu()
        assert connect.call_args.args[1] == [("localhost:16385", {"extras": {}})]
        listening.assert_called_once_with(16384)

        discover.return_value = [SimpleNamespace(address="127.0.0.1:16384", config={})]
        listening.side_effect = lambda port: port == 16385
        adb_capture.connect_mumu(continuous=True)
        assert connect.call_args.args[1] == [("127.0.0.1:16384", {}), ("127.0.0.1:16385", {})]

        discover.side_effect = RuntimeError("toolkit discovery failed")
        adb_capture.connect_mumu()
        assert connect.call_args.args[1] == [("127.0.0.1:16385", {})]
    native = SimpleNamespace(hwnd=7, class_name="UnityWndClass", window_name="明日方舟")
    emulator = SimpleNamespace(hwnd=8, class_name="Qt6QWindowIcon", window_name="明日方舟")
    assert capture_devices._pc_windows([emulator, native]) == [native]
    test_shared_screenshots()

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
