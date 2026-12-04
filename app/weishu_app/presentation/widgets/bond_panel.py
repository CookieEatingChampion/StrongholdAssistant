"""棋盘旁的盟约计数与激活状态。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ...domain.models import Bond
from .drawing import bond_tooltip


class BondRow(QFrame):
    filter_requested = Signal(str, str)

    def __init__(self, bond: Bond, parent=None):
        super().__init__(parent)
        self.bond = bond
        self.count = 0
        self.filtered = False
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(bond_tooltip(bond) + "<br>双击筛选干员池，再双击取消")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 8, 2)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.name = QLabel(bond.name)
        self.cnt = QLabel("0/" + str(bond.need))
        self.cnt.setFixedWidth(44)
        self.cnt.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.dot)
        lay.addWidget(self.name)
        lay.addStretch(1)
        lay.addWidget(self.cnt)
        for label in (self.dot, self.name, self.cnt):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.set_count(0)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.filter_requested.emit(self.bond.kind, self.bond.name)
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def set_filtered(self, filtered: bool) -> None:
        if self.filtered != filtered:
            self.filtered = filtered
            self.set_count(self.count)

    def set_count(self, n: int) -> None:
        self.count = n
        need = self.bond.need
        active = n >= need and n > 0
        color = "#4ade80" if active else ("#e8b04a" if n else "#4a5260")
        self.dot.setStyleSheet(f"background:{color};border-radius:5px;")
        self.cnt.setText(f"{n}/{need}")
        self.cnt.setStyleSheet(f"color:{'#4ade80' if active else '#7c8798'};font-size:11px;")
        self.name.setStyleSheet(
            f"color:{'#e8f0f8' if active else '#93a0b0'};"
            f"font-weight:{'600' if active else '400'};font-size:12px;")
        background = "#17281f" if active else "transparent"
        border = "#3d78c9" if self.filtered else "transparent"
        self.setStyleSheet(
            f"BondRow{{background:{background};border:1px solid {border};border-radius:5px;}}")


class BondPanel(QWidget):
    """显示场上盟约，并保留各类已选筛选的重置入口。"""

    filter_requested = Signal(str, str)

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self.box = QWidget()
        self.box.setStyleSheet("background:transparent;")
        lay = QVBoxLayout(self.box)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(2)

        self.empty = QLabel("暂无上阵干员")
        self.empty.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.empty.setContentsMargins(6, 6, 0, 0)
        self.empty.setStyleSheet("color:#4d5763;font-size:11px;")
        lay.addWidget(self.empty)

        self.rows: dict[str, BondRow] = {}
        self.headers: dict[str, QWidget] = {}
        self.reset_buttons: dict[str, QPushButton] = {}
        self.filters: dict[str, str | None] = {}
        last_kind = None
        for b in game.bonds:
            if b.kind != last_kind:
                last_kind = b.kind
                head = QWidget()
                line = QHBoxLayout(head)
                line.setContentsMargins(4, 4, 4, 2)
                label = QLabel(b.kind)
                label.setStyleSheet("color:#6f7c8c;font-size:11px;")
                line.addWidget(label, 1)
                reset = QPushButton("重置")
                reset.setFixedHeight(23)
                reset.setToolTip(f"清除{b.kind}筛选")
                reset.clicked.connect(
                    lambda _checked=False, kind=b.kind: self.filter_requested.emit(kind, ""))
                reset.hide()
                line.addWidget(reset)
                head.setVisible(False)
                self.headers[b.kind] = head
                self.reset_buttons[b.kind] = reset
                lay.addWidget(head)
            row = BondRow(b)
            row.filter_requested.connect(self.filter_requested)
            row.setVisible(False)
            self.rows[b.name] = row
            lay.addWidget(row)
        lay.addStretch(1)
        scroll.setWidget(self.box)
        outer.addWidget(scroll)

    def update_counts(self, counts: dict[str, int]) -> None:
        for name, row in self.rows.items():
            n = counts.get(name, 0)
            row.set_count(n)
            row.setVisible(n > 0)
        self._refresh_headers()

    def set_filters(self, main: str | None, sub: str | None) -> None:
        self.filters = {"主盟约": main, "副盟约": sub}
        for row in self.rows.values():
            row.set_filtered(self.filters.get(row.bond.kind) == row.bond.name)
        self._refresh_headers()

    def _refresh_headers(self) -> None:
        visible_kinds = {row.bond.kind for row in self.rows.values() if row.count > 0}
        for kind, head in self.headers.items():
            selected = bool(self.filters.get(kind))
            head.setVisible(kind in visible_kinds or selected)
            self.reset_buttons[kind].setVisible(selected)
        self.empty.setVisible(not visible_kinds)
