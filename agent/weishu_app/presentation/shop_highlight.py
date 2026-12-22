"""在游戏窗口客户区上绘制可穿透的商店卡框。"""
from __future__ import annotations

from collections.abc import Callable
import logging
from time import monotonic

from PySide6.QtCore import QObject, QRect, QRectF, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..domain.text import normalize
from ..infrastructure import capture_devices
from ..infrastructure.shop_themes import THEMES
from ..infrastructure.shop_cards import ShopCard, ShopSlotTracker, locate_shop, identify_shop_operators, is_battle_frame
from .widgets.game_window import GameWindow, locate_frame


class CardCanvas(QWidget):
    def __init__(self, parent=None, flags=Qt.Widget) -> None:
        super().__init__(parent, flags)
        self.cards: list[ShopCard] = []
        self.shop_scale = 1.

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
            scale = self.shop_scale
            rect = QRectF((1 - scale + scale * box.x()) * self.width(),
                          (1 - scale + scale * box.y()) * self.height(),
                          scale * box.width() * self.width(), scale * box.height() * self.height())
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 3, 3)


def shop_action(x: int, y: int, width: int, positions: list[int]) -> tuple[str, int] | None:
    """坐标以 720 高度计。右侧按钮贴右对齐，升级卡紧邻最左商品。"""
    right = width - x
    if 420 <= y <= 488 and 10 <= right <= 164:
        return "刷新", 0
    if 645 <= y <= 707 and 32 <= right <= 160:
        return "展开/收起", 0
    if 507 <= y <= 716:
        for left in positions:
            if left <= x < left + 156:
                return "购买", left
        if positions and positions[0] - 122 <= x < positions[0] - 3:
            return "升级", 0
    return None


