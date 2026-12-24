"""Locate one PC test gesture in a client-only frame. Never send input here."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .battle_units import _SYMBOLS, scan
from .ban_image import _load_rgb
from .paths import ASSETS
from .shop_themes import _gray, _nodes, _template


def _shop(image):
    # The freeze button is stable even when all six offers are gone.
    matches = []
    for scale in (.9, 1.):
        frame = image.scaledToHeight(round(720 / scale), Qt.SmoothTransformation)
        patch = _gray(frame.copy(frame.width()-308, frame.height()-294, 60, 60))
        for theme in ("Original", "Ursus", "Closure"):
            for state in ("Normal", "Frozen"):
                ref = _template(_nodes()[f"Scene{theme}{state}"]["template"][0])
                windows = np.lib.stride_tricks.sliding_window_view(patch, ref.shape)
                windows = windows - windows.mean((-1, -2), keepdims=True)
                scores = (windows * ref).sum((-1, -2)) / np.maximum(1, np.sqrt((windows**2).sum((-1, -2))))
                matches.append((float(scores.max()), scale))
    score, scale = max(matches)
    if score < .68:
        raise ValueError(f"未定位展开的商店（{score:.2f}），请展开商店并保持游戏画面可见")
    return scale


@lru_cache(maxsize=5)
def _coin_template(size):
    icon = QImage(str(Path(ASSETS) / "equip" / "盟约之币.png"))
    if icon.isNull():
        raise ValueError("缺少盟约之币图标")
    tile = icon.scaledToHeight(size, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBA8888)
    rgba = np.frombuffer(tile.bits(), np.uint8).reshape(size, size, 4)
    y, x = np.where(rgba[:, :, 3] > 230)
    ref = rgba[y, x, :3].astype('f')
    return y[::6] - round(size*.6), x[::6] - size//2, ref[::6]


def _coin(rgb):
    # Coarse gold-colour filter followed by masked icon comparison. The first
    # row holds equipment, the second holds operators. Ignore the shop below.
    left = max(0, rgb.shape[1]//2 - 540)
    area = rgb[368:457, left:rgb.shape[1]//2+380].astype('f')
    r, g, b = area.transpose(2, 0, 1)
    y, x = np.where((r > 140) & (r-g > 14) & (g-b > 22) & (r-b < 145))
    y, x = y+368, x+left
    # Reject isolated sparks and flat golden backgrounds before matching.
    keep = (x >= 12) & (x < rgb.shape[1]-12)
    y, x = y[keep], x[keep]
    sample = rgb[y[:, None]+np.array([-9, 0, 9, 0]), x[:, None]+np.array([0, -9, 0, 9])].astype('f')
    keep = (np.abs(sample-[185, 143, 89]).mean((1, 2)) < 45)
    y, x = y[keep], x[keep]
    best = (float("inf"), 0, 0)
    for size in (38, 42, 46, 50, 54):
        dy, dx, ref = _coin_template(size)
        for start in range(0, len(x), 256):
            ys, xs = y[start:start+256], x[start:start+256]
            valid = (xs+dx.min() >= 0) & (xs+dx.max() < rgb.shape[1])
            ys, xs = ys[valid], xs[valid]
            if not len(xs):
                continue
            pixels = rgb[ys[:, None]+dy, xs[:, None]+dx].astype('f')
            error = np.abs(pixels - ref).mean((1, 2))
            i = error.argmin()
            best = min(best, (float(error[i]), int(xs[i]), int(ys[i])))
    error, x, y = best
    if error > 19:
        raise ValueError(f"未找到可拖动的盟约之币（图标偏差 {error:.1f}）")
    return x, y


def _bench(rgb, slot, tiers):
    # Fit the whole row before mapping network indices to screen columns.
    # A single III elsewhere in the row is not evidence of Swire's identity.
    badges = [b for b in scan(rgb.mean(2, dtype='f'), _SYMBOLS)
              if 374 <= b.y <= 427 and b.score >= .65]
    candidates = {}
    center = rgb.shape[1]/2
    for offset in (5, 5.5):
        row = {}
        for b in badges:
            position = (b.x+31-center)/81 + offset
            col = round(position)
            if 0 <= col < 10 and abs(position-col) < .25:
                if col not in row or row[col].score < b.score:
                    row[col] = b
        for reverse in (True, False):
            col = 9-slot if reverse else slot
            hit = row.get(col)
            if not hit or hit.tier != 3:
                continue
            score = 0
            for index, badge in row.items():
                key = 9-index if reverse else index
                if key not in tiers:
                    score -= 1
                elif tiers[key]:
                    score += 1 if tiers[key] == badge.tier else -1
            if score > candidates.get(col, (0,))[0]:
                candidates[col] = score, hit
    ranked = sorted(candidates, key=lambda c: candidates[c][0], reverse=True)
    if not ranked or len(ranked) > 1 and candidates[ranked[0]][0] == candidates[ranked[1]][0]:
        seen = "、".join(f"{b.x}:{b.tier}阶" for b in badges) or "无"
        raise ValueError(f"备战区槽位 {slot+1} 无法唯一匹配诗怀雅 · 画面阶数牌 {seen}")
    col = ranked[0]
    hit = candidates[col][1]
    return col, (hit.x+31, hit.y+57)


def locate(image, op, slot, tiers=None):
    w, h = image.width(), image.height()
    if h < 450 or w/h < 1.5:
        raise ValueError("请使用横屏 PC 游戏窗口")
    scale = _shop(image)

    def shop(x, y):
        return round(w-x*scale*h/720), round(h-y*scale*h/720)

    def board(point):
        return tuple(round(v*h/720) for v in point)

    end = column = None
    if op == "refresh":
        start = shop(82, 260)
    elif op == "buy" and 1 <= slot <= 6:
        start = shop(266 + (slot-1)*162, 116)
    elif op in ("equip", "sell") and 0 <= slot < 10:
        rgb = _load_rgb(image.scaledToHeight(720, Qt.SmoothTransformation))
        column, point = _bench(rgb, slot, tiers if tiers is not None else {slot: 3})
        unit = board(point)
        if op == "equip":
            # Picking up equipment collapses the shop. The camera zooms in
            # before release, so the open-shop badge only verifies the source slot.
            start = board(_coin(rgb))
            end = board((rgb.shape[1]/2 + (column-5)*99, 608))
        else:
            start, end = unit, shop(92, 111)
    else:
        raise ValueError("操作或槽位无效")
    return dict(width=w, height=h, scale=scale, start=start, end=end, benchColumn=column)
