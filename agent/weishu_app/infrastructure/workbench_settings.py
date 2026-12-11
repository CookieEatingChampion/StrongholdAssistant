"""工作台的本机设置，源码和 Windows 分发版共用。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

from .capture_devices import CaptureDevice
from .paths import config_file


class WorkbenchSettings:
    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            path = config_file("settings.ini")
        self._settings = QSettings(str(path), QSettings.IniFormat)
        self.has_saved_device = self._settings.contains("capture/device")
        value = self._settings.value("capture/device", CaptureDevice.MUMU.value, type=str)
        try:
            self.capture_device = CaptureDevice(value)
        except ValueError:
            self.capture_device = CaptureDevice.MUMU
        self.minimize_to_tray = self._settings.value("window/minimize_to_tray", True, type=bool)

    def save(self, *, device: CaptureDevice, minimize_to_tray: bool) -> None:
        self._settings.setValue("capture/device", device.value)
        self._settings.setValue("window/minimize_to_tray", minimize_to_tray)
        self._settings.sync()
        if self._settings.status() != QSettings.NoError:
            raise OSError(f"无法写入设置：{self._settings.fileName()}")
        self.capture_device = device
        self.minimize_to_tray = minimize_to_tray
        self.has_saved_device = True
