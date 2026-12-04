"""装备卡片、分组和拖放。"""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...domain.models import Equip
from ..style import EQ_TIER_COLOR
from .drawing import eq_tooltip, equip_pixmap
from .drag_types import EQ_MIME


class EquipCard(QWidget):
    def __init__(self, eq: Equip, parent=None):
        super().__init__(parent)
        self.eq = eq
        self.show_name = False
        self.hover = False
        self.setToolTip(eq_tooltip(eq))
        self._press = None
        self._pm = equip_pixmap(eq, 30)
        self.set_size()

    def set_size(self) -> None:
        if self.show_name:
            self.setFixedSize(84, 44)
        else:
            self.setFixedSize(34, 34)

    def set_show_name(self, on: bool) -> None:
        self.show_name = on
        self.set_size()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(255, 255, 255, 40 if self.hover else 22), 1))
        p.setBrush(QColor(255, 255, 255, 18 if self.hover else 8))
        p.drawRoundedRect(r, 6, 6)
        if self.show_name:
            p.drawPixmap(3, int((self.height() - 30) / 2), self._pm)
            p.setPen(QColor("#cfd8e3"))
            p.setFont(QFont("Microsoft YaHei", 8))
            p.drawText(QRectF(36, 0, self.width() - 38, self.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, self.eq.name)
        else:
            p.drawPixmap(int((self.width() - 30) / 2), int((self.height() - 30) / 2), self._pm)

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if not self._press:
            return
        pos = event.position().toPoint()
        if (pos - self._press).manhattanLength() < 5:
            return
        self._press = None
        mime = QMimeData()
        mime.setData(EQ_MIME, self.eq.name.encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = equip_pixmap(self.eq, 34)
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
        drag.exec(Qt.CopyAction)

    def mouseReleaseEvent(self, event):
        self._press = None


class EquipPanel(QWidget):
    """装备按等级分组、横向堆放，默认只显示图标。"""

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.cards: dict[str, EquipCard] = {}
        self.show_names = False
        self._cols = 6
        self.setStyleSheet("background:transparent;")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAcceptDrops(True)
        self._drop_hover = False
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(4)
        for e in game.equips:
            self.cards[e.name] = EquipCard(e)
        self._pending = False
        self._rebuild()

    def _card_w(self) -> int:
        return 84 if self.show_names else 34

    def _row_h(self) -> int:
        return 46 if self.show_names else 36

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
        self._cols = max(1, (self.width() - 8) // (self._card_w() + 4))
        for tier in sorted({e.tier for e in self.game.equips}):
            head = QLabel(f"{tier} 级装备")
            head.setStyleSheet(f"color:{EQ_TIER_COLOR[tier]};font-size:11px;font-weight:600;"
                               "margin-left:4px;")
            head.setFixedHeight(18)
            self.v.addWidget(head)
            items = self.game.equips_of_tier(tier)
            for start in range(0, len(items), self._cols):
                row = QWidget()
                row.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                row.setFixedHeight(self._row_h())
                h = QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(4)
                for e in items[start:start + self._cols]:
                    card = self.cards[e.name]
                    h.addWidget(card)
                    card.show()
                h.addStretch(1)
                self.v.addWidget(row)
        self.v.addStretch(1)
        self.v.invalidate()

    def set_show_names(self, on: bool) -> None:
        self.show_names = on
        for c in self.cards.values():
            c.set_show_name(on)
        self._rebuild()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cols = max(1, (self.width() - 8) // (self._card_w() + 4))
        if cols != self._cols:
            self._schedule()

    def _schedule(self) -> None:
        if self._pending:
            return
        self._pending = True
        QTimer.singleShot(0, self._deferred)

    def _deferred(self) -> None:
        self._pending = False
        self._rebuild()
