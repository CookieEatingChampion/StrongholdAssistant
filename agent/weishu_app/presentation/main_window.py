"""应用窗口、全局样式与页面导航。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QHBoxLayout, QMainWindow, QMenu, QMessageBox,
                               QStackedWidget, QSystemTrayIcon, QWidget)

from ..infrastructure.game_catalog import Game
from ..infrastructure.paths import APP_NAME, ASSETS
from ..infrastructure.restart import start_workbench
from ..infrastructure.workbench_settings import WorkbenchSettings
from .analysis_page import AnalysisPage
from .preferences import OperatorPreferences
from .recommendation_page import RecommendPage
from .settings_page import SettingsPage
from .shop_highlight import ShopHighlight
from .sidebar import Sidebar
from .simulator_page import SimulatorPage


APP_QSS = """
* { font-family: "Microsoft YaHei", "SimHei", sans-serif; }
QMainWindow, QWidget#Root { background:#0b0f14; }
QLabel { color:#c9d4e0; }
QComboBox, QLineEdit, QPushButton {
    background:#151c25; border:1px solid #26303c; border-radius:6px;
    color:#d6e2ee; padding:4px 8px; font-size:12px;
}
QComboBox:hover, QPushButton:hover { border-color:#3d78c9; }
QPushButton:pressed { background:#1d2937; }
QPushButton#ToggleTool:checked { background:#1b344d; border-color:#4684c4; color:#e8f0f8; }
QPushButton#MapShot {
    background:#14202d; border:1px solid #2f4f73; color:#8fd3ff; font-size:12px;
}
QPushButton#MapShot:hover { background:#1a2c3f; border-color:#4f8fe0; }
QCheckBox { color:#c9d4e0; font-size:12px; }
QCheckBox::indicator { width:14px; height:14px; border-radius:3px;
    border:1px solid #35414f; background:#151c25; }
QCheckBox::indicator:checked { background:#3d78c9; border-color:#3d78c9; }
QListWidget {
    background:#0e141b; border:1px solid #1d262f; border-radius:8px;
    outline:none; padding:4px; color:#c9d4e0;
}
QListWidget::item { border-radius:6px; padding:2px; }
QListWidget::item:selected { background:#1b2a3a; }
QScrollArea { background:transparent; }
QScrollBar:vertical { background:#0e141b; width:8px; }
QScrollBar::handle:vertical { background:#2a3644; border-radius:4px; min-height:24px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; }
QFrame#Card { background:#0f161e; border:1px solid #1d262f; border-radius:10px; }
QToolTip { background:#101822; color:#d6e2ee; border:1px solid #2a3644;
           padding:6px; font-size:12px; }
"""


class MainWindow(QMainWindow):
    exit_requested = Signal()

    def __init__(self, *, settings: WorkbenchSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(Path(ASSETS) / "chibi-portrait-icon-compact.ico")))
        self.setMinimumSize(1180, 680)
        self.resize(self.minimumSize())
        self.game = Game()
        self.preferences = OperatorPreferences(parent=self)
        self.settings = settings if settings is not None else WorkbenchSettings()
        self.tray: QSystemTrayIcon | None = None
        self._restart_on_close = False
        self._close_timer = QTimer(self, interval=150)
        self._close_timer.timeout.connect(self._close_when_idle)

        root = QWidget(objectName="Root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar()
        layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.sim = SimulatorPage(self.game, preferences=self.preferences)
        self.analysis = AnalysisPage(self.game, preferences=self.preferences)
        self.rec = RecommendPage(self.game, self.analysis)
        self.settings_page = SettingsPage(self.settings, QSystemTrayIcon.isSystemTrayAvailable())
        self.shop_highlight = ShopHighlight(
            self, lambda: self.settings.capture_device, self.sim.highlight_targets,
            {operator.charId: operator.name for operator in self.game.operators.values()},
        )
        self.sim.btn_highlight.toggled.connect(self.shop_highlight.set_running)
        self.shop_highlight.status_changed.connect(self.sim.set_highlight_status)
        self.stack.addWidget(self.sim)
        self.stack.addWidget(self.analysis)
        self.stack.addWidget(self.rec)
        self.stack.addWidget(self.settings_page)
        layout.addWidget(self.stack, 1)

        self.sidebar.current_changed.connect(self._switch)
        self.settings_page.device_changed.connect(self._refresh_capture_device)
        self.settings_page.restart_requested.connect(self.request_restart)
        self.analysis.opening_synced.connect(self.sim.apply_opening)
        self._refresh_capture_device()
        self._build_tray()

    def _switch(self, i: int) -> None:
        if i == 2:
            self.rec.refresh()
        self.stack.setCurrentIndex(i)
        self.sidebar.set_index(i)

    def _refresh_capture_device(self) -> None:
        self.analysis.set_capture_device(self.settings.capture_device)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self.windowIcon(), self)
        tray.setToolTip(APP_NAME)
        menu = QMenu(self)
        menu.addAction("显示主窗口", self.restore_window)
        menu.addAction("设置", self._open_settings)
        menu.addSeparator()
        menu.addAction("重启", self.request_restart)
        menu.addAction("退出", self.close)
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_activated)
        self.tray = tray
        tray.show()

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.restore_window()

    def restore_window(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def _open_settings(self) -> None:
        self._switch(self.stack.indexOf(self.settings_page))
        self.restore_window()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self._hide_minimized_window)

    def _hide_minimized_window(self) -> None:
        if (self.isMinimized() and self.settings.minimize_to_tray
                and self.tray is not None and self.tray.isVisible()):
            self.hide()

    def request_restart(self) -> None:
        self._restart_on_close = True
        self.close()

    def _close_when_idle(self) -> None:
        if not self._background_active():
            self._close_timer.stop()
            self.close()

    def closeEvent(self, event) -> None:
        self.sim.btn_highlight.setChecked(False)
        if self._background_active():
            event.ignore()
            self.settings_page.status.setText("等待本次截图或识别结束…")
            self._close_timer.start()
            return
        self._close_timer.stop()
        if self._restart_on_close:
            self._restart_on_close = False
            if not start_workbench():
                event.ignore()
                self.restore_window()
                QMessageBox.warning(self, "重启失败", "未能启动工作台，请稍后重试。")
                return
        if self.tray is not None:
            self.tray.hide()
        super().closeEvent(event)
        self.exit_requested.emit()

    def _background_active(self) -> bool:
        return (self.analysis.background_active() or self.settings_page.background_active()
                or self.shop_highlight.background_active())