class ShopHighlight(QObject):
    _finished = Signal(int, object, str)
    _read_done = Signal(int, object, object, str)
    status_changed = Signal(str)
    shop_recognized = Signal(str)
    frame_ready = Signal(object)
    stalled = Signal()

    def __init__(self, parent: QWidget, device: Callable[[], capture_devices.CaptureDevice],
                 target_ids: Callable[[], frozenset[str]], operator_names: dict[str, str]) -> None:
        super().__init__(parent)
        self.device = device
        self.target_ids = target_ids
        self.catalog = {normalize(name).casefold(): operator_id
                        for operator_id, name in operator_names.items()}
        self.operator_names = operator_names
        self.running = False
        self._theme = None
        self._generation = 0
        self._working = False
        self._captured_generation = -1
        self._slots = ShopSlotTracker(include_equipment=any(k.startswith("equip:") for k in self.operator_names))
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._finished.connect(self._show_result, Qt.QueuedConnection)
        self._ocr_pool = QThreadPool(self)
        self._ocr_pool.setMaxThreadCount(1)
        self._reading = False
        self._read_done.connect(self._accept_read, Qt.QueuedConnection)
        self._read_timeout = QTimer(self, interval=24000, singleShot=True)
        self._read_timeout.timeout.connect(self.stalled.emit)
        self._native = GameWindow()
        self._target = None
        self._result = None
        self._shop_image = None
        self._status = ""
        self._last_attempt = (None, 0.0)
        self._last_phase_check = 0.0
        self._reported_shop: tuple | None = None
        self._candidate_shop = None
        self._candidate_since = 0.0
        self._missing_frames = 0
        self._log = logging.getLogger("stronghold.capture")

        flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.overlay = CardCanvas(None, flags)
        self.overlay.setAttribute(Qt.WA_TranslucentBackground)
        self.overlay.setAttribute(Qt.WA_ShowWithoutActivating)

        self._pointer = QTimer(self, interval=12, timerType=Qt.PreciseTimer)
        self._pointer.timeout.connect(self._sample_pointer)
        self._pressed = None
        self._down = False
        self._publish_after = 0.
        self._burst_until = 0.
        self._verify_at = 0.
        self._refresh_deadline = 0.
        self._refresh_changes = set()
        self._purchases = set()
        self._fast = False
        self._offers = {}
        self._offers_until = 0.
        self._refresh = QTimer(self, interval=75, timerType=Qt.PreciseTimer)
        self._refresh.timeout.connect(self._capture)
        self._follow = QTimer(self, interval=150)
        self._follow.timeout.connect(self._tick)
        self._timeout = QTimer(self, interval=24000, singleShot=True)
        self._timeout.timeout.connect(self.stalled.emit)

    def set_running(self, enabled: bool) -> None:
        self.running = enabled
        self._offers.clear()
        self._theme = None
        self.overlay.shop_scale = 1.
        self._shop_image = None
        self._pressed = None
        self._down = False
        self._burst_until = self._verify_at = self._publish_after = 0.
        self._refresh_deadline = 0.
        self._refresh_changes.clear()
        self._purchases.clear()
        self._slots = ShopSlotTracker(include_equipment=any(k.startswith("equip:") for k in self.operator_names))
        self._generation += 1
        self._target = None
        self._result = None
        self._reported_shop = None
        self._candidate_shop = None
        self._last_phase_check = 0.0
        self._missing_frames = 0
        self.overlay.hide()
        if enabled:
            self._set_status("正在读取游戏商店…")
            self._pointer.start()
            self._refresh.start(75)
            self._follow.start()
            self._capture()
        else:
            self._pointer.stop()
            self._refresh.stop()
            self._follow.stop()
            self.overlay.cards = []
            self._set_status("")

    def _sample_pointer(self):
        if self._target is None:
            self._down, self._pressed = False, None
            return
        root, render, size, relative = self._target
        client = self._native.client(render)
        if client.size() != size:
            self._target = None
            return
        bounds = relative.translated(client.topLeft())
        sample = self._native.shop_pointer(root, bounds)
        if sample is None:
            self._down, self._pressed = False, None
            return
        down, x, y = sample
        if down == self._down:
            return
        self._down = down
        positions = self._slots.positions if self._result is not None or self._refresh_deadline else []
        width = round(bounds.width() * 720 / bounds.height())
        scale = self.overlay.shop_scale
        action = shop_action(round(width - (width - x) / scale), round(720 - (720 - y) / scale),
                             width, positions)
        if self._result is None and not self._refresh_deadline and action != ("展开/收起", 0):
            action = None
        if down:
            self._pressed = action
            return
        pressed, self._pressed = self._pressed, None
        if pressed and (pressed == action or pressed[0] == "购买"):
            self.shop_event(*pressed)

    def set_fast(self, fast):
        self._fast = fast
        if self.running and fast and self._refresh.interval() > 100:
            self._refresh.start(100)

    def sync_offers(self, offers):
        if not self.running:
            return
        self._offers = {o["slot"]: o["name"] for o in offers if o["name"] != "待确认"}
        self._offers_until = monotonic() + 2.
        self.overlay.hide()
        self._result = None
        self.shop_event("货架同步")

    def shop_event(self, action: str, left: int = 0):
        if not self.running:
            return
        now = monotonic()
        if action != "货架同步":
            self._offers.clear()
        self._log.info("商店事件 %s x=%d", action, left)
        self._generation += 1
        self._captured_generation = self._generation
        self._candidate_shop = None
        self._burst_until = now + .65
        self._publish_after = now + .23
        if action == "回合":
            self._reported_shop = None
        if action == "购买":
            self._purchases.add(left)
        elif action == "刷新":
            # 立即停止绘制和旧帧 OCR。仅保留旧槽位用于判断新画面是否已到达。
            self._result = None
            self.overlay.cards = []
            self.overlay.hide()
            self._set_status("商店刷新中 · 等待新画面")
            self._refresh_deadline = now + 1.6
            self._refresh_changes.clear()
            self._verify_at = 0.
            self._purchases.clear()
        elif action in ("升级", "回合", "货架同步"):
            self._verify_at = now + .12
            self._purchases.clear()
        self._refresh.start(55)
        self._capture()

    def targets_changed(self):
        if self.running:
            if self._result is None:
                self._capture()
            else:
                self._follow_window()

    def _set_status(self, text: str) -> None:
        if self._status != text:
            self._status = text
            self.status_changed.emit(text)

    def background_active(self) -> bool:
        return (self._working or self._reading or self._pool.activeThreadCount() > 0
                or self._ocr_pool.activeThreadCount() > 0)

    def game_in_foreground(self) -> bool:
        return self._native.foreground(self.device()) is not None

    def can_read_game(self) -> bool:
        return self.device() == capture_devices.CaptureDevice.PC or self.game_in_foreground()

    def _capture(self) -> None:
        if not self.running or self._working:
            return
        if not self.target_ids():
            self._result = None
            self.overlay.hide()
            self._set_status("请先在阵容中放置干员，或设置偏好干员")
            return
        device = self.device()
        hwnd = self._native.foreground(device)
        if hwnd is None and device != capture_devices.CaptureDevice.PC:
            self._result = None
            self._target = None
            self.overlay.hide()
            self._set_status("等待游戏窗口切到前台")
            return
        pc_hwnd = hwnd if device == capture_devices.CaptureDevice.PC else None
        request = self._generation
        first = self._captured_generation != request
        self._captured_generation = request
        self._working = True
        self._timeout.start()

        def read() -> None:
            try:
                frame, source = capture_devices.CAPTURE_SESSION.capture_with_window(
                    device, log_reuse=first, pc_hwnd=pc_hwnd)
                if frame.isNull():
                    raise RuntimeError("设备返回空画面")
                shop, cards, scale = locate_shop(frame, pc=device == capture_devices.CaptureDevice.PC)
            except Exception as exc:
                self._finished.emit(request, None, str(exc))
                return
            self._finished.emit(request, (device, frame, shop, cards, scale, source), "")

        self._pool.start(read)

    def _accept_shop_frame(self, frame, cards, now):
        changes = self._slots.changed_positions(frame, cards)
        if self._refresh_deadline:
            # ADB 可以在刷新后返回多帧旧图。两处变化或同一处连续变化才接受。
            confirmed = len(changes) >= 2 or bool(changes & self._refresh_changes)
            self._refresh_changes = changes
            if not confirmed and now < self._refresh_deadline and self._slots.positions:
                return False
            reason = "换牌确认" if confirmed else "超时重读"
            self._refresh_deadline = 0.
            self._refresh_changes.clear()
        elif (len(changes) >= 2 and self._slots.positions and not self._purchases
              and not self._verify_at):
            # 快捷键、漏掉点击或晚于超时的新画面同样需要整排重建。
            if len(changes & self._refresh_changes) < 2:
                self._refresh_changes = changes
                self._burst_until = now + .25
                self._refresh.start(55)
                return False
            self._refresh_changes.clear()
            reason = "多槽位换牌"
        else:
            self._refresh_changes.clear()
            return True
        self._log.info("商店%s，整排重读，变化位置=%s", reason, sorted(changes))
        self._slots = ShopSlotTracker(include_equipment=self._slots.include_equipment)
        self._candidate_shop = None
        self._verify_at = 0.
        self._burst_until = now + .5
        self._publish_after = now + .12
        return True

    @Slot(int, object, str)
    def _show_result(self, request: int, result: tuple | None, error: str) -> None:
        self._working = False
        self._timeout.stop()
        if request != self._generation or not self.running:
            return
        foreground = self._native.foreground(self.device())
        if result is None or not self.target_ids() or (
                foreground is None and self.device() != capture_devices.CaptureDevice.PC):
            self._result = self._target = None
            self.overlay.hide()
            if error:
                self._refresh.setInterval(1000)
                self._set_status("等待游戏画面切到前台" if "前台" in error or "不是明日方舟" in error
                                 else f"高亮截图失败：{error}")
            return
        device, frame, shop, cards, scale, pc_hwnd = result
        if device != self.device() or (pc_hwnd is not None and foreground is not None and pc_hwnd != foreground):
            self._result = self._target = None
            self.overlay.hide()
            self._set_status("PC 游戏窗口已切换 · 等待新画面")
            return
        self.frame_ready.emit(frame)
        now = monotonic()
        if cards and cards[0].theme != self._theme:
            self._theme = cards[0].theme
            self._log.info("商店主题 %s", THEMES[self._theme])
            self._reported_shop = self._candidate_shop = None
            self._refresh_deadline = self._verify_at = 0.
            self._refresh_changes.clear()
            self._purchases.clear()
            self._slots = ShopSlotTracker(include_equipment=self._slots.include_equipment)
            self.overlay.hide()
        if cards and scale != self.overlay.shop_scale:
            self._log.info("商店布局 %d × %d，界面比例 %.0f%%，检测到 %d 个槽位",
                           frame.width(), frame.height(), scale * 100, len(cards))
            self.overlay.shop_scale = scale
            self._slots = ShopSlotTracker(include_equipment=self._slots.include_equipment)
        if cards and not self._accept_shop_frame(shop, cards, now):
            self._refresh.setInterval(55)
            return
        force = bool(cards and self._verify_at and now >= self._verify_at)
        if force:
            self._verify_at = 0.
        # 收起时只隐藏覆盖层，重新展开后复用仍然匹配的卡位。
        if cards:
            self._shop_image = shop
            self._slots.observe(shop, cards, refresh=force, purchases=tuple(self._purchases))
        if now >= self._burst_until:
            self._purchases.clear()
        # 操作或变化待确认时短时快速采样，静止时只做低频兜底。
        if now < max(self._burst_until, self._refresh_deadline) or (cards and self._slots.unstable):
            interval = 55
        elif cards and self._slots.waiting:
            interval = 180
        else:
            interval = 1000
        if self._fast:
            interval = min(interval, 100)
        if self._refresh.interval() != interval:
            self._refresh.setInterval(interval)
        if not cards:
            self._candidate_shop = None
            self._missing_frames += 1
            self._result = None
            self.overlay.hide()
            if self._status != "战斗中 · 等待进入商店":
                self._set_status("等待商店画面")
            if not self._reading and monotonic() - self._last_phase_check >= 5:
                self._last_phase_check = monotonic()
                self._read(frame, None)
            return
        self._missing_frames = 0
        self._result = (device, frame, pc_hwnd)
        self._render_shop()

    def _tick(self):
        if self._result is not None and self.can_read_game():
            self._render_shop()
        else:
            self.overlay.hide()

    def _render_shop(self) -> None:
        self._follow_window()
        fingerprint = self._slots.fingerprint
        if self._verify_at or monotonic() < self._publish_after:
            fingerprint = None
        if fingerprint != self._candidate_shop:
            self._candidate_shop = fingerprint
            self._candidate_since = monotonic()
        elif (fingerprint is not None and fingerprint != self._reported_shop
              and monotonic() - self._candidate_since >= .12):
            self._report_shop(fingerprint)
        if not self._reading and not self._verify_at:
            card = self._slots.next_read()
            if card is not None:
                self._read(self._shop_image, card)

    def _report_shop(self, fingerprint: tuple) -> None:
        previous = dict(self._reported_shop or ())
        # 单张流光遮挡时避免重复发布同一排的残缺版本。
        if (any(key is None for _, key in fingerprint) and previous.keys() == dict(fingerprint).keys()
                and all(key is None or previous[pos] == key for pos, key in fingerprint)):
            return
        self._reported_shop = fingerprint
        names = [self.operator_names.get(key, key) if key else "待识别" for _, key in fingerprint
                 if not key or not key.startswith("equip:")]
        gear = [self.operator_names[key] for _, key in fingerprint if key and key.startswith("equip:")]
        count = sum(key is not None and not key.startswith("equip:") for _, key in fingerprint)
        if gear:
            names.append("装备 " + "、".join(gear))
        if names:
            self.shop_recognized.emit(f"商店已识别 {count} 张干员卡：{'、'.join(names)}")
        elif previous:
            self.shop_recognized.emit("商店已识别 0 张干员卡")

    def _read(self, frame, card: ShopCard | None) -> None:
        request = self._generation
        self._reading = True
        self._read_timeout.start()

        def run():
            try:
                value = (is_battle_frame(frame) if card is None else
                         identify_shop_operators(frame, [card], self.catalog))
                self._read_done.emit(request, card, value, "")
            except Exception as exc:
                self._read_done.emit(request, card, [], str(exc))

        self._ocr_pool.start(run)

    @Slot(int, object, object, str)
    def _accept_read(self, request: int, card: ShopCard | None, value, error: str) -> None:
        self._reading = False
        self._read_timeout.stop()
        if request != self._generation or not self.running:
            return
        if error:
            self._log.info("商店文字识别失败：%s", error)
        if card is None:
            if self._missing_frames and self._result is None and self.can_read_game():
                if value:
                    self._reported_shop = None
                    self._slots = ShopSlotTracker(include_equipment=self._slots.include_equipment)
                self._set_status("战斗中 · 等待进入商店" if value else "等待商店画面")
        elif self._result is not None:
            # 卡位换牌会创建新的 ShopCard，旧任务的结果按对象身份丢弃。
            self._slots.complete([card], value)
        if self._result is not None:
            self._render_shop()

    def _attach(self, hwnd: int, frame, pc_hwnd: int | None) -> tuple | None:
        # PC 原始截图来自同一窗口的客户区。允许 DPI 等比缩放，不依赖二次抓屏的像素一致性。
        if pc_hwnd == hwnd:
            client = self._native.client(hwnd)
            if (not client.isEmpty() and not frame.isNull()
                    and abs(client.height() - client.width() * frame.height() / frame.width()) <= 2):
                self._log.info("商店高亮已按 PC 客户区对齐 · 截图 %d × %d · 窗口 %d × %d",
                               frame.width(), frame.height(), client.width(), client.height())
                return hwnd, hwnd, client.size(), QRect(0, 0, client.width(), client.height())

        # 模拟器工具栏或画面比例不符时，仍需搜索实际渲染区域。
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
        device, frame, pc_hwnd = self._result
        recognized = self._slots.recognized
        waiting = self._slots.waiting
        targets = self.target_ids()
        if not targets:
            self.overlay.hide()
            self._set_status("请先在阵容中放置干员，或设置偏好干员")
            return
        cards = [card for card, operator_id in recognized if operator_id in targets]
        # A late frame or cached OCR can still refer to the previous shelf.
        if self._offers and monotonic() < self._offers_until:
            width = self._shop_image.width()
            def confirmed(card, key):
                slot = 1 + round((width - 344 - card.box.x() * width) / 162)
                return self._offers.get(slot) == self.operator_names.get(key)
            cards = [card for card, key in recognized if key in targets and confirmed(card, key)]
        self.overlay.cards = cards
        card_count = f"目标卡 {len(cards)} 张"
        hwnd = self._native.foreground(device) if device == self.device() else None
        if hwnd is None or (pc_hwnd is not None and hwnd != pc_hwnd):
            self._target = None
            self.overlay.hide()
            self._set_status(f"{card_count} · 后台识别中" if pc_hwnd is not None else f"{card_count} · 请将游戏窗口切到前台")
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
                self._target = self._attach(hwnd, frame, pc_hwnd)
        if self._target is None:
            self.overlay.hide()
            self._set_status(f"{card_count} · 等待对齐游戏窗口")
            return

        if not cards:
            self.overlay.hide()
            self._set_status("商店卡槽已变化 · 正在确认" if waiting else
                             f"未匹配到目标 · 已识别 {len(recognized)} 张卡")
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
