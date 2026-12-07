"""在游戏窗口客户区上绘制可穿透的商店卡框。"""
from __future__ import annotations

from collections.abc import Callable
from time import monotonic

from PySide6.QtCore import QObject, QRect, QRectF, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..domain.text import normalize
from ..infrastructure import capture_devices
from ..infrastructure.shop_cards import ShopCard, ShopSlotTracker, detect_shop_cards, identify_shop_operators
from .widgets.game_window import GameWindow, locate_frame


class CardCanvas(QWidget):
    def __init__(self, parent=None, flags=Qt.Widget) -> None:
        super().__init__(parent, flags)
        self.cards: list[ShopCard] = []

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#ffdf40"), 4))
        painter.setBrush(Qt.NoBrush)
        for card in self.cards:
            box = card.box
            rect = QRectF(box.x() * self.width(), box.y() * self.height(),
                          box.width() * self.width(), box.height() * self.height())
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 3, 3)


class ShopHighlight(QObject):
    _observed = Signal(int, object)
    _finished = Signal(int, object, str)
    status_changed = Signal(str)
    stalled = Signal()

    def __init__(self, parent: QWidget, device: Callable[[], capture_devices.CaptureDevice],
                 target_ids: Callable[[], frozenset[str]], operator_names: dict[str, str]) -> None:
        super().__init__(parent)
        self.device = device
        self.target_ids = target_ids
        self.catalog = {normalize(name).casefold(): operator_id
                        for operator_id, name in operator_names.items()}
        self.running = False
        self._generation = 0
        self._working = False
        self._captured_generation = -1
        self._slots = ShopSlotTracker()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._observed.connect(self._show_observation, Qt.QueuedConnection)
        self._finished.connect(self._show_result, Qt.QueuedConnection)
        self._native = GameWindow()
        self._target = None
        self._result = None
        self._status = ""
        self._last_attempt = (None, 0.0)

        flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.overlay = CardCanvas(None, flags)
        self.overlay.setAttribute(Qt.WA_TranslucentBackground)
        self.overlay.setAttribute(Qt.WA_ShowWithoutActivating)

        self._refresh = QTimer(self, interval=350)
        self._refresh.timeout.connect(self._capture)
        self._follow = QTimer(self, interval=150)
        self._follow.timeout.connect(self._follow_window)
        self._timeout = QTimer(self, interval=24000, singleShot=True)
        self._timeout.timeout.connect(self.stalled.emit)

    def set_running(self, enabled: bool) -> None:
        self.running = enabled
        self._slots = ShopSlotTracker()
        self._generation += 1
        self._target = None
        self._result = None
        self.overlay.hide()
        if enabled:
            self._set_status("正在读取游戏商店…")
            self._refresh.start(350)
            self._follow.start()
            self._capture()
        else:
            self._refresh.stop()
            self._follow.stop()
            self.overlay.cards = []
            self._set_status("")

    def _set_status(self, text: str) -> None:
        if self._status != text:
            self._status = text
            self.status_changed.emit(text)

    def background_active(self) -> bool:
        return self._working or self._pool.activeThreadCount() > 0

    def _capture(self) -> None:
        if not self.running or self.background_active():
            return
        if not self.target_ids():
            self._result = None
            self.overlay.hide()
            self._set_status("请先在阵容中放置干员，或设置偏好干员")
            return
        request, device = self._generation, self.device()
        slots = self._slots
        first = self._captured_generation != request
        self._captured_generation = request
        self._working = True
        self._timeout.start()

        def read() -> None:
            try:
                frame = capture_devices.CAPTURE_SESSION.capture(device, log_reuse=first)
                if frame.isNull():
                    raise RuntimeError("设备返回空画面")
                cards = detect_shop_cards(frame)
                changed = slots.observe(frame, cards)
            except Exception as exc:
                self._finished.emit(request, None, str(exc))
                return

            error = ""
            if changed:
                self._observed.emit(request, (device, frame, len(cards), slots.recognized, True))
                try:
                    matches = identify_shop_operators(frame, changed, self.catalog)
                except Exception as exc:
                    matches = []
                    error = f"商店文字识别失败：{exc}"
                slots.complete(changed, matches)
            self._finished.emit(request, (device, frame, len(cards), slots.recognized, slots.waiting), error)

        self._pool.start(read)

    @Slot(int, object, str)
    def _show_result(self, request: int, result: tuple | None, error: str) -> None:
        self._working = False
        self._timeout.stop()
        if request != self._generation or not self.running:
            return
        if result is None:
            self._refresh.setInterval(1500)
            self._result = None
            self._target = None
            self.overlay.hide()
            self._set_status(f"高亮截图失败：{error}")
            return
        self._refresh.setInterval(350)
        self._show_observation(request, result)
        if error:
            self._set_status(error)

    @Slot(int, object)
    def _show_observation(self, request: int, result: tuple) -> None:
        if request != self._generation or not self.running or result[0] != self.device():
            return
        _, _, card_count, _, _ = result
        if not card_count:
            self._result = None
            self._target = None
            self.overlay.hide()
            self._set_status("未识别到商店卡片，请展开游戏商店")
            return
        self._result = result
        self._follow_window()

    def _attach(self, hwnd: int, frame) -> tuple | None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return None
        for render in self._native.render_windows(hwnd):
            client = self._native.client(render)
            if client.isEmpty():
                continue
            snapshot = screen.grabWindow(render).toImage()
            match = locate_frame(frame, snapshot)
            if match.isEmpty():
                continue
            # grabWindow 的底图可能跟随屏幕 DPI；换算成实际客户区比例。
            sx, sy = client.width() / snapshot.width(), client.height() / snapshot.height()
            relative = QRect(round(match.x() * sx), round(match.y() * sy),
                             round(match.width() * sx), round(match.height() * sy))
            return hwnd, render, client.size(), relative
        return None

    def _follow_window(self) -> None:
        if self._result is None:
            return
        device, frame, _, recognized, waiting = self._result
        targets = self.target_ids()
        if not targets:
            self.overlay.hide()
            self._set_status("请先在阵容中放置干员，或设置偏好干员")
            return
        cards = [card for card, operator_id in recognized if operator_id in targets]
        if not cards:
            self.overlay.hide()
            self._set_status("商店卡槽已变化 · 正在确认" if waiting else
                             f"未匹配到目标干员 · 已识别 {len(recognized)} 张干员卡")
            return
        self.overlay.cards = cards
        card_count = f"目标干员 {len(cards)} 张"
        hwnd = self._native.foreground(device) if device == self.device() else None
        if hwnd is None:
            self.overlay.hide()
            self._set_status(f"{card_count} · 请将游戏窗口切到前台")
            return

        if self._target:
            root, render, size, _ = self._target
            if root != hwnd or self._native.client(render).size() != size:
                self._target = None
        if self._target is None:
            last_window, time = self._last_attempt
            now = monotonic()
            if last_window != hwnd or now - time >= .75:
                self._last_attempt = (hwnd, now)
                self._target = self._attach(hwnd, frame)
        if self._target is None:
            self.overlay.hide()
            self._set_status(f"{card_count} · 等待对齐游戏窗口")
            return

        _, render, _, relative = self._target
        client = self._native.client(render)
        if client.isEmpty() or not self._native.position_overlay(
                int(self.overlay.winId()), relative.translated(client.topLeft())):
            self.overlay.hide()
            self._target = None
            return
        if not self.overlay.isVisible():
            self.overlay.show()
        self.overlay.update()
        self._set_status(f"{card_count} · 悬浮高亮已开启")
