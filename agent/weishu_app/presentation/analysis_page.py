# -*- coding: utf-8 -*-
"""「开局分析」页：截图识别禁用盟约 → 剩余干员 → BOSS / 特训敌人记录。"""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox,
                               QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QScrollArea,
                               QSplitter, QTableWidget,
                               QToolButton,
                               QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from ..application import opening_analysis
from ..domain.ban_rules import NON_BANNABLE_SUB, analyze, banned_reason
from ..infrastructure import analysis_records, capture_devices, opening_ocr
from ..infrastructure.game_catalog import Game
from ..infrastructure.opening_ocr import OpeningRecognition
from .preferences import OperatorPreferences
from .style import TIER_COLOR
from .widgets.drawing import circle_pixmap

PAGE_QSS = """
QTableWidget { background:#0e141b; alternate-background-color:#101821;
               gridline-color:#1b2530; color:#c9d4e0; border:1px solid #1d262f;
               border-radius:6px; }
QHeaderView::section { background:#111a23; color:#93a0b0; border:none;
                       border-bottom:1px solid #1d262f; padding:5px; }
QTableWidget::item:selected { background:#1b2a3a; }
"""

IMG_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


class DropLabel(QLabel):
    """截图预览区：支持把图片直接拖进来。"""

    fileDropped = Signal(str)

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        for url in event.mimeData().urls():
            if url.toLocalFile().lower().endswith(IMG_EXTS):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith(IMG_EXTS):
                self.fileDropped.emit(path)
                event.acceptProposedAction()
                return


