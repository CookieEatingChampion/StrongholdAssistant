"""地图截图浮层与预览按钮。"""
from __future__ import annotations

import os

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout


_SHOT_CACHE: dict[str, QPixmap] = {}
_SHOT_MAX_W, _SHOT_MAX_H = 620, 380


def _shot_pixmap(path: str) -> QPixmap:
    """按路径缓存截图；只留最近 3 张，30 张全缓存太占内存。"""
    pm = _SHOT_CACHE.get(path)
    if pm is None:
        pm = QPixmap(path)
        _SHOT_CACHE[path] = pm
        while len(_SHOT_CACHE) > 3:
            _SHOT_CACHE.pop(next(iter(_SHOT_CACHE)))
    return pm


class ShotPreview(QFrame):
    """无边框浮层：显示当前地图的游戏内截图。

    用 Qt.ToolTip 让它压在窗口上方且不抢焦点；WA_TransparentForMouseEvents
    让鼠标穿透，避免浮层挡住按钮、导致 hover 反复进出闪烁。
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName("ShotPreview")
        self.setStyleSheet(
            "#ShotPreview{background:transparent;border:none;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 7, 7, 6)
        lay.setSpacing(5)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignCenter)
        self.pic.setStyleSheet("background:transparent;")
        self.cap = QLabel()
        self.cap.setAlignment(Qt.AlignCenter)
        self.cap.setStyleSheet("background:transparent;color:#93a0b0;font-size:11px;")
        lay.addWidget(self.pic)
        lay.addWidget(self.cap)

    def paintEvent(self, event):
        """自己画底：WA_TranslucentBackground 下 QSS 背景不一定可靠。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#344356"), 1))
        p.setBrush(QColor("#0c1219"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

    def _place(self, anchor: QRect) -> None:
        """贴在按钮下方；超出屏幕就往上翻 / 往左挪。"""
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = min(anchor.left(), area.right() - 8 - self.width())
        y = anchor.bottom() + 8
        if y + self.height() > area.bottom() - 8:
            y = anchor.top() - 8 - self.height()
        self.move(max(area.left() + 8, x), max(area.top() + 8, y))
        self.show()
        self.raise_()

    def show_shot(self, path: str, anchor: QRect, caption: str = "") -> None:
        pm = _shot_pixmap(path)
        if pm.isNull():
            self.show_missing(anchor, caption)
            return
        pm = pm.scaled(_SHOT_MAX_W, _SHOT_MAX_H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.pic.setStyleSheet("background:transparent;")
        self.pic.setFixedSize(pm.size())
        self.pic.setPixmap(pm)
        self.cap.setText(caption)
        self.cap.setVisible(bool(caption))
        self._place(anchor)

    def show_missing(self, anchor: QRect, caption: str = "") -> None:
        self.pic.setPixmap(QPixmap())
        self.pic.setFixedSize(320, 120)
        self.pic.setStyleSheet("background:transparent;color:#6f7c8c;font-size:12px;")
        self.pic.setText("该地图暂无游戏内截图")
        self.cap.setText(caption)
        self.cap.setVisible(bool(caption))
        self._place(anchor)


class MapShotButton(QPushButton):
    """「查看游戏内地图」：鼠标悬浮时弹出当前地图的游戏内截图。"""

    def __init__(self, text: str = "查看游戏内地图", parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName("MapShot")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(26)
        self._path = ""
        self._caption = ""
        self._preview = ShotPreview(self)

    def set_shot(self, path: str = "", caption: str = "") -> None:
        """切换地图时更新截图与说明；浮层开着就顺手收掉。"""
        self._path = path or ""
        self._caption = caption
        self._preview.hide()

    def _popup(self) -> None:
        anchor = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
        if self._path and os.path.exists(self._path):
            self._preview.show_shot(self._path, anchor, self._caption)
        else:
            self._preview.show_missing(anchor, self._caption)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._popup()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._preview.hide()

    def hideEvent(self, event):
        self._preview.hide()
        super().hideEvent(event)
