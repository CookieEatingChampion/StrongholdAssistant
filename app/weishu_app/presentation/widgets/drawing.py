"""头像、装备图标、朝向和悬停说明。"""
from __future__ import annotations

import os

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPixmap

from ...domain.models import BENCH_BONDS, Bond, Equip, Operator
from ..style import EQ_TIER_COLOR, TIER_CN, TIER_COLOR


def op_tooltip(op: Operator, extra: str = "") -> str:
    bonds = []
    for b in op.bond_detail:
        bonds.append(f'<span style="color:#8fd3ff">{b["盟约"]}</span>'
                     f'<span style="color:#8892a0">（{b["类别"]}·{b["激活人数"]}人）</span>')
    pos = "近战位" if op.is_melee else "远程位"
    return f"""
    <div style="max-width:420px">
      <div style="font-size:15px;font-weight:600;color:#fff">{op.name}
        <span style="color:{TIER_COLOR[op.tier]}"> {TIER_CN[op.tier]}阶</span>
        <span style="color:#8892a0;font-size:12px"> {op.profession}·{pos} · {op.star}★ · {op.cost}资金</span>
      </div>
      <div style="color:#c8d3e0;margin-top:4px">盟约：{' '.join(bonds)}</div>
      <div style="color:#9be7c4;margin-top:6px">特质（{op.trait_type}）</div>
      <div style="color:#d6e2ee;font-size:12px">{op.trait_base}</div>
      <div style="color:#8fb8a8;font-size:12px">精锐：{op.trait_elite}</div>
      {extra}
    </div>
    """


def eq_tooltip(e: Equip) -> str:
    up = f'<div style="color:#9be7c4;font-size:12px">精锐：{e.upgraded}</div>' if e.upgraded else ""
    grant = f'<div style="color:#c9a6ff;font-size:12px">转职：{e.grant}</div>' if e.grant else ""
    return f"""
    <div style="max-width:360px">
      <div style="font-size:14px;font-weight:600;color:{EQ_TIER_COLOR[e.tier]}">{e.name}
        <span style="color:#8892a0;font-size:12px">{e.tier} 级装备 · {e.price} 资金</span></div>
      <div style="color:#d6e2ee;margin-top:4px">{e.effect}</div>
      {up}{grant}
    </div>
    """


def bond_tooltip(b: Bond) -> str:
    bench = ('<div style="color:#9be7c4;font-size:12px">整备区（备战区）的该盟约干员也计入</div>'
             if b.name in BENCH_BONDS else "")
    return f"""
    <div style="max-width:420px">
      <div style="font-size:14px;font-weight:600;color:#fff">{b.name}
        <span style="color:#8892a0;font-size:12px">{b.kind} · 需 {b.need} 人 · 池内 {b.members} 人</span></div>
      <div style="color:#d6e2ee;margin-top:6px;white-space:pre-wrap">{b.effect}</div>
      {bench}
    </div>
    """


def circle_pixmap(path: str, size: int, ring: str | None = None) -> QPixmap:
    size = max(8, int(size))
    pm = QPixmap(path) if path and os.path.exists(path) else QPixmap()
    canvas = QPixmap(size, size)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)
    if pm.isNull():
        p.setBrush(QColor("#39414d"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(0, 0, size - 1, size - 1)
    else:
        pm = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        clip = QPainterPath()
        clip.addEllipse(QRectF(0, 0, size, size))
        p.setClipPath(clip)
        p.drawPixmap(0, 0, pm)
    if ring:
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(ring), max(1.5, size * 0.05)))
        p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    return canvas


def equip_pixmap(e: Equip, size: int = 26) -> QPixmap:
    if e.icon and os.path.exists(e.icon):
        return QPixmap(e.icon).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(EQ_TIER_COLOR[e.tier])
    p.setBrush(QBrush(c.darker(160)))
    p.setPen(QPen(c, 2))
    p.drawRoundedRect(1, 1, size - 2, size - 2, 6, 6)
    p.setPen(QPen(QColor("#ffffff")))
    f = QFont("Microsoft YaHei", max(7, size // 4))
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, str(e.tier))
    p.end()
    return pm


def draw_arrow(p: QPainter, rect: QRectF, direction: str, color: str = "#ffffff") -> None:
    """在格子边缘画一个小三角表示朝向。"""
    m = rect.width() * 0.16
    cx, cy = rect.center().x(), rect.center().y()
    if direction == "right":
        pts = [QPoint(int(rect.right() - m), int(cy - m)), QPoint(int(rect.right() - m), int(cy + m)),
               QPoint(int(rect.right() - 2), int(cy))]
    elif direction == "left":
        pts = [QPoint(int(rect.left() + m), int(cy - m)), QPoint(int(rect.left() + m), int(cy + m)),
               QPoint(int(rect.left() + 2), int(cy))]
    elif direction == "up":
        pts = [QPoint(int(cx - m), int(rect.top() + m)), QPoint(int(cx + m), int(rect.top() + m)),
               QPoint(int(cx), int(rect.top() + 2))]
    else:
        pts = [QPoint(int(cx - m), int(rect.bottom() - m)), QPoint(int(cx + m), int(rect.bottom() - m)),
               QPoint(int(cx), int(rect.bottom() - 2))]
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawPolygon(pts)
