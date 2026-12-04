"""跨页面共享的干员偏好及管理对话框。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..domain.models import GameData
from ..infrastructure.preferences import load_preferred_ids, preferences_path, save_preferred_ids
from .style import TIER_CN


class OperatorPreferences(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.path = path if path is not None else preferences_path()
        self.preferred_ids: frozenset[str] = frozenset()
        self.load_error = ""
        try:
            self.preferred_ids = load_preferred_ids(self.path)
        except (OSError, ValueError) as exc:
            self.load_error = str(exc)

    def save(self, ids: set[str]) -> None:
        if self.load_error:
            raise ValueError(self.load_error)
        selected = frozenset(ids)
        if selected != self.preferred_ids:
            save_preferred_ids(self.path, selected)
            self.preferred_ids = selected
            self.changed.emit()

    def manage(self, game: GameData, parent) -> None:
        if self.load_error:
            QMessageBox.warning(parent, "读取偏好失败", f"{self.path}\n{self.load_error}")
            return
        dialog = PreferenceDialog(game, self, parent)
        dialog.exec()
        dialog.deleteLater()


class PreferenceDialog(QDialog):
    def __init__(self, game: GameData, preferences: OperatorPreferences, parent=None) -> None:
        super().__init__(parent)
        self.preferences = preferences
        self.selected = set(preferences.preferred_ids)
        self.operators = sorted(game.operators.values(), key=lambda op: (-op.tier, op.name))
        self.available_ids = {op.charId for op in self.operators}
        self.setObjectName("PreferencesDialog")
        self.setWindowTitle("管理偏好干员")
        self.resize(650, 500)
        self.setStyleSheet("QDialog#PreferencesDialog{background:#0f161e;}")

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.search = QLineEdit(placeholderText="搜索干员名或盟约…")
        self.only_preferred = QCheckBox("仅看偏好")
        controls.addWidget(self.search, 1)
        controls.addWidget(self.only_preferred)
        layout.addLayout(controls)

        self.table = QTableWidget(len(self.operators), 4)
        self.table.setHorizontalHeaderLabels(["偏好干员", "干员", "阶数", "盟约"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setStyleSheet(
            "QTableWidget{background:#0e141b;color:#c9d4e0;gridline-color:#26303c;}"
            "QHeaderView::section{background:#151c25;color:#d6e2ee;padding:5px;}"
            "QTableWidget::item:selected{background:#1b2a3a;}")
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        for row, op in enumerate(self.operators):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if op.charId in self.selected else Qt.Unchecked)
            name = QTableWidgetItem(QIcon(op.avatar), op.name)
            for col, item in enumerate((
                check, name, QTableWidgetItem(TIER_CN[op.tier]),
                QTableWidgetItem("、".join(op.main + op.sub)),
            )):
                self.table.setItem(row, col, item)
        layout.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setToolTip(str(preferences.path))
        footer.addWidget(self.summary, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        layout.addLayout(footer)

        self.search.textChanged.connect(self._filter)
        self.only_preferred.toggled.connect(self._filter)
        self.table.itemChanged.connect(self._update_selection)
        self._filter()

    def _update_selection(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        id_ = self.operators[item.row()].charId
        if item.checkState() == Qt.Checked:
            self.selected.add(id_)
        else:
            self.selected.discard(id_)
        self._filter()

    def _filter(self) -> None:
        query = self.search.text().strip().casefold()
        only_preferred = self.only_preferred.isChecked()
        for row, op in enumerate(self.operators):
            matches = not query or any(query in text.casefold() for text in (op.name, *op.bonds))
            self.table.setRowHidden(row, not (matches and (not only_preferred or op.charId in self.selected)))
        self.summary.setText(f"本赛季已选 {len(self.selected & self.available_ids)} 名")

    def accept(self) -> None:
        try:
            self.preferences.save(self.selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "保存偏好失败", f"{self.preferences.path}\n{exc}")
            return
        super().accept()
