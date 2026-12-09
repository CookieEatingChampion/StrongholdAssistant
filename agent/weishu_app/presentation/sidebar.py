# -*- coding: utf-8 -*-
"""左侧导航栏：以后加页面只需要往 ITEMS 里加一条。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ..infrastructure.paths import APP_NAME

# (key, 标题, 副标题)
ITEMS = [
    ("sim", "阵容模拟", "摆位 / 盟约 / 装备"),
    ("analysis", "开局分析", "禁盟约 / 剩余干员 / BOSS"),
    ("rec", "阵容推荐", "按盟约与卡池给出方案"),
    ("settings", "设置", "快捷截图设备与窗口行为"),
]

NAV_QSS = """
QPushButton#Nav {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    background: transparent;
    color: #93a0b0;
    font-size: 13px;
}
QPushButton#Nav:hover { background: #141c26; color: #d6e2ee; }
QPushButton#Nav:checked {
    background: #101b28;
    border-left: 3px solid #3d78c9;
    color: #e8f0f8;
    font-weight: 600;
}
"""


class Sidebar(QFrame):
    current_changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(176)
        self.setStyleSheet(
            "#Sidebar{background:#0d131a;border-right:1px solid #1b242e;}" + NAV_QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(2)

        brand = QLabel(APP_NAME)
        brand.setStyleSheet("color:#e8f0f8;font-size:14px;font-weight:700;"
                            "margin-left:14px;margin-bottom:2px;")
        lay.addWidget(brand)
        sub = QLabel("阵容工作台")
        sub.setStyleSheet("color:#5b6675;font-size:10px;margin-left:14px;margin-bottom:10px;")
        lay.addWidget(sub)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for i, (key, title, desc) in enumerate(ITEMS):
            btn = QPushButton(title)
            btn.setObjectName("Nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{title} · {desc}")
            self.group.addButton(btn, i)
            self.buttons.append(btn)
            lay.addWidget(btn)
        lay.addStretch(1)

        self.group.idClicked.connect(self.current_changed.emit)
        if self.buttons:
            self.buttons[0].setChecked(True)

    def set_index(self, i: int) -> None:
        if 0 <= i < len(self.buttons):
            self.buttons[i].setChecked(True)