class AnalysisPage(QWidget):
    opening_synced = Signal(object, object)
    _capture_finished = Signal(int, object, str)
    _ocr_finished = Signal(int, object, str)

    def __init__(self, game: Game, parent=None, *, preferences: OperatorPreferences | None = None) -> None:
        super().__init__(parent)
        self.game = game
        self.preferences = preferences if preferences is not None else OperatorPreferences(parent=self)
        raw_bosses: list[dict] = game.analysis.get("bosses", [])
        # 同名 Boss（普通/高难）只留一个，记录只需要名字
        seen: set[str] = set()
        self.bosses: list[dict] = []

        def boss_key(b: dict):
            try:
                return (0, int(str(b["id"]).rsplit("_", 1)[-1]))
            except ValueError:
                return (1, b.get("name", ""))

        for b in sorted(raw_bosses, key=boss_key):
            if b["name"] in seen:
                continue
            seen.add(b["name"])
            self.bosses.append(b)
        self.groups: list[dict] = game.analysis.get("training_groups", [])
        self.boss_by_id = {b["id"]: b for b in self.bosses}

        self.shot_path = ""
        self._shot = QImage()
        self._opening_recognition: OpeningRecognition | None = None
        self._sync_opening = False
        self._map_references = tuple(
            (stage_id, path) for stage_id, _ in game.stage_order
            if (path := game.field_shot(game.fields.get((stage_id, 1))))
        )
        self._image_request = 0
        self._ocr_target = "all"
        self._selection_at_start = None
        self._ocr_pool = QThreadPool(self)
        self._ocr_pool.setMaxThreadCount(1)
        self._capture_finished.connect(self._finish_capture, Qt.QueuedConnection)
        self._ocr_finished.connect(self._finish_recognition, Qt.QueuedConnection)
        self.result: dict | None = None
        self.training_hits: dict[str, list[str]] = {}
        self.records: list[dict] = []
        self._avatar_cache: dict[str, QPixmap] = {}
        self.setStyleSheet(PAGE_QSS)
        self._build()
        self.preferences.changed.connect(self._refresh_preferred_bans)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 10)
        outer.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("开局分析")
        title.setStyleSheet("font-size:15px;font-weight:700;color:#e8f0f8;")
        head.addWidget(title)
        sub = QLabel("截图识别禁用盟约 · 剩余干员 · BOSS / 特训敌人")
        sub.setStyleSheet("color:#6f7c8c;font-size:11px;")
        head.addWidget(sub)
        head.addStretch(1)

        self.btn_capture = QPushButton("快捷截图")
        self.set_capture_device(capture_devices.CaptureDevice.MUMU)
        self.btn_shot = QPushButton("选择截图…")
        self.btn_ocr = QPushButton("识别禁用盟约")
        self.btn_boss = QPushButton("识别 BOSS / 特训")
        for b in (self.btn_capture, self.btn_shot, self.btn_ocr, self.btn_boss):
            head.addWidget(b)
        outer.addLayout(head)

        self.status = QLabel("快捷截图、选择或拖入游戏截图后都会自动识别。")
        self.status.setStyleSheet("color:#8892a0;font-size:11px;")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_left())
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([400, 1120])
        outer.addWidget(split, 1)

        self.btn_capture.clicked.connect(self.capture_shot)
        self.btn_shot.clicked.connect(self.choose_shot)
        self.btn_ocr.clicked.connect(self.run_bond_ocr)
        self.btn_boss.clicked.connect(self.run_boss_ocr)

        self.refresh_results()
        self._reload_records()

    def _build_left(self) -> QWidget:
        left = QFrame(objectName="Card")
        left.setFixedWidth(400)
        v = QVBoxLayout(left)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)

        cap = QLabel("游戏截图")
        cap.setStyleSheet("color:#e8f0f8;font-size:13px;font-weight:600;")
        v.addWidget(cap)

        self.preview = DropLabel("把游戏截图拖到这里\n或点右上角「选择截图…」")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedSize(378, 250)
        self.preview.setStyleSheet(
            "border:1px dashed #2f4050;border-radius:8px;color:#5b6675;"
            "background:#0b1016;font-size:12px;")
        self.preview.fileDropped.connect(self.set_shot)
        v.addWidget(self.preview)

        self.lbl_shot = QLabel("未选择图片")
        self.lbl_shot.setStyleSheet("color:#6f7c8c;font-size:11px;")
        self.lbl_shot.setWordWrap(True)
        v.addWidget(self.lbl_shot)

        cap2 = QLabel("OCR 原文")
        cap2.setStyleSheet("color:#e8f0f8;font-size:12px;font-weight:600;"
                           "margin-top:4px;")
        v.addWidget(cap2)
        self.txt = QTextEdit()
        self.txt.setReadOnly(True)
        self.txt.setPlaceholderText("识别结果会显示在这里，方便核对错字。")
        self.txt.setStyleSheet(
            "background:#0b1016;border:1px solid #1d262f;border-radius:6px;"
            "color:#9fb0c4;font-size:11px;")
        v.addWidget(self.txt, 1)
        return left

    def _build_right(self) -> QWidget:
        right = QFrame(objectName="Card")
        outer = QVBoxLayout(right)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        box = QWidget()
        box.setStyleSheet("background:transparent;")
        v = QVBoxLayout(box)
        v.setContentsMargins(12, 10, 12, 12)
        v.setSpacing(10)

        # ① 禁用盟约
        v.addWidget(self._title("① 本局禁用的盟约",
                                "游戏第一步：亮绿色=可用，灰色=禁用；识别后仍可手动改。"))
        main_bonds = [b for b in self.game.bonds if b.kind == "主盟约"]
        sub_bonds = [b for b in self.game.bonds
                     if b.kind != "主盟约" and b.name not in NON_BANNABLE_SUB]
        self.bond_checks: dict[str, QCheckBox] = {}

        self.lbl_main = self._kind_label("主盟约", "#ff8a8a")
        v.addWidget(self.lbl_main)
        v.addWidget(self._bond_grid(main_bonds))

        self.lbl_sub = self._kind_label("副盟约", "#ffd166")
        v.addWidget(self.lbl_sub)
        v.addWidget(self._bond_grid(sub_bonds))

        self.lbl_count = QLabel("")
        self.lbl_count.setStyleSheet("color:#8892a0;font-size:11px;")
        count_row = QHBoxLayout()
        count_row.addWidget(self.lbl_count)
        count_row.addStretch(1)
        btn_clear = QPushButton("清空勾选")
        btn_clear.setFixedHeight(24)
        btn_clear.clicked.connect(self.clear_bonds)
        count_row.addWidget(btn_clear)
        v.addLayout(count_row)

        # ② 禁用盟约下仍可用的干员
        v.addWidget(self._title("② 禁用盟约下仍可用的干员",
                                "禁用副盟约各占一行，禁用主盟约合并一行；行内按等阶从高到低排列。"))
        result_head = QHBoxLayout()
        self.lbl_summary = QLabel("")
        self.lbl_summary.setStyleSheet("color:#c9d4e0;font-size:12px;")
        result_head.addWidget(self.lbl_summary)
        result_head.addStretch(1)
        self.btn_show_bonds = QToolButton()
        self.btn_show_bonds.setText("显示所属盟约")
        self.btn_show_bonds.setCheckable(True)
        self.btn_show_bonds.setToolTip("切换头像下方的干员所属盟约")
        self.btn_show_bonds.toggled.connect(
            lambda _checked: self._fill_usable(self.result["by_bond"]) if self.result else None)
        result_head.addWidget(self.btn_show_bonds)
        v.addLayout(result_head)

        self.remain_scroll = QScrollArea()
        self.remain_scroll.setFixedHeight(90)
        self.remain_scroll.setWidgetResizable(True)
        self.remain_scroll.setFrameShape(QFrame.NoFrame)
        self.remain_box = QWidget()
        self.remain_rows = QVBoxLayout(self.remain_box)
        self.remain_rows.setContentsMargins(8, 8, 8, 8)
        self.remain_rows.setSpacing(4)
        self.remain_scroll.setWidget(self.remain_box)
        v.addWidget(self.remain_scroll)

        preferred_head = QHBoxLayout()
        preferred_head.addWidget(self._title("③ 本局以下偏好干员被禁用"), 1)
        self.btn_preferences = QPushButton("管理偏好")
        self.btn_preferences.clicked.connect(lambda: self.preferences.manage(self.game, self))
        preferred_head.addWidget(self.btn_preferences)
        v.addLayout(preferred_head)
        self.preferred_summary = QLabel()
        v.addWidget(self.preferred_summary)
        self.preferred_bans = QListWidget()
        self.preferred_bans.setViewMode(QListView.IconMode)
        self.preferred_bans.setFlow(QListView.LeftToRight)
        self.preferred_bans.setWrapping(False)
        self.preferred_bans.setMovement(QListView.Static)
        self.preferred_bans.setSelectionMode(QAbstractItemView.NoSelection)
        self.preferred_bans.setIconSize(QSize(40, 40))
        self.preferred_bans.setGridSize(QSize(102, 66))
        self.preferred_bans.setFixedHeight(88)
        v.addWidget(self.preferred_bans)

        # ④ BOSS / 特训
        v.addWidget(self._title("④ BOSS / 特训敌人",
                                "载入包含右侧 Boss 面板的截图后自动识别，也可以手动选。"))
        row = QHBoxLayout()
        row.addWidget(QLabel("BOSS："))
        self.cb_boss = QComboBox()
        self.cb_boss.setMinimumWidth(300)
        self.cb_boss.addItem("（未选择）", None)
        for b in self.bosses:
            self.cb_boss.addItem(b["name"], b["id"])
            self.cb_boss.setItemData(self.cb_boss.count() - 1,
                                     f'{b["id"]} · 权重 {b.get("weight", 0)}',
                                     Qt.ToolTipRole)
        row.addWidget(self.cb_boss)
        row.addStretch(1)
        v.addLayout(row)

        self.group_checks: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        for i, g in enumerate(self.groups):
            chk = QCheckBox(f'{g["name"]}（{len(g["enemies"])}）')
            tip = (g.get("desc", "") + "\n" if g.get("desc") else "") + \
                "、".join(g.get("enemies", []))
            chk.setToolTip(tip)
            chk.toggled.connect(lambda _=False: self.lbl_train.setText(self._training_text()))
            self.group_checks[g["name"]] = chk
            grid.addWidget(chk, i // 3, i % 3)
        v.addLayout(grid)

        self.lbl_train = QLabel("未选择特训分组")
        self.lbl_train.setStyleSheet("color:#8892a0;font-size:11px;")
        self.lbl_train.setWordWrap(True)
        v.addWidget(self.lbl_train)

        row2 = QHBoxLayout()
        self.btn_save = QPushButton("保存本局记录")
        row2.addWidget(self.btn_save)
        tip = QLabel("记录会追加写入 analysis_records.json；双击历史行可回填。")
        tip.setStyleSheet("color:#5b6675;font-size:11px;")
        row2.addWidget(tip)
        row2.addStretch(1)
        v.addLayout(row2)

        # ⑤ 历史
        v.addWidget(self._title("⑤ 历史记录"))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["时间", "BOSS", "禁用主盟约", "禁用副盟约", "特训分组", "特训敌人"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(180)
        self.table.horizontalHeader().setStretchLastSection(True)
        v.addWidget(self.table)

        v.addStretch(1)
        scroll.setWidget(box)
        outer.addWidget(scroll)

        self.btn_save.clicked.connect(self.save_current)
        self.table.cellDoubleClicked.connect(self.load_record_row)
        return right

    def _title(self, text: str, hint: str = "") -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(2)
        lab = QLabel(text)
        lab.setStyleSheet("color:#e8f0f8;font-size:13px;font-weight:600;")
        v.addWidget(lab)
        if hint:
            h = QLabel(hint)
            h.setStyleSheet("color:#6f7c8c;font-size:11px;")
            h.setWordWrap(True)
            v.addWidget(h)
        return w

    @staticmethod
    def _kind_label(text: str, color: str) -> QLabel:
        lab = QLabel(text)
        lab.setStyleSheet(f"color:{color};font-size:12px;font-weight:600;")
        return lab

    def _bond_grid(self, bonds) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        grid = QGridLayout(w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(2)
        for i, b in enumerate(bonds):
            chk = QCheckBox(b.name)
            chk.setToolTip(f"{b.kind} · 需 {b.need} 人\n{b.effect}")
            chk.setStyleSheet("font-size:12px;")
            chk.toggled.connect(self.refresh_results)
            self.bond_checks[b.name] = chk
            grid.addWidget(chk, i // 5, i % 5)
        return w

    # ------------------------------------------------------------------ 交互
    def choose_shot(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择游戏截图", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self.set_shot(path)

    def set_capture_device(self, device: capture_devices.CaptureDevice) -> None:
        self.capture_device = device
        label = capture_devices.DEVICE_LABELS[device]
        self.btn_capture.setToolTip(f"使用{label}截图并自动识别，可在「设置」切换设备")

    def background_active(self) -> bool:
        return not self.btn_ocr.isEnabled() or self._ocr_pool.activeThreadCount() > 0

    def capture_shot(self) -> None:
        self._image_request += 1
        request = self._image_request
        selection = self._recognition_selection()
        device = self.capture_device
        label = capture_devices.DEVICE_LABELS[device]
        self.btn_capture.setEnabled(False)
        self.btn_ocr.setEnabled(False)
        self.btn_boss.setEnabled(False)
        self.status.setText("正在截图，可切回 PC 游戏窗口…"
                            if device == capture_devices.CaptureDevice.PC
                            else f"正在使用{label}截取明日方舟画面…")
        emit = self._capture_finished.emit

        def capture() -> None:
            try:
                image = capture_devices.capture_arknights(device, wait_for_foreground=True)
            except Exception as exc:
                emit(request, None, str(exc))
            else:
                emit(request, (image, f"{label} 截图", selection), "")

        self._ocr_pool.clear()
        self._ocr_pool.start(capture)

    @Slot(int, object, str)
    def _finish_capture(self, request: int, captured: tuple | None, error: str) -> None:
        if request != self._image_request:
            return
        self.btn_capture.setEnabled(True)
        if captured is None:
            self.btn_ocr.setEnabled(True)
            self.btn_boss.setEnabled(True)
            self.status.setText(f"快捷截图失败：{error}。也可以选择或拖入截图。")
            return
        image, source, selection = captured
        self._accept_shot(image, source, selection=selection)

    def set_shot(self, path: str) -> None:
        image = QImage(path)
        if image.isNull():
            self.status.setText(f"图片打不开：{path}")
            return
        self._accept_shot(image, path)

    def _accept_shot(self, image: QImage, source: str, *, selection=None) -> None:
        self._shot = image
        self.shot_path = source
        self._opening_recognition = None
        self.training_hits = {}
        self.txt.clear()
        self.btn_capture.setEnabled(True)
        pm = QPixmap.fromImage(image)
        self.preview.setPixmap(pm.scaled(self.preview.size() - QSize(8, 8),
                                         Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.lbl_shot.setText(os.path.basename(source))
        self.lbl_train.setText(self._training_text())
        self._start_recognition("all", selection=selection)

    def _selected_bonds(self) -> tuple[list[str], list[str]]:
        main, sub = [], []
        for b in self.game.bonds:
            chk = self.bond_checks.get(b.name)
            if chk and chk.isChecked():
                (main if b.kind == "主盟约" else sub).append(b.name)
        return main, sub

    def banned_bonds(self) -> set[str]:
        main, sub = self._selected_bonds()
        return set(main) | set(sub)

    def clear_bonds(self) -> None:
        for chk in self.bond_checks.values():
            chk.blockSignals(True)
            chk.setChecked(False)
            chk.blockSignals(False)
        self.refresh_results()

    def refresh_results(self, *, stage_id: str | None = None) -> None:
        main, sub = self._selected_bonds()
        banned = set(main) | set(sub)
        self.lbl_count.setText(
            f"已选：主盟约 {len(main)} / 5 · 副盟约 {len(sub)} / 5")
        ok = len(main) == 5 and len(sub) == 5
        self.lbl_count.setStyleSheet(
            f"color:{'#7c8798' if ok else '#e8b04a'};font-size:11px;")

        result = analyze(self.game, banned)
        self.result = result
        count = len({op.charId for ops in result["by_bond"].values() for op in ops})
        self.lbl_summary.setText(f"仍可用 {count} 名")
        self._fill_usable(result["by_bond"])
        self._refresh_preferred_bans()
        self.lbl_train.setText(self._training_text())
        if self._sync_opening:
            self.opening_synced.emit(frozenset(banned), stage_id)

    def _refresh_preferred_bans(self) -> None:
        preferred_ids = self.preferences.preferred_ids
        banned = self.banned_bonds()
        banned_ops = self.result["banned"] if self.result else []
        matches = sorted(
            (op for op in banned_ops if op.charId in preferred_ids),
            key=lambda op: (op.tier, op.name),
        )
        self.preferred_bans.clear()
        for op in matches:
            pixmap = circle_pixmap(op.avatar, size=40, ring=TIER_COLOR.get(op.tier, "#666"))
            item = QListWidgetItem(QIcon(pixmap), op.name)
            item.setToolTip(f"{op.name}\n{banned_reason(op, banned)}")
            self.preferred_bans.addItem(item)
        self.preferred_bans.setVisible(bool(matches))
        if self.preferences.load_error:
            summary = "读取偏好失败，点击「管理偏好」查看详情"
        elif not preferred_ids:
            summary = "可通过「管理偏好」勾选常用干员"
        elif not banned:
            summary = "勾选或识别禁用盟约后显示结果"
        elif not matches:
            summary = "本局没有偏好干员被禁用"
        else:
            summary = f"本局有 {len(matches)} 名偏好干员被禁用"
        self.preferred_summary.setText(summary)

    def _fill_usable(self, by_bond: dict) -> None:
        while self.remain_rows.count():
            item = self.remain_rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        main, sub = self._selected_bonds()
        if not main and not sub:
            self.remain_scroll.setFixedHeight(90)
            self.remain_rows.addWidget(QLabel("勾选或识别禁用盟约后显示结果"))
            self.remain_rows.addStretch(1)
            return
        rows = [(name, by_bond.get(name, []), name) for name in sub]
        if main:
            merged = {op.charId: op for name in main for op in by_bond.get(name, [])}
            rows.append(("主盟约（合并）", list(merged.values()), "、".join(main)))
        expanded = self.btn_show_bonds.isChecked()
        row_height = 106 if expanded else 62
        self.remain_scroll.setFixedHeight(
            len(rows) * row_height + max(0, len(rows) - 1) * 4 + 18)
        for bond, ops, tip in rows:
            row = QWidget()
            row.setFixedHeight(row_height)
            cells = QHBoxLayout(row)
            cells.setContentsMargins(4, 4, 4, 4)
            cells.setSpacing(6)
            header = QLabel(f"{bond}\n可用 {len(ops)} 名")
            header.setFixedWidth(120)
            header.setToolTip(tip)
            header.setStyleSheet("color:#8fd3ff;font-size:12px;font-weight:600;")
            cells.addWidget(header)
            if not ops:
                empty = QLabel("—")
                empty.setStyleSheet("color:#5b6675;")
                cells.addWidget(empty)
            for op in sorted(ops, key=lambda op: (op.tier, op.name)):
                card = QWidget()
                card.setFixedWidth(112 if expanded else 52)
                col = QVBoxLayout(card)
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(2)
                avatar = QLabel()
                if op.charId not in self._avatar_cache:
                    self._avatar_cache[op.charId] = circle_pixmap(
                        op.avatar, 46, TIER_COLOR[op.tier])
                avatar.setPixmap(self._avatar_cache[op.charId])
                avatar.setToolTip(f"{op.name} · {op.tier} 阶\n主：{'、'.join(op.main) or '—'}\n"
                                  f"副：{'、'.join(op.sub) or '—'}")
                col.addWidget(avatar, 0, Qt.AlignHCenter)
                if expanded:
                    bonds = QLabel("、".join(op.main + op.sub))
                    bonds.setToolTip(avatar.toolTip())
                    bonds.setWordWrap(True)
                    bonds.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
                    bonds.setStyleSheet("color:#9fb0c4;font-size:10px;")
                    col.addWidget(bonds)
                cells.addWidget(card)
            cells.addStretch(1)
            self.remain_rows.addWidget(row)

    # ------------------------------------------------------------------ OCR
    def _start_recognition(self, target: str, *, selection=None) -> None:
        if self._shot.isNull():
            self.status.setText("先快捷截图或选择一张截图。")
            return
        self._ocr_target = target
        self._selection_at_start = selection if selection is not None else self._recognition_selection()
        if self._opening_recognition is not None:
            self._apply_recognition(self._opening_recognition)
            return

        self._image_request += 1
        request, image = self._image_request, self._shot
        map_references = self._map_references
        self.btn_ocr.setEnabled(False)
        self.btn_boss.setEnabled(False)
        self.status.setText("正在识别截图，首次加载模型可能需要几秒…")
        emit = self._ocr_finished.emit

        def read_image() -> None:
            try:
                result = opening_ocr.recognize_opening(image, map_references=map_references)
            except Exception as exc:
                emit(request, None, str(exc))
            else:
                emit(request, result, "")

        # 切换截图时，只保留最新请求。已经在跑的 OCR 完成后，其结果会被忽略。
        self._ocr_pool.clear()
        self._ocr_pool.start(read_image)

    @Slot(int, object, str)
    def _finish_recognition(self, request: int, result: OpeningRecognition | None, error: str) -> None:
        if request != self._image_request:
            return
        self.btn_ocr.setEnabled(True)
        self.btn_boss.setEnabled(True)
        if result is None:
            self.status.setText(f"OCR 失败：{error}。可以手动勾选。")
            return
        self._opening_recognition = result
        shown = [line for line in result.lines if line["score"] >= 0.55]
        self.txt.setPlainText("\n".join(
            f'{line["text"]}   [{line["score"]:.0%}]' for line in shown))
        self._apply_recognition(result)

    def _recognition_selection(self) -> tuple[set[str], object, set[str]]:
        groups = {name for name, chk in self.group_checks.items() if chk.isChecked()}
        return self.banned_bonds(), self.cb_boss.currentData(), groups

    def _apply_recognition(self, result: OpeningRecognition) -> None:
        before_bonds, before_boss, before_groups = self._selection_at_start
        bonds, boss, groups = self._recognition_selection()
        status = []
        if self._ocr_target in ("all", "bonds"):
            if bonds == before_bonds:
                status.append(self._recognize_bonds(result.bans, result.stage_id))
            else:
                status.append("禁用盟约：保留手动修改")
        if self._ocr_target in ("all", "boss"):
            status.append(self._recognize_boss(result.boss_lines, boss == before_boss, groups == before_groups))
        self.status.setText(" · ".join(status))

    def _apply_bonds(self, main: list[str], sub: list[str], *, stage_id: str | None = None) -> None:
        for name, chk in self.bond_checks.items():
            chk.blockSignals(True)
            chk.setChecked(name in main or name in sub)
            chk.blockSignals(False)
        self.refresh_results(stage_id=stage_id)

    def run_bond_ocr(self) -> None:
        self._start_recognition("bonds")

    def run_boss_ocr(self) -> None:
        self._start_recognition("boss")

    def _recognize_bonds(self, det: dict, stage_id: str | None) -> str:
        if det.get("ok"):
            self._sync_opening = True
            self._apply_bonds(det["main"], det["sub"], stage_id=stage_id)
            stage = dict(self.game.stage_order).get(stage_id, "待确认")
            return (f"禁用盟约：主 {len(det['main'])} 个、副 {len(det['sub'])} 个，已同步"
                    f" · 地图：{stage}")
        return ((det.get("reason") or "未能识别盟约") +
                "，请使用展开盟约列表后的完整截图或手动勾选")

    def _recognize_boss(self, lines: list[dict], apply_boss: bool, apply_training: bool) -> str:
        boss, hits = opening_analysis.match_boss_panel(lines, self.bosses, self.groups)
        if apply_boss and boss:
            idx = self.cb_boss.findData(boss["id"])
            if idx >= 0:
                self.cb_boss.setCurrentIndex(idx)
        if apply_training and hits:
            self.training_hits = hits
            for name, chk in self.group_checks.items():
                chk.setChecked(name in hits)
        self.lbl_train.setText(self._training_text())
        boss_label = (boss["name"] if boss else "未识别") if apply_boss else "保留手动修改"
        training_label = ("、".join(hits) or "未识别") if apply_training else "保留手动修改"
        return f"Boss：{boss_label} · 特训：{training_label}"

    def _training_text(self) -> str:
        checked = [g for g, chk in self.group_checks.items() if chk.isChecked()]
        if not checked:
            return "未选择特训分组"
        parts = []
        for g in checked:
            hits = self.training_hits.get(g, [])
            parts.append(f"{g}：{'、'.join(hits)}" if hits else f"{g}（未识别到具体敌人）")
        return "已选特训：" + "；".join(parts)

    # ------------------------------------------------------------------ 记录
    def _selected_boss(self) -> dict | None:
        bid = self.cb_boss.currentData()
        return self.boss_by_id.get(bid) if bid else None

    def save_current(self) -> None:
        if not self.result:
            return
        main, sub = self._selected_bonds()
        if not main and not sub:
            QMessageBox.information(self, "还不能保存", "先勾选或识别本局禁用的盟约。")
            return
        boss = self._selected_boss()
        groups = [g for g, chk in self.group_checks.items() if chk.isChecked()]
        enemies = {g: self.training_hits.get(g, []) for g in groups}
        rec = opening_analysis.build_record(self.shot_path, main, sub, self.result,
                                    boss, groups, enemies)
        try:
            analysis_records.save_record(rec)
        except OSError as e:
            QMessageBox.warning(self, "保存失败", f"无法写入记录：{e}")
            return
        self._reload_records()
        self.status.setText(f"已保存记录：{rec['time']}")

    def _reload_records(self) -> None:
        self.records = analysis_records.load_records()
        self.table.setRowCount(len(self.records))
        for i, r in enumerate(self.records):
            enemy_txt = "；".join(
                f"{g}：{'、'.join(names)}"
                for g, names in (r.get("training_enemies", {}) or {}).items() if names)
            vals = [
                r.get("time", ""),
                r.get("boss", "") or "—",
                "、".join(r.get("banned_main", [])) or "—",
                "、".join(r.get("banned_sub", [])) or "—",
                "、".join(r.get("training_groups", [])) or "—",
                enemy_txt or "—",
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setForeground(QColor("#8fd3ff" if c == 0 else "#c9d4e0"))
                self.table.setItem(i, c, item)
        self.table.resizeColumnsToContents()

    def load_record_row(self, row: int, _col: int = 0) -> None:
        if not (0 <= row < len(self.records)):
            return
        r = self.records[row]
        names = set(r.get("banned_main", [])) | set(r.get("banned_sub", []))
        for name, chk in self.bond_checks.items():
            chk.blockSignals(True)
            chk.setChecked(name in names)
            chk.blockSignals(False)
        idx = self.cb_boss.findData(r.get("boss_id", ""))
        self.cb_boss.setCurrentIndex(max(0, idx))
        self.training_hits = r.get("training_enemies", {}) or {}
        for g, chk in self.group_checks.items():
            chk.setChecked(g in r.get("training_groups", []))
        self.refresh_results()
        self.status.setText(f"已回填 {r.get('time', '')} 的记录（截图未切换）。")
