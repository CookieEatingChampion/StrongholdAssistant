"""干员卡片、筛选和干员池。"""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...domain.models import Operator
from ..style import TIER_CN, TIER_COLOR
from .drawing import circle_pixmap, op_tooltip
from .drag_types import MOVE_MIME, OP_MIME


class OpCard(QWidget):
    def __init__(self, op: Operator, parent=None):
        super().__init__(parent)
        self.op = op
        self.placed = False
        self.banned_reason = ""
        self.hover = False
        self.setFixedSize(62, 62)
        self.setToolTip(op_tooltip(op))
        self._press = None
        self._pm = circle_pixmap(op.avatar, 46, TIER_COLOR[op.tier])

    def set_banned(self, reason: str) -> None:
        if reason == self.banned_reason:
            return
        self.banned_reason = reason
        self._press = None
        extra = f'<div style="color:#ffa6a4">本局禁用 · {reason}</div>' if reason else ""
        self.setToolTip(op_tooltip(self.op, extra))
        self.update()

    def set_placed(self, placed: bool) -> None:
        if placed != self.placed:
            self.placed = placed
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        p.setPen(QPen(QColor("#d47170"), 1.5) if self.banned_reason else Qt.NoPen)
        p.setBrush(QColor("#2b1d24" if self.banned_reason else "#22303f" if self.hover else "#182029"))
        p.drawRoundedRect(r, 8, 8)
        if self.banned_reason:
            p.setOpacity(.45)
        p.drawPixmap(int((self.width() - 46) / 2), int((self.height() - 46) / 2), self._pm)
        p.setOpacity(1)
        if self.banned_reason:
            badge = QRectF(self.width() - 19, 3, 15, 15)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#b44343"))
            p.drawRoundedRect(badge, 4, 4)
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Microsoft YaHei", 7, QFont.Bold))
            p.drawText(badge, Qt.AlignCenter, "禁")
        elif self.placed:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3fbf72"))
            p.drawEllipse(QRectF(self.width() - 15, 3, 11, 11))
            p.setPen(QColor("#06231a"))
            p.setFont(QFont("Microsoft YaHei", 7, QFont.Bold))
            p.drawText(QRectF(self.width() - 15, 3, 11, 11), Qt.AlignCenter, "✓")

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.banned_reason:
            self._press = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if not self._press:
            return
        pos = event.position().toPoint()
        if (pos - self._press).manhattanLength() < 6:
            return
        self._press = None
        mime = QMimeData()
        mime.setData(OP_MIME, self.op.charId.encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = circle_pixmap(self.op.avatar, 56, TIER_COLOR[self.op.tier])
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
        drag.exec(Qt.CopyAction)

    def mouseReleaseEvent(self, event):
        self._press = None


class PoolWidget(QWidget):
    """按阶数分组的干员池；宽度变化时自动重排每行人数。"""

    CARD = 62
    remove_drop = Signal(int, int)      # 把场上干员拖回池子 -> (r, c)

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.cards: dict[str, OpCard] = {}
        self._tier = None
        self._main = None
        self._sub = None
        self._search = ""
        self._hide_banned = False
        self._cols = 10
        self.setStyleSheet("background:transparent;")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAcceptDrops(True)
        self._drop_hover = False
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(4)
        for op in sorted(game.operators.values(), key=lambda o: (o.tier, o.name)):
            self.cards[op.charId] = OpCard(op)
        self._pending = False
        self._rebuild()

    # ---------- 布局 ----------
    def _cols_for_width(self) -> int:
        return max(4, (self.width() - 8) // (self.CARD + 4))

    def _clear(self) -> None:
        for c in self.cards.values():
            c.setParent(self)
            c.hide()
        while self.v.count():
            item = self.v.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _rebuild(self) -> None:
        self._clear()
        self._cols = self._cols_for_width()
        filtering = any(x is not None and x != "" for x in
                        (self._tier, self._main, self._sub, self._search))
        by_tier: dict[int, list[OpCard]] = {}
        for op in self.game.operators.values():
            if self._hide_banned and self.cards[op.charId].banned_reason:
                continue
            if self._tier is not None and op.tier != self._tier:
                continue
            if self._main is not None and self._main not in op.main:
                continue
            if self._sub is not None and self._sub not in op.sub:
                continue
            if self._search and self._search not in op.name:
                continue
            by_tier.setdefault(op.tier, []).append(self.cards[op.charId])

        if filtering:                       # 筛选结果：不再分阶，直接一行行排
            all_cards = [c for t in range(1, 7) for c in by_tier.get(t, [])]
            all_cards.sort(key=lambda c: (c.op.tier, c.op.name))
            for start in range(0, len(all_cards), self._cols):
                row = QWidget()
                row.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                row.setFixedHeight(self.CARD)
                h = QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(4)
                for c in all_cards[start:start + self._cols]:
                    h.addWidget(c)
                    c.show()
                h.addStretch(1)
                self.v.addWidget(row)
            self.v.addStretch(1)
            self.v.invalidate()
            return

        for tier in range(1, 7):
            cards = by_tier.get(tier)
            if not cards:
                continue
            cards.sort(key=lambda c: c.op.name)
            head = QLabel(f"{TIER_CN[tier]} 阶 · {len(cards)} 人")
            head.setStyleSheet(f"color:{TIER_COLOR[tier]};font-size:11px;font-weight:600;"
                               "margin-left:4px;")
            head.setFixedHeight(18)
            self.v.addWidget(head)
            for start in range(0, len(cards), self._cols):
                row = QWidget()
                row.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                row.setFixedHeight(self.CARD)
                h = QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(4)
                for c in cards[start:start + self._cols]:
                    h.addWidget(c)
                    c.show()
                h.addStretch(1)
                self.v.addWidget(row)
        self.v.addStretch(1)
        self.v.invalidate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._cols_for_width() != self._cols:
            self._schedule()

    def _schedule(self) -> None:
        if self._pending:
            return
        self._pending = True
        QTimer.singleShot(0, self._deferred)

    def _deferred(self) -> None:
        self._pending = False
        self._rebuild()

    # ---------- 接口 ----------
    def set_filter(self, tier=None, main=None, sub=None, search: str = "") -> None:
        self._tier, self._main, self._sub, self._search = tier, main, sub, search
        self._rebuild()

    def set_placed(self, placed: set[str]) -> None:
        for char_id, card in self.cards.items():
            card.set_placed(char_id in placed)

    def set_banned(self, reasons: dict[str, str]) -> None:
        for char_id, card in self.cards.items():
            card.set_banned(reasons.get(char_id, ""))
        if self._hide_banned:
            self._rebuild()

    def set_hide_banned(self, hidden: bool) -> None:
        self._hide_banned = hidden
        self._rebuild()

    # ---------- 接收「拖回池子 = 移除」 ----------
    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MOVE_MIME):
            self._drop_hover = True
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._drop_hover = False
        self.update()

    def dropEvent(self, event):
        md = event.mimeData()
        if not md.hasFormat(MOVE_MIME):
            event.ignore()
            return
        parts = bytes(md.data(MOVE_MIME)).decode().split(",")
        self._drop_hover = False
        self.update()
        if parts[0] == "board":
            self.remove_drop.emit(int(parts[1]), int(parts[2]))
            event.acceptProposedAction()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_hover:
            p = QPainter(self)
            p.setPen(QPen(QColor(200, 80, 80, 200), 2, Qt.DashLine))
            p.setBrush(QColor(200, 80, 80, 18))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
