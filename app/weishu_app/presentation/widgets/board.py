"""棋盘、备战区、朝向和放置交互。"""
from __future__ import annotations

import os

from PySide6.QtCore import QMimeData, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QInputDialog, QMenu, QToolTip, QWidget

from ...domain.models import BENCH_SIZE, Field, Operator, Placement
from ..style import EQ_TIER_COLOR, TIER_COLOR
from .drawing import circle_pixmap, draw_arrow, op_tooltip
from .drag_types import BENCH_MIME, EQ_MIME, MOVE_MIME, OP_MIME


HIGH_GROUND = "高台"
DIRS = ["right", "down", "left", "up"]
DIR_TURN = {"right": 0, "down": 1, "left": 2, "up": 3}


def rotate_cells(cells, direction: str):
    """把基准朝向（右）的射程旋转到指定朝向。"""
    k = DIR_TURN.get(direction, 0)
    out = []
    for dr, dc in cells:
        for _ in range(k):
            dr, dc = dc, -dr
        out.append((dr, dc))
    return out


class BoardView(QWidget):
    changed = Signal()

    def __init__(self, game, parent=None, *, simple: bool = False):
        super().__init__(parent)
        self.game = game
        self.simple = simple
        self.field: Field | None = None
        self.placements: dict[tuple[int, int], Placement] = {}
        self.bench: list[Placement] = []
        self.banned_ids: frozenset[str] = frozenset()
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.cell = 56.0
        self.PAD = 8
        self.show_names = False
        self._hover = None            # ("board", r, c) | ("bench", i)
        self._selected: tuple[int, int] | None = None
        self._press = None
        self._drag_cell = None
        self._drag_dir = "right"
        self._facing = None          # (r, c) 正在选朝向的干员
        self._facing_dir = "right"
        self._facing_undo = None     # 取消时回滚这次部署
        self.setFocusPolicy(Qt.StrongFocus)
        self._avatar_cache: dict[tuple[str, int], QPixmap] = {}

    # ---------- 状态 ----------
    def set_field(self, field: Field, *, placements: dict | None = None,
                  bench: list[Placement] | None = None) -> None:
        self.field = field
        self.placements = {cell: p for cell, p in (placements or {}).items() if p.charId not in self.banned_ids}
        self.bench = [p for p in (bench or []) if p.charId not in self.banned_ids]
        self._hover = None
        self._selected = None
        self._press = None
        self._drag_cell = None
        self._facing = None
        self._facing_undo = None
        self._resize()
        self.update()
        self.changed.emit()

    def set_banned(self, ids: frozenset[str]) -> int:
        self.banned_ids = ids
        placements = {cell: p for cell, p in self.placements.items() if p.charId not in ids}
        bench = [p for p in self.bench if p.charId not in ids]
        removed = len(self.placements) + len(self.bench) - len(placements) - len(bench)
        if removed:
            self.placements = placements
            self.bench = bench
            self._selected = None
            self._press = None
            self._facing = None
            self._facing_undo = None
            self.update()
            self.changed.emit()
        return removed

    def clear(self) -> None:
        self.placements = {}
        self.bench = []
        self._selected = None
        self.update()
        self.changed.emit()

    def set_show_names(self, on: bool) -> None:
        self.show_names = bool(on)
        self.update()

    def _bench_slot(self) -> tuple[float, float]:
        """返回 (槽宽, 槽高)。"""
        slot = min(self.cell, self._bench_width() / BENCH_SIZE)
        return slot, slot

    def _bench_width(self) -> float:
        return (self.field.vcols if self.field else 10) * self.cell

    def _bench_top(self) -> float:
        return self.PAD + (self.field.vrows if self.field else 0) * self.cell + 26

    def _resize(self) -> None:
        if not self.field:
            return
        w = self.field.vcols * self.cell + self.PAD * 2
        h = self._bench_top() + self._bench_slot()[1] + self.PAD
        self.setFixedSize(int(w), int(h))

    def set_zoom(self, cell: float) -> None:
        self.cell = max(24.0, min(120.0, cell))
        self._resize()
        self.update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.cell * (1.1 if event.angleDelta().y() > 0 else 0.9))
            event.accept()
            return
        super().wheelEvent(event)

    def avatar(self, op: Operator, size: int) -> QPixmap:
        key = (op.charId, int(size))
        if key not in self._avatar_cache:
            self._avatar_cache[key] = circle_pixmap(op.avatar, int(size), TIER_COLOR[op.tier])
        return self._avatar_cache[key]

    # ---------- 命中测试 ----------
    def hit(self, pos: QPoint):
        f = self.field
        if not f:
            return None
        x, y = pos.x() - self.PAD, pos.y() - self.PAD
        if 0 <= x < f.vcols * self.cell and 0 <= y < f.vrows * self.cell:
            c, r = int(x // self.cell), int(y // self.cell)
            return ("board", r + f.row0, c + f.col0)
        by = y - (f.vrows * self.cell + 26)
        sw, sh = self._bench_slot()
        if 0 <= by < sh and 0 <= x < sw * BENCH_SIZE:
            i = int(x // sw)
            if 0 <= i < BENCH_SIZE:
                return ("bench", i)
        return None

    def _bench_center(self, slot: int) -> QPoint:
        sw, sh = self._bench_slot()
        top = self._bench_top()
        return QPoint(int(self.PAD + slot * sw + sw / 2), int(top + sh / 2))

    def _deployable(self, ch: str) -> bool:
        return (self.field.legend.get(ch) or {}).get("可部署") == "是"

    def _height_ok(self, op: Operator, ch: str) -> bool:
        info = self.field.legend.get(ch) or {}
        if info.get("高度") == HIGH_GROUND and op.is_melee:
            return False
        return True

    # ---------- 放置 ----------
    def place(self, char_id: str, r: int, c: int, direction: str | None = None) -> bool:
        op = self.game.operators.get(char_id)
        if char_id in self.banned_ids or not op or not self.field:
            return False
        if not (0 <= r < self.field.rows and 0 <= c < self.field.cols):
            return False
        ch = self.field.matrix[r][c]
        if not self._deployable(ch) or not self._height_ok(op, ch):
            return False
        old = self.placements.get((r, c))
        if old:                               # 换人：原干员下场地
            del self.placements[(r, c)]
        self.placements[(r, c)] = Placement(charId=char_id, row=r, col=c,
                                            dir=direction or (old.dir if old else "right"))
        self.update()
        self.changed.emit()
        return True

    def place_bench(self, char_id: str, slot: int) -> bool:
        if char_id in self.banned_ids or not self.game.operators.get(char_id):
            return False
        if slot >= BENCH_SIZE:
            return False
        taken = {p.slot for p in self.bench}
        if slot in taken:
            slot = next((i for i in range(BENCH_SIZE) if i not in taken), -1)
            if slot < 0:
                return False
        self.bench.append(Placement(charId=char_id, row=-1, col=-1, bench=True, slot=slot))
        self.update()
        self.changed.emit()
        return True

    def move_op(self, src: tuple, dst: tuple) -> bool:
        """支持 场上↔场上（可交换）、场上↔备战区。"""
        kind_s, *s = src
        kind_d, *d = dst
        if src == dst:
            return False
        f = self.field
        if kind_s == "board":
            pl = self.placements.get(tuple(s))
            if not pl or pl.charId in self.banned_ids:
                return False
            if kind_d == "bench":
                del self.placements[tuple(s)]
                self.bench = [b for b in self.bench if b.slot != d[0]]
                self.bench.append(Placement(charId=pl.charId, row=-1, col=-1,
                                            bench=True, slot=d[0]))
                self.update()
                self.changed.emit()
                return True
            # board -> board
            s_cell, d_cell = tuple(s), tuple(d)
            ch = f.matrix[d_cell[0]][d_cell[1]]
            op = self.game.operators.get(pl.charId)
            if not op or not self._deployable(ch) or not self._height_ok(op, ch):
                return False
            other = self.placements.get(d_cell)
            if other:                          # 交换
                other.row, other.col = s_cell
                self.placements[s_cell] = other
            else:
                del self.placements[s_cell]
            pl.row, pl.col = d_cell
            self.placements[d_cell] = pl
            self.update()
            self.changed.emit()
            return True
        # bench -> board / bench
        pl = next((b for b in self.bench if b.slot == s[0]), None)
        if not pl or pl.charId in self.banned_ids:
            return False
        if kind_d == "bench":
            pl.slot = d[0]
            self.update()
            self.changed.emit()
            return True
        ch = f.matrix[d[0]][d[1]]
        op = self.game.operators.get(pl.charId)
        if not op or not self._deployable(ch) or not self._height_ok(op, ch):
            return False
        if (d[0], d[1]) in self.placements:
            return False
        self.bench.remove(pl)
        pl.bench = False
        pl.row, pl.col = d[0], d[1]
        pl.dir = "right"
        self.placements[(d[0], d[1])] = pl
        self.update()
        self.changed.emit()
        return True

    def remove(self, r: int, c: int) -> None:
        if (r, c) in self.placements:
            del self.placements[(r, c)]
            if self._selected == (r, c):
                self._selected = None
            self.update()
            self.changed.emit()

    def remove_bench(self, slot: int) -> None:
        before = len(self.bench)
        self.bench = [b for b in self.bench if b.slot != slot]
        if len(self.bench) != before:
            self.update()
            self.changed.emit()

    def equip(self, name: str, r: int, c: int) -> bool:
        pl = self.placements.get((r, c))
        if not pl or len(pl.equips) >= 2:
            return False
        if not any(e.name == name for e in self.game.equips):
            return False
        pl.equips.append(name)
        self.update()
        self.changed.emit()
        return True

    # ---------- 绘制 ----------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0b0f14"))
        f = self.field
        if not f:
            p.setPen(QColor("#5b6675"))
            p.drawText(self.rect(), Qt.AlignCenter, "请选择地图")
            return
        cell, ox, oy = self.cell, self.PAD, self.PAD
        radius = min(6.0, cell * 0.12)

        for vr, row in enumerate(f.view):
            for vc, ch in enumerate(row):
                info = f.legend.get(ch, {"颜色": "#101010", "名称": ch})
                rect = QRectF(ox + vc * cell, oy + vr * cell, cell - 1.5, cell - 1.5)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(info["颜色"]))
                p.drawRoundedRect(rect, radius, radius)
                if ch == " ":
                    continue
                p.setPen(QPen(QColor(0, 0, 0, 60), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect, radius, radius)
                if ch in "RB":
                    p.setPen(QPen(QColor("#ffffff")))
                    fnt = QFont("Microsoft YaHei", max(7, int(cell * 0.26)))
                    fnt.setBold(True)
                    p.setFont(fnt)
                    p.drawText(rect, Qt.AlignCenter, "红" if ch == "R" else "蓝")

        # 射程（悬停 / 选中）
        focus = None
        if self._hover and self._hover[0] == "board":
            focus = (self._hover[1], self._hover[2])
        elif self._selected:
            focus = self._selected
        if not self.simple and focus and focus in self.placements:
            self._paint_range(p, focus, cell, ox, oy)

        # 悬停高亮
        if self._hover and self._hover[0] == "board":
            ar, ac = self._hover[1], self._hover[2]
            vr, vc = ar - f.row0, ac - f.col0
            if 0 <= vr < f.vrows and 0 <= vc < f.vcols:
                rect = QRectF(ox + vc * cell, oy + vr * cell, cell - 1.5, cell - 1.5)
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect, radius, radius)

        self._paint_ops(p, cell, ox, oy)
        self._paint_bench(p, cell, ox, oy)

        if self._facing:
            self._paint_facing(p, cell, ox, oy)

        # 拖拽中的朝向预览
        if self._drag_cell:
            vr, vc = self._drag_cell[0] - f.row0, self._drag_cell[1] - f.col0
            if 0 <= vr < f.vrows and 0 <= vc < f.vcols:
                rect = QRectF(ox + vc * cell, oy + vr * cell, cell - 1.5, cell - 1.5)
                p.setPen(QPen(QColor("#8fd3ff"), 2, Qt.DashLine))
                p.setBrush(QColor(143, 211, 255, 40))
                p.drawRoundedRect(rect, radius, radius)
                if not self.simple:
                    draw_arrow(p, rect, self._drag_dir, "#8fd3ff")

    def _paint_facing(self, p: QPainter, cell, ox, oy):
        """放置后的方向选择：菱形框 + 四个箭头 + 点击取消。"""
        f = self.field
        r, c = self._facing
        vr, vc = r - f.row0, c - f.col0
        cx = ox + vc * cell + cell / 2
        cy = oy + vr * cell + cell / 2
        R = cell * 1.72
        diamond = [QPoint(int(cx), int(cy - R)), QPoint(int(cx + R), int(cy)),
                   QPoint(int(cx), int(cy + R)), QPoint(int(cx - R), int(cy))]
        p.save()
        p.setBrush(QColor(255, 255, 255, 26))
        p.setPen(QPen(QColor(255, 255, 255, 210), 2))
        p.drawPolygon(diamond)
        # 高亮当前方向
        tip = {"up": QPoint(int(cx), int(cy - R)), "down": QPoint(int(cx), int(cy + R)),
               "left": QPoint(int(cx - R), int(cy)), "right": QPoint(int(cx + R), int(cy))}
        base_l = {"up": QPoint(int(cx - cell * .5), int(cy - cell * .5)),
                  "down": QPoint(int(cx - cell * .5), int(cy + cell * .5)),
                  "left": QPoint(int(cx - cell * .5), int(cy - cell * .5)),
                  "right": QPoint(int(cx + cell * .5), int(cy - cell * .5))}
        base_r = {"up": QPoint(int(cx + cell * .5), int(cy - cell * .5)),
                  "down": QPoint(int(cx + cell * .5), int(cy + cell * .5)),
                  "left": QPoint(int(cx - cell * .5), int(cy + cell * .5)),
                  "right": QPoint(int(cx + cell * .5), int(cy + cell * .5))}
        d = self._facing_dir
        p.setBrush(QColor(255, 255, 255, 215))
        p.setPen(Qt.NoPen)
        p.drawPolygon([base_l[d], base_r[d], tip[d]])
        p.restore()
        # 取消按钮固定在棋盘左上角（菱形外面，避免挡住格子也方便点）
        chip = self._cancel_rect()
        p.setBrush(QColor(200, 40, 40, 240))
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        p.drawRoundedRect(chip, 4, 4)
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Microsoft YaHei", 9, QFont.Bold))
        p.drawText(chip, Qt.AlignCenter, "× 取消部署")

    def _paint_range(self, p: QPainter, cell_pos, cell, ox, oy):
        f = self.field
        pl = self.placements.get(cell_pos)
        op = self.game.operators.get(pl.charId) if pl else None
        if not op:
            return
        cells = rotate_cells(op.range_cells, pl.dir)
        p.save()
        p.setPen(QPen(QColor(255, 255, 255, 95), 2))
        for dr, dc in cells:
            ar, ac = cell_pos[0] + dr, cell_pos[1] + dc
            vr, vc = ar - f.row0, ac - f.col0
            if not (0 <= vr < f.vrows and 0 <= vc < f.vcols):
                continue
            rect = QRectF(ox + vc * cell, oy + vr * cell, cell - 1.5, cell - 1.5)
            clip = QPainterPath()
            clip.addRoundedRect(rect, 6, 6)
            p.save()
            p.setClipPath(clip)
            for i in range(-int(cell), int(cell * 2), 9):
                p.drawLine(QPoint(int(rect.left() + i), int(rect.top())),
                           QPoint(int(rect.left() + i - cell), int(rect.bottom())))
            p.restore()
        p.restore()

    def _paint_ops(self, p, cell, ox, oy):
        f = self.field
        for (ar, ac), pl in self.placements.items():
            op = self.game.operators.get(pl.charId)
            if not op:
                continue
            vr, vc = ar - f.row0, ac - f.col0
            if not (0 <= vr < f.vrows and 0 <= vc < f.vcols):
                continue
            x, y = ox + vc * cell, oy + vr * cell
            self._paint_unit(p, op, pl, x, y, cell)

    def _paint_unit(self, p, op, pl, x, y, cell):
        d = cell * (0.52 if self.show_names else 0.60)
        ax = x + (cell - d) / 2
        ay = y + cell * 0.03
        p.drawPixmap(int(ax), int(ay), self.avatar(op, int(d)))
        if pl.elite:
            p.setPen(QColor("#ffe18a"))
            p.setBrush(QColor(30, 25, 15, 210))
            mark = QRectF(x + cell * 0.70, y + 2, cell * 0.27, cell * 0.22)
            p.drawRoundedRect(mark, 3, 3)
            p.drawText(mark, Qt.AlignCenter, "精")
        if not self.simple:
            rect = QRectF(x, y, cell - 1.5, cell - 1.5)
            draw_arrow(p, rect, pl.dir, "#ffffff" if not self.show_names else "#cfe8ff")

        if self.show_names:
            # 用像素字号而不是点字号：不同 DPI / 字体下高度可预测，不会被裁没
            nr = QRectF(x + 1, y + cell * 0.55, cell - 2, max(13.0, cell * 0.21))
            self._paint_name(p, nr, op.name, cell * 0.14)

        s_ = max(8.0, cell * 0.19)
        sy = y + cell - s_ - 2 if self.show_names else y + cell * 0.66
        for i in range(2):
            sx = x + 3 + i * (s_ + 3)
            if i < len(pl.equips):
                eq = next((e for e in self.game.equips if e.name == pl.equips[i]), None)
                if eq and eq.icon and os.path.exists(eq.icon):
                    pm = QPixmap(eq.icon).scaled(int(s_), int(s_), Qt.KeepAspectRatio,
                                                 Qt.SmoothTransformation)
                    p.drawPixmap(int(sx), int(sy), pm)
                else:
                    col = QColor(EQ_TIER_COLOR[eq.tier]) if eq else QColor("#555")
                    p.setBrush(col.darker(150))
                    p.setPen(QPen(col, 1.2))
                    p.drawRoundedRect(QRectF(sx, sy, s_, s_), 3, 3)
            else:
                p.setBrush(QColor(0, 0, 0, 110))
                p.setPen(QPen(QColor(255, 255, 255, 50), 1))
                p.drawRoundedRect(QRectF(sx, sy, s_, s_), 3, 3)

    @staticmethod
    def _paint_name(p: QPainter, rect: QRectF, text: str, px: float) -> None:
        fnt = QFont("Microsoft YaHei")
        fnt.setPixelSize(max(7, int(px)))
        fnt.setBold(True)
        p.setFont(fnt)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 175))
        p.drawRoundedRect(rect, 3, 3)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect, Qt.AlignCenter, text)

    def _paint_bench(self, p, cell, ox, oy):
        f = self.field
        top = self._bench_top()
        sw, sh = self._bench_slot()
        p.setPen(QColor("#5b6675"))
        p.setFont(QFont("Microsoft YaHei", 9))
        p.drawText(QRectF(ox + 2, top - 20, f.vcols * cell, 18), Qt.AlignLeft,
                   "备战区")
        for i in range(BENCH_SIZE):
            x = ox + i * sw
            rect = QRectF(x + 1, top + 1, sw - 4, sh - 3)
            p.setPen(QPen(QColor(255, 255, 255, 40), 1, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 10))
            p.drawRoundedRect(rect, 5, 5)
        for pl in self.bench:
            op = self.game.operators.get(pl.charId)
            if not op or pl.slot >= BENCH_SIZE:
                continue
            x = ox + pl.slot * sw
            rect = QRectF(x + 1, top + 1, sw - 4, sh - 3)
            p.setPen(QPen(QColor(TIER_COLOR[op.tier]), 1.6))
            p.setBrush(QColor(255, 255, 255, 14))
            p.drawRoundedRect(rect, 5, 5)
            d = min(sw, sh) * (0.60 if self.show_names else 0.72)
            p.drawPixmap(int(x + (sw - d) / 2), int(top + (sh - d) / 2),
                         self.avatar(op, int(d)))
            if self.show_names:
                nh = max(13.0, sh * 0.2)
                nr = QRectF(x + 2, top + sh - nh - 2, sw - 5, nh)
                self._paint_name(p, nr, op.name, nh * 0.72)

    # ---------- 交互 ----------
    # ---------- 朝向选择 ----------
    def _enter_facing(self, r: int, c: int, direction: str = "right", undo=None) -> None:
        if self.simple:
            return
        self._facing = (r, c)
        self._facing_dir = direction
        self._facing_undo = undo
        self.setFocus()
        self.update()

    def _dir_from_point(self, pos: QPoint, r: int, c: int) -> str:
        f = self.field
        cx = self.PAD + (c - f.col0 + 0.5) * self.cell
        cy = self.PAD + (r - f.row0 + 0.5) * self.cell
        dx, dy = pos.x() - cx, pos.y() - cy
        if abs(dx) < 6 and abs(dy) < 6:
            return self._facing_dir
        if abs(dx) >= abs(dy):
            return "right" if dx > 0 else "left"
        return "down" if dy > 0 else "up"

    def _confirm_facing(self) -> None:
        if not self._facing:
            return
        pl = self.placements.get(self._facing)
        if pl:
            pl.dir = self._facing_dir
        self._facing = None
        self._facing_undo = None
        self.update()
        self.changed.emit()

    def _cancel_facing(self) -> None:
        if not self._facing:
            return
        self._facing = None
        undo, self._facing_undo = self._facing_undo, None
        if undo:
            undo()
        self.setFocus()
        self.update()
        self.changed.emit()

    def _cancel_rect(self) -> QRectF:
        return QRectF(self.PAD + 4, self.PAD + 4, 104, 30)

    def keyPressEvent(self, event):
        if self._facing and event.key() == Qt.Key_Escape:
            self._cancel_facing()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if self._facing:
            pos = event.position()
            if event.button() == Qt.RightButton or self._cancel_rect().contains(pos):
                self._cancel_facing()
            else:
                self._facing_dir = self._dir_from_point(pos.toPoint(), *self._facing)
                self._confirm_facing()
            return
        if event.button() == Qt.LeftButton:
            hit = self.hit(event.position().toPoint())
            self._press = (hit, event.position().toPoint(), event.globalPosition().toPoint())
            if hit and hit[0] == "board" and (hit[1], hit[2]) in self.placements:
                self._selected = (hit[1], hit[2])
            elif hit is None:
                self._selected = None
            self.update()

    # 拖拽用的 mime（注意：setData 的第二个参数必须是 bytes）
    @staticmethod
    def mime_move_board(r: int, c: int) -> QMimeData:
        m = QMimeData()
        m.setData(MOVE_MIME, ("board,%d,%d" % (r, c)).encode())
        return m

    @staticmethod
    def mime_move_bench(slot: int) -> QMimeData:
        m = QMimeData()
        m.setData(BENCH_MIME, ("bench,%d" % slot).encode())
        return m

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._facing:
            d = self._dir_from_point(pos, *self._facing)
            if d != self._facing_dir:
                self._facing_dir = d
                self.update()
            return
        hit = self.hit(pos)
        if hit != self._hover:
            self._hover = hit
            self.update()

        if self._press and (pos - self._press[1]).manhattanLength() > 6:
            kind, *idx = self._press[0] or ("none",)
            self._press = None
            if kind == "board":
                pl = self.placements.get(tuple(idx))
                if pl:
                    op = self.game.operators.get(pl.charId)
                    if op:
                        mime = self.mime_move_board(*idx)
                        drag = QDrag(self)
                        drag.setMimeData(mime)
                        pm = self.avatar(op, 64)
                        drag.setPixmap(pm)
                        drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
                        drag.exec(Qt.MoveAction)
            elif kind == "bench":
                pl = next((b for b in self.bench if b.slot == idx[0]), None)
                if pl:
                    op = self.game.operators.get(pl.charId)
                    if op:
                        mime = self.mime_move_bench(idx[0])
                        drag = QDrag(self)
                        drag.setMimeData(mime)
                        pm = self.avatar(op, 64)
                        drag.setPixmap(pm)
                        drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
                        drag.exec(Qt.MoveAction)
            return

        if not hit:
            QToolTip.hideText()
            return
        if hit[0] == "bench":
            pl = next((b for b in self.bench if b.slot == hit[1]), None)
            if pl:
                op = self.game.operators.get(pl.charId)
                state = "精锐" if pl.elite else "普通"
                QToolTip.showText(event.globalPosition().toPoint(),
                                  op_tooltip(op, f'<div style="color:#ffe18a;font-size:12px">'
                                                 f'备战区 · {state}（右键切换）</div>')
                                  if op else "", self)
            else:
                QToolTip.showText(event.globalPosition().toPoint(), "备战区空位", self)
            return

        ar, ac = hit[1], hit[2]
        pl = self.placements.get((ar, ac))
        if pl:
            op = self.game.operators.get(pl.charId)
            extra = ""
            if pl.equips:
                eqs = [e for e in self.game.equips if e.name in pl.equips]
                extra = '<div style="margin-top:6px;color:#ffd479">已装备：' + "、".join(
                    f'{e.name}（{e.tier}级）' for e in eqs) + "</div>"
            if not self.simple:
                dir_cn = {"right": "右", "left": "左", "up": "上", "down": "下"}[pl.dir]
                extra += f'<div style="color:#8892a0;font-size:12px">朝向：{dir_cn}（右键可改）</div>'
            extra += f'<div style="color:#ffe18a;font-size:12px">{"精锐" if pl.elite else "普通"}（右键切换）</div>'
            if pl.sale_price is not None:
                extra += f'<div style="color:#9fd7ff;font-size:12px">预计售出价：{pl.sale_price}</div>'
            QToolTip.showText(event.globalPosition().toPoint(),
                              op_tooltip(op, extra) if op else "", self)
        else:
            ch = self.field.matrix[ar][ac]
            info = self.field.legend.get(ch, {})
            QToolTip.showText(event.globalPosition().toPoint(),
                              f'<b>{info.get("名称", ch)}</b><br>'
                              f'<span style="color:#8892a0">第{ar}行 第{ac}列 · '
                              f'{"可部署" if info.get("可部署") == "是" else "不可部署"}'
                              f'{(" · " + info["高度"]) if info.get("高度") not in (None, "—") else ""}</span>',
                              self)

    def mouseReleaseEvent(self, event):
        self._press = None

    def leaveEvent(self, event):
        self._hover = None
        self.update()

    def contextMenuEvent(self, event):
        if self._facing:
            self._cancel_facing()
            return
        hit = self.hit(event.pos())
        if not hit:
            return
        menu = QMenu(self)
        if hit[0] == "board" and (hit[1], hit[2]) in self.placements:
            pl = self.placements[(hit[1], hit[2])]
            act_remove = menu.addAction("移除干员")
            act_elite = menu.addAction("取消精锐" if pl.elite else "设为精锐")
            act_sale = act_clear_sale = None
            acts = {}
            if not self.simple:
                act_sale = menu.addAction("设置预计售出价…")
                if pl.sale_price is not None:
                    act_clear_sale = menu.addAction("清除预计售出价")
                dir_menu = menu.addMenu("朝向")
                acts = {d: dir_menu.addAction(cn) for d, cn in
                        (("right", "朝右"), ("down", "朝下"), ("left", "朝左"), ("up", "朝上"))}
            act_unequip = menu.addAction("卸下最后一件装备") if pl.equips else None
            chosen = menu.exec(event.globalPos())
            for d, a in acts.items():
                if chosen is a:
                    pl.dir = d
                    self.update()
                    self.changed.emit()
                    return
            if chosen is act_remove:
                self.remove(hit[1], hit[2])
            elif chosen is act_elite:
                pl.elite = not pl.elite
                self.update()
                self.changed.emit()
            elif act_sale is not None and chosen is act_sale:
                value, ok = QInputDialog.getInt(self, "预计售出价", "旅骨、棘刺等特质使用的该干员售出价：",
                                                pl.sale_price if pl.sale_price is not None else 1,
                                                0, 999)
                if ok:
                    pl.sale_price = value
                    self.changed.emit()
            elif act_clear_sale and chosen is act_clear_sale:
                pl.sale_price = None
                self.changed.emit()
            elif act_unequip and chosen is act_unequip:
                pl.equips.pop()
                self.update()
                self.changed.emit()
        elif hit[0] == "bench":
            pl = next((b for b in self.bench if b.slot == hit[1]), None)
            if pl:
                act_remove = menu.addAction("移出备战区")
                act_elite = menu.addAction("取消精锐" if pl.elite else "设为精锐")
                chosen = menu.exec(event.globalPos())
                if chosen is act_remove:
                    self.remove_bench(hit[1])
                elif chosen is act_elite:
                    pl.elite = not pl.elite
                    self.update()
                    self.changed.emit()

    # ---------- 拖放 ----------
    def _drag_dir_at(self, pos: QPoint, cell_hit) -> str:
        f = self.field
        if self.simple or not cell_hit or cell_hit[0] != "board":
            return "right"
        vr, vc = cell_hit[1] - f.row0, cell_hit[2] - f.col0
        cx = self.PAD + vc * self.cell + self.cell / 2
        cy = self.PAD + vr * self.cell + self.cell / 2
        dx, dy = pos.x() - cx, pos.y() - cy
        if abs(dx) < 4 and abs(dy) < 4:
            return "right"
        if abs(dx) >= abs(dy):
            return "right" if dx > 0 else "left"
        return "down" if dy > 0 else "up"

    def dragEnterEvent(self, event):
        if any(event.mimeData().hasFormat(m) for m in (OP_MIME, EQ_MIME, MOVE_MIME, BENCH_MIME)):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        md = event.mimeData()
        if not any(md.hasFormat(m) for m in (OP_MIME, EQ_MIME, MOVE_MIME, BENCH_MIME)):
            return
        hit = self.hit(event.position().toPoint())
        if md.hasFormat(OP_MIME) and hit and hit[0] == "board":
            self._drag_cell = (hit[1], hit[2])
            self._drag_dir = self._drag_dir_at(event.position().toPoint(), hit)
            self.update()
        elif self._drag_cell:
            self._drag_cell = None
            self.update()
        event.acceptProposedAction()

    def dropEvent(self, event):
        hit = self.hit(event.position().toPoint())
        if not hit or not self.field:
            return
        md = event.mimeData()
        ok = False
        if md.hasFormat(OP_MIME):
            char_id = bytes(md.data(OP_MIME)).decode()
            if hit[0] == "board":
                direction = self._drag_dir_at(event.position().toPoint(), hit)
                ok = self.place(char_id, hit[1], hit[2], direction)
                if ok:
                    r, c = hit[1], hit[2]
                    self._enter_facing(r, c, direction,
                                       undo=lambda r=r, c=c: self.remove(r, c))
            else:
                ok = self.place_bench(char_id, hit[1])
        elif md.hasFormat(EQ_MIME):
            if hit[0] == "board":
                ok = self.equip(bytes(md.data(EQ_MIME)).decode(), hit[1], hit[2])
        elif md.hasFormat(MOVE_MIME):
            parts = bytes(md.data(MOVE_MIME)).decode().split(",")
            src = (parts[0], int(parts[1]), int(parts[2]))
            ok = self.move_op(src, hit)
            if ok and hit[0] == "board":
                r, c = hit[1], hit[2]
                self._enter_facing(r, c, self._drag_dir_at(event.position().toPoint(), hit),
                                   undo=lambda: self.move_op(("board", r, c), src))
        elif md.hasFormat(BENCH_MIME):
            parts = bytes(md.data(BENCH_MIME)).decode().split(",")
            src = (parts[0], int(parts[1]))
            ok = self.move_op(src, hit)
            if ok and hit[0] == "board":
                r, c = hit[1], hit[2]
                self._enter_facing(r, c, "right",
                                   undo=lambda: self.move_op(("board", r, c), src))
        self._drag_cell = None
        self.update()
        if ok:
            event.acceptProposedAction()
        else:
            event.ignore()
