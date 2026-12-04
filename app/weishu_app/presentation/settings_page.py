"""截图设备和窗口行为设置。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..infrastructure import capture_devices
from ..infrastructure.capture_devices import CaptureDevice, DEVICE_LABELS
from ..infrastructure.workbench_settings import WorkbenchSettings


_DEVICE_HELP = {
    CaptureDevice.MUMU: "在 MuMu 中开启 ADB 调试。截图测试会预览当前安卓画面，支持后台截图。",
    CaptureDevice.LDPLAYER: "开启 ADB 本地连接并重启雷电。截图测试会预览当前安卓画面，支持后台截图。",
    CaptureDevice.PC: "启动明日方舟 Windows 客户端。若后台截图不可用，点击后切回游戏窗口并保持可见。",
}


class SettingsPage(QWidget):
    device_changed = Signal()
    restart_requested = Signal()
    _test_finished = Signal(object, str)

    def __init__(self, settings: WorkbenchSettings, tray_available: bool, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._test_pool = QThreadPool(self)
        self._test_pool.setMaxThreadCount(1)
        self._test_finished.connect(self._finish_capture_test, Qt.QueuedConnection)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)
        title = QLabel("设置")
        title.setStyleSheet("font-size:15px;font-weight:700;color:#e8f0f8;")
        layout.addWidget(title)

        card = QFrame(objectName="Card")
        controls = QVBoxLayout(card)
        controls.setContentsMargins(14, 14, 14, 14)
        controls.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(QLabel("快捷截图设备"))
        self.device = QComboBox()
        for choice, label in DEVICE_LABELS.items():
            self.device.addItem(label, choice.value)
        self.device.setCurrentIndex(self.device.findData(settings.capture_device.value))
        row.addWidget(self.device)
        self.test_capture = QPushButton("截图测试")
        self.test_capture.clicked.connect(self._start_capture_test)
        row.addWidget(self.test_capture)
        self.capture_status = QLabel()
        self.capture_status.setTextFormat(Qt.PlainText)
        self.capture_status.setWordWrap(True)
        self.capture_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.capture_status, 1)
        controls.addLayout(row)
        self.device_help = QLabel(_DEVICE_HELP[settings.capture_device])
        self.device_help.setWordWrap(True)
        controls.addWidget(self.device_help)

        self.to_tray = QCheckBox("最小化时隐藏到系统托盘")
        self.to_tray.setChecked(settings.minimize_to_tray)
        self.to_tray.setEnabled(tray_available)
        if not tray_available:
            self.to_tray.setToolTip("当前桌面会话无可用的系统托盘")
        controls.addWidget(self.to_tray)
        layout.addWidget(card)

        actions = QHBoxLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        self.restart = QPushButton("重启工作台")
        self.restart.setToolTip("重启后保留设置，当前棋盘和未保存的开局分析会清空")
        self.restart.clicked.connect(self.restart_requested)
        actions.addWidget(self.restart)
        layout.addLayout(actions)
        layout.addStretch(1)

        self.device.currentIndexChanged.connect(self._device_changed)
        self.to_tray.toggled.connect(self._save)

    def _device_changed(self) -> None:
        self.capture_status.clear()
        self._save()

    def background_active(self) -> bool:
        return not self.test_capture.isEnabled() or self._test_pool.activeThreadCount() > 0

    def _start_capture_test(self) -> None:
        device = self.settings.capture_device
        self.device.setEnabled(False)
        self.test_capture.setEnabled(False)
        self.capture_status.setText("正在截图，可切回 PC 游戏窗口…"
                                    if device == CaptureDevice.PC else "正在连接 ADB 并截图…")
        emit = self._test_finished.emit

        def run() -> None:
            try:
                image = capture_devices.capture_arknights(
                    device, require_game=False, wait_for_foreground=True)
                if image.isNull():
                    raise RuntimeError("设备返回了空画面")
            except Exception as exc:
                emit(None, str(exc))
            else:
                emit(image, "")

        self._test_pool.start(run)

    @Slot(object, str)
    def _finish_capture_test(self, image: QImage | None, error: str) -> None:
        self.device.setEnabled(True)
        self.test_capture.setEnabled(True)
        if image is None:
            self.capture_status.setText(f"截图失败：{error}")
            return
        self.capture_status.setText(f"截图成功 · {image.width()} × {image.height()}")
        preview = QDialog(self)
        preview.setAttribute(Qt.WA_DeleteOnClose)
        preview.setWindowTitle(f"截图测试 · {DEVICE_LABELS[self.settings.capture_device]}")
        layout = QVBoxLayout(preview)
        picture = QLabel()
        pixmap = QPixmap.fromImage(image)
        room = self.screen().availableGeometry().size() - QSize(96, 120)
        limit = QSize(min(room.width(), 960), min(room.height(), 620))
        if pixmap.width() > limit.width() or pixmap.height() > limit.height():
            pixmap = pixmap.scaled(limit, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        picture.setPixmap(pixmap)
        layout.addWidget(picture)
        preview.show()

    def _save(self) -> None:
        device = CaptureDevice(self.device.currentData())
        try:
            self.settings.save(device=device, minimize_to_tray=self.to_tray.isChecked())
        except OSError as exc:
            self.status.setText(str(exc))
            self.device.blockSignals(True)
            self.to_tray.blockSignals(True)
            self.device.setCurrentIndex(self.device.findData(self.settings.capture_device.value))
            self.to_tray.setChecked(self.settings.minimize_to_tray)
            self.to_tray.blockSignals(False)
            self.device.blockSignals(False)
            return
        self.device_help.setText(_DEVICE_HELP[device])
        self.status.setText("已保存")
        self.device_changed.emit()
