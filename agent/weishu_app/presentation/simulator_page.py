# -*- coding: utf-8 -*-
"""「阵容模拟」页：顶栏 + 盟约 / 棋盘 / 装备 + 底部干员池。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..domain.ban_rules import banned_reason
from ..domain.models import Field, Placement
from ..domain.stacking import turn_stack_upper_bound
from ..infrastructure.game_catalog import Game
from .preferences import OperatorPreferences
from .style import TIER_CN
from .widgets.board import BoardView
from .widgets.bond_panel import BondPanel
from .widgets.equipment import EquipPanel
from .widgets.map_preview import MapShotButton
from .widgets.operator_pool import PoolWidget


class SimulatorPage(QWidget):
    def __init__(self, game: Game, parent=None, *, preferences: OperatorPreferences | None = None) -> None:
        super().__init__(parent)
        self.game = game
        self.preferences = preferences if preferences is not None else OperatorPreferences(parent=self)

        self._map_board = BoardView(self.game)
        self._map_layouts: dict[str, tuple[dict, list[Placement]]] = {}
        self.board = self._map_board
        self._simple_board = BoardView(self.game, simple=True)
        matrix = ["....."] * 2
        self._simple_board.set_field(Field(
            stage_id="simple", stage_name="简易模式", index=1, rows=2, cols=5,
            matrix=matrix, view=matrix,
            legend={".": {"颜色": "#182331", "名称": "上阵槽位", "可部署": "是"}},
            red=[], blue=[], devices=[], modes=[],
        ))
        self.pool = PoolWidget(self.game)
        self.bonds = BondPanel(self.game)
        self.equips = EquipPanel(self.game)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 10)
        outer.setSpacing(8)

        # ---- 顶栏
        head = QHBoxLayout()
        head.setSpacing(4)
        title = QLabel("阵容模拟")
        title.setStyleSheet("font-size:15px;font-weight:700;color:#e8f0f8;")
        head.addWidget(title)
        modes = QHBoxLayout()
        modes.setSpacing(3)
        self.btn_simple = QPushButton("简易模式")
        self.btn_full_map = QPushButton("完整地图")
        group = QButtonGroup(self)
        for button in (self.btn_simple, self.btn_full_map):
            button.setCheckable(True)
            button.setStyleSheet("QPushButton:checked{background:#1b344d;border-color:#4684c4;color:#e8f0f8;}")
            group.addButton(button)
            modes.addWidget(button)
        self.btn_full_map.setChecked(True)
        head.addLayout(modes)
        head.addSpacing(8)

        self.cb_stage = QComboBox()
        for sid, name in self.game.stage_order:
            self.cb_stage.addItem(name, sid)
        self.cb_stage.setFixedWidth(104)
        self.map_label = QLabel("地图")
        head.addWidget(self.map_label)
        head.addWidget(self.cb_stage)

        self.btn_clear = QPushButton("清空棋盘")
        head.addWidget(self.btn_clear)

        btn_in = QPushButton("＋")
        btn_out = QPushButton("－")
        for b in (btn_in, btn_out):
            b.setFixedWidth(30)
            head.addWidget(b)
        btn_in.clicked.connect(lambda: self.board.set_zoom(self.board.cell * 1.15))
        btn_out.clicked.connect(lambda: self.board.set_zoom(self.board.cell / 1.15))

        self.chk_names = QCheckBox("显示干员名称")
        self.chk_names.setCursor(Qt.PointingHandCursor)
        self.chk_names.setMinimumHeight(24)
        self.chk_names.setToolTip("在棋盘和备战区显示干员名字")
        head.addWidget(self.chk_names)
        self.btn_hide_banned = QPushButton("隐藏禁用")
        self.btn_highlight = QPushButton("高亮干员")
        self.btn_hide_banned.setToolTip("仅显示本局可用干员")
        self.btn_highlight.setToolTip("高亮商店里的阵容干员和偏好干员")
        for button in (self.btn_hide_banned, self.btn_highlight):
            button.setCheckable(True)
            button.setObjectName("ToggleTool")
            head.addWidget(button)
        self.btn_hide_banned.toggled.connect(self.pool.set_hide_banned)
        self.chk_eq_names = QCheckBox("装备名称")
        head.addWidget(self.chk_eq_names)

        self.btn_map_shot = MapShotButton()
        head.addWidget(self.btn_map_shot)
        head.addStretch(1)

        self.stats = QLabel("")
        self.stats.setWordWrap(True)
        self.stats.setStyleSheet("color:#8892a0;font-size:11px;margin-left:6px;")
        outer.addLayout(head)

        # ---- 主体
        body = QHBoxLayout()
        body.setSpacing(8)

        left = QFrame(objectName="Card")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(6, 6, 6, 6)
        cap = QLabel("盟约")
        cap.setStyleSheet("font-size:13px;font-weight:600;color:#e8f0f8;margin-left:6px;")
        cap.setToolTip("双击盟约筛选干员池，主盟约和副盟约可以分别重置")
        lv.addWidget(cap)
        lv.addWidget(self.stats)
        self.highlight_status = QLabel()
        self.highlight_status.setWordWrap(True)
        self.highlight_status.setStyleSheet("color:#9ac8e8;font-size:11px;padding:3px 6px;")
        self.highlight_status.hide()
        lv.addWidget(self.highlight_status)
        self.opening_status = QLabel()
        self.opening_status.setWordWrap(True)
        self.opening_status.setStyleSheet("color:#e8b0a8;font-size:11px;padding:3px 6px;")
        self.opening_status.hide()
        lv.addWidget(self.opening_status)
        lv.addWidget(self.bonds, 1)
        self.stack_summary = QLabel("已解析效果的本回合上限：暂无")
        self.stack_summary.setWordWrap(True)
        self.stack_summary.setStyleSheet("color:#9fd7ff;font-size:11px;padding:6px;")
        self.stack_summary.setToolTip("计入准备阶段开始、结束和战斗中；忽略获得时。条件触发按可达上限估算。")
        lv.addWidget(self.stack_summary)
        left.setFixedWidth(232)
        body.addWidget(left)

        center = QFrame(objectName="Card")
        cv = QVBoxLayout(center)
        cv.setContentsMargins(4, 4, 4, 4)
        self._board_stack = QStackedWidget()
        self._map_scroll = self._board_scroll(self._map_board)
        self._simple_scroll = self._board_scroll(self._simple_board)
        self._board_stack.addWidget(self._map_scroll)
        self._board_stack.addWidget(self._simple_scroll)
        self.scroll = self._map_scroll
        cv.addWidget(self._board_stack, 1)
        body.addWidget(center, 1)

        right = QFrame(objectName="Card")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 6, 6, 6)
        cap2 = QLabel("装备（按等级）")
        cap2.setStyleSheet("font-size:13px;font-weight:600;color:#e8f0f8;margin-left:6px;")
        rv.addWidget(cap2)
        rv.addWidget(self.equips, 1)
        right.setFixedWidth(272)
        # 整列包一层滚动区：窗口变矮时装备栏可滚动，不撑大窗口
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        right_scroll.setWidget(right)
        right_scroll.setFixedWidth(280)
        body.addWidget(right_scroll)

        outer.addLayout(body, 1)

        # ---- 底部干员池
        bottom = QFrame(objectName="Card")
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        cap3 = QLabel("干员池")
        cap3.setStyleSheet("font-size:13px;font-weight:600;color:#e8f0f8;")
        bar.addWidget(cap3)

        self.cb_tier = QComboBox()
        self.cb_tier.addItem("全部阶数", None)
        for t in range(1, 7):
            self.cb_tier.addItem(f"{TIER_CN[t]} 阶", t)
        self.cb_tier.setFixedWidth(96)
        bar.addWidget(self.cb_tier)

        self.cb_main = QComboBox()
        self.cb_main.addItem("全部主盟约", None)
        for b in self.game.bonds:
            if b.kind == "主盟约":
                self.cb_main.addItem(b.name, b.name)
        self.cb_main.setFixedWidth(118)
        bar.addWidget(self.cb_main)

        self.cb_sub = QComboBox()
        self.cb_sub.addItem("全部副盟约", None)
        for b in self.game.bonds:
            if b.kind == "副盟约":
                self.cb_sub.addItem(b.name, b.name)
        self.cb_sub.setFixedWidth(118)
        bar.addWidget(self.cb_sub)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("搜索干员名…")
        self.ed_search.setFixedWidth(180)
        bar.addWidget(self.ed_search)
        self.btn_preferences = QPushButton("管理偏好")
        self.btn_preferences.clicked.connect(lambda: self.preferences.manage(self.game, self))
        bar.addWidget(self.btn_preferences)
        bar.addStretch(1)
        self.pool_hint = QLabel()
        self.pool_hint.setStyleSheet("color:#6f7c8c;font-size:11px;")
        bar.addWidget(self.pool_hint)
        bv.addLayout(bar)

        self.pool_scroll = QScrollArea()
        self.pool_scroll.setWidgetResizable(True)
        self.pool_scroll.setFrameShape(QFrame.NoFrame)
        self.pool_scroll.setWidget(self.pool)
        wrap = QWidget()
        wrap.setFixedHeight(214)
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(self.pool_scroll)
        bv.addWidget(wrap)
        outer.addWidget(bottom)

        # ---- 信号
        self.cb_stage.currentIndexChanged.connect(self.reload_field)
        self.btn_clear.clicked.connect(lambda: self.board.clear())
        self.chk_names.toggled.connect(self._toggle_names)
        self.chk_eq_names.toggled.connect(self.equips.set_show_names)
        for w in (self.cb_tier, self.cb_main, self.cb_sub):
            w.currentIndexChanged.connect(self.apply_filter)
        self.ed_search.textChanged.connect(self.apply_filter)
        self.bonds.filter_requested.connect(self._filter_by_bond)
        for board in (self._map_board, self._simple_board):
            board.changed.connect(self.refresh)
        self.pool.remove_drop.connect(lambda row, col: self.board.remove(row, col))
        self.btn_simple.toggled.connect(self._switch_board)

        self.reload_field()
        self._update_mode_controls()

    # ---------------- 逻辑 ----------------
    @staticmethod
    def _board_scroll(board: BoardView) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(Qt.AlignCenter)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(board)
        return scroll

    def _switch_board(self, simple: bool) -> None:
        self.board = self._simple_board if simple else self._map_board
        self.scroll = self._simple_scroll if simple else self._map_scroll
        self._board_stack.setCurrentWidget(self.scroll)
        self._update_mode_controls()
        self.fit_zoom()
        QTimer.singleShot(0, self.fit_zoom)
        self.refresh()

    def _update_mode_controls(self) -> None:
        full_map = not self.board.simple
        for widget in (self.map_label, self.cb_stage, self.btn_map_shot, self.stack_summary):
            widget.setVisible(full_map)
        actions = "精锐/朝向/移除" if full_map else "精锐/移除"
        self.pool_hint.setText(f"拖干员到棋盘 · 拖装备到干员 · 右键调整{actions}")

    def reload_field(self) -> None:
        sid = self.cb_stage.currentData()
        f = self.game.fields.get((sid, 1))      # 只保留场地1
        if f:
            previous = self._map_board.field
            if previous is not None:
                self._map_layouts[previous.stage_id] = (self._map_board.placements, self._map_board.bench)
            placements, bench = self._map_layouts.pop(sid, ({}, []))
            self._map_board.set_field(f, placements=placements, bench=bench)
            self.btn_map_shot.set_shot(self.game.field_shot(f),
                                       f"{f.stage_name} · 场地{f.index} · 游戏内截图")
            QTimer.singleShot(0, self.fit_zoom)
            QTimer.singleShot(0, self.apply_filter)     # 等布局稳定后再排干员池
            self.refresh()

    def set_highlight_status(self, message: str) -> None:
        self.highlight_status.setText(message)
        self.highlight_status.setVisible(bool(message))
        self.btn_highlight.setToolTip(message or "高亮商店里的阵容干员和偏好干员")

    def highlight_targets(self) -> frozenset[str]:
        return self.preferences.preferred_ids | self._placed_ids()

    def _placed_ids(self) -> set[str]:
        placed = {p.charId for p in self.board.placements.values()}
        placed.update(p.charId for p in self.board.bench)
        return placed

    def apply_opening(self, banned: frozenset[str], stage_id: str | None) -> None:
        reasons = {}
        for op in self.game.operators.values():
            reason = banned_reason(op, banned)
            if reason:
                reasons[op.charId] = reason
        ids = frozenset(reasons)
        self.pool.set_banned(reasons)
        removed = self._map_board.set_banned(ids) + self._simple_board.set_banned(ids)
        index = self.cb_stage.findData(stage_id) if stage_id else -1
        if index >= 0:
            self.cb_stage.setCurrentIndex(index)
        messages = [f"本局禁用 {len(ids)} 名干员"]
        if removed:
            messages.append(f"已移除 {removed} 个禁用单位")
        self.opening_status.setText(" · ".join(messages))
        self.opening_status.setVisible(bool(banned))

    def _toggle_names(self, on: bool) -> None:
        """顶栏「显示干员名称」：棋盘 + 备战区一起切换，并强制重绘一次。"""
        for board in (self._map_board, self._simple_board):
            board.set_show_names(on)

    def apply_filter(self) -> None:
        main, sub = self.cb_main.currentData(), self.cb_sub.currentData()
        self.bonds.set_filters(main, sub)
        self.pool.set_filter(tier=self.cb_tier.currentData(),
                             main=main,
                             sub=sub,
                             search=self.ed_search.text().strip())

    def _filter_by_bond(self, kind: str, name: str) -> None:
        combo = self.cb_main if kind == "主盟约" else self.cb_sub
        index = combo.findData(name) if name and combo.currentData() != name else 0
        if index >= 0:
            combo.setCurrentIndex(index)

    def fit_zoom(self) -> None:
        f = self.board.field
        if not f:
            return
        avail_w = self.scroll.viewport().width() - 18
        avail_h = self.scroll.viewport().height() - 18
        if avail_w > 100 and avail_h > 100:
            zoom = min(avail_w / f.vcols, avail_h / (f.vrows + 1.7), 96)
            self.board.set_zoom(max(28.0, zoom))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_zoom()
        if not getattr(self, "_fit_pending", False):
            self._fit_pending = True
            QTimer.singleShot(120, self._refit)

    def _refit(self) -> None:
        self._fit_pending = False
        self.fit_zoom()

    def refresh(self) -> None:
        counts = self.game.bond_counts(self.board.placements, self.board.bench)
        self.bonds.update_counts(counts)
        if not self.board.simple:
            self._refresh_stack()
        self.pool.set_placed(self._placed_ids())
        active = sum(1 for b in self.game.bonds
                     if counts.get(b.name, 0) and counts.get(b.name, 0) >= b.need)
        self.stats.setText(f"上阵 {len(self.board.placements)} 名 · 备战 {len(self.board.bench)} 名"
                           f" · 激活盟约 {active} 个")

    def _refresh_stack(self) -> None:
        stack = turn_stack_upper_bound(self.game, self.board.placements, self.board.bench)
        lines = ["已解析效果的本回合上限"]
        lines.extend(f"{bond} +{value}" for bond, value in stack["totals"].items())
        if not stack["totals"]:
            lines.append("当前无可确定的叠层效果")
        lines.extend(stack["pending"])
        self.stack_summary.setText("\n".join(lines))
        def describe(d: dict) -> str:
            formula = str(d["base"])
            if d["flat"] or d["multiplier"] != 1:
                formula = f"⌊({d['base']} + {d['flat']}) × {d['multiplier']:g}⌋"
            if d["extra"]:
                formula += f" + {d['trigger_count']} × {d['extra_per_trigger']}（阿米娅）"
            return (f"{d['source']} → {d['bond']}：{formula} = {d['amount']}"
                    f"（{d['phase']}）")
        self.stack_summary.setToolTip(
            "准备阶段开始/结束与战斗中视作同一回合；获得、售出和刷新触发另计。\n"
            "战斗上限先加算再乘算。阿米娅按各项战斗效果的触发次数额外叠层。\n" +
            "\n".join(describe(d) for d in stack["details"]))

    def demo(self) -> None:
        """给截图用的示例布阵。"""
        f = self.board.field
        if not f:
            return
        picks = ["凛御银灰", "黍", "玛恩纳", "锏", "浊心斯卡蒂", "逻各斯", "史尔特尔", "塞雷娅"]
        cells = [(r, c) for r in range(f.rows) for c in range(f.cols)
                 if f.legend.get(f.matrix[r][c], {}).get("可部署") == "是"]
        by_name = {o.name: o for o in self.game.operators.values()}
        for (r, c), name in zip(cells, picks):
            op = by_name.get(name)
            if op and op.charId not in self.board.banned_ids:
                self.board.placements[(r, c)] = Placement(charId=op.charId, row=r, col=c)
        eqs = [e.name for e in self.game.equips[:2]]
        first = next(iter(self.board.placements.values()), None)
        if first:
            first.equips = eqs
            first.dir = "left"
        if self.board.placements:
            self.board._selected = next(iter(self.board.placements))
        bench_pool = [o for o in self.game.operators.values()
                      if ("远见" in o.sub or "奇迹" in o.sub or "投资人" in o.sub)
                      and o.charId not in {p.charId for p in self.board.placements.values()}]
        for i, op in enumerate(bench_pool[:2]):
            self.board.place_bench(op.charId, i)
        self.board.update()
        self.refresh()
