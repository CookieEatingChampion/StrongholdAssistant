"""Locate one PC test gesture in a client-only frame. Never send input here."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .battle_units import _SYMBOLS, scan as _scan
from .scene_geometry import Badge
from .ban_image import _load_rgb
from .paths import ASSETS
from .shop_themes import _gray, _nodes, _template


class ShopNotReady(ValueError):
    pass


class BenchNotReady(ValueError):
    """The live bench has not settled into the expected layout yet."""


@lru_cache(maxsize=1)
def _shop_templates():
    return np.stack([_template(_nodes()[f"Scene{theme}{state}"]["template"][0])
                     for theme in ("Original", "Ursus", "Closure") for state in ("Normal", "Frozen")])


def _shop(image):
    # All six 40px freeze-button references use the same normalized windows.
    refs = _shop_templates()
    matches = []
    for scale in (.9, 1.):
        frame = image.scaledToHeight(round(720 / scale), Qt.SmoothTransformation)
        patch = _gray(frame.copy(frame.width()-308, frame.height()-294, 60, 60))
        windows = np.lib.stride_tricks.sliding_window_view(patch, refs.shape[1:])
        windows = windows - windows.mean((-1, -2), keepdims=True)
        norms = np.maximum(1, np.sqrt(np.einsum("ijkl,ijkl->ij", windows, windows)))
        scores = np.einsum("ijkl,tkl->tij", windows, refs) / norms
        score = float(scores.max())
        if score >= .90:
            return scale
        matches.append((score, scale))
    score, scale = max(matches)
    if score < .68:
        raise ShopNotReady(f"未定位展开的商店（{score:.2f}），请展开商店并保持游戏画面可见")
    return scale


@lru_cache(maxsize=48)
def _item_template(name, size):
    icon = QImage(str(Path(ASSETS) / "equip" / (name + ".png")))
    if icon.isNull():
        raise ValueError(f"缺少{name}图标")
    tile = icon.scaledToHeight(size, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBA8888)
    rgba = np.frombuffer(tile.bits(), np.uint8).reshape(size, size, 4)
    y, x = np.where(rgba[:, :, 3] > 230)
    ref = rgba[y, x, :3].astype('f')
    return y[::6] - round(size*.6), x[::6] - size//2, ref[::6]


_PITCH = 77.5
_CONSUMABLES = {"盟约之币", "随身身份牌"}


def _equipment_cells(width, badges):
    # Markers calibrate row direction only. Never drag from the marker itself.
    cells = {}
    for badge in badges:
        if not (311 <= badge.y <= 353 and badge.score >= .65):
            continue
        x = badge.x + 28
        column = round((x-width/2)/_PITCH + 5)
        if 4 <= column <= 8 and abs(x-width/2-(column-5)*_PITCH) <= 17:
            if column not in cells or cells[column].score < badge.score:
                cells[column] = badge
    return cells


def _discard_cell(rgb, badges, loose, slot):
    target = next((i for i in loose if i.get("discard") and i["col"] == slot), None)
    if not target or target["name"] not in {"灵巧涡轮手套", "精准狙击镜", "谢拉格不融冰", "战栗维式重锤", "加速维式重锤",
                                         "坚固维式重锤", "灼燃维式重锤", "电流维式重锤"}:
        raise ValueError("无效的销毁目标")
    return _equipment_cell(rgb, badges, loose, target["name"], slot, discard=True)


def _matching_columns(rgb, cells, name, tier):
    # Only needed to break a tie between different items of the same tier.
    if name == "盟约之币" or not (Path(ASSETS) / "equip" / (name + ".png")).is_file():
        return set()
    matches = set()
    for col, badge in cells.items():
        x, y = badge.x + 28, badge.y + 43
        if badge.tier != tier or not 45 <= x < rgb.shape[1]-45:
            continue
        ys, xs = np.mgrid[y+16:y+44, x-10:x+11].reshape(2, -1, 1)
        for size in (46, 50, 54, 56, 58, 60, 62):
            dy, dx, ref = _item_template(name, size)
            pixels = rgb[ys+dy, xs+dx]
            errors = np.abs(pixels-ref).mean(2)
            # A reserve portrait can hide the lower half of an ID card.
            # Only use the printed upper strip to disambiguate tier-I cells.
            upper = dy <= -8
            if errors.mean(1).min() <= 29 or (
                    name == "随身身份牌" and upper.sum() >= 12 and errors[:, upper].mean(1).min() <= 27):
                matches.add(col)
                break
    return matches


def _equipment_cell(rgb, badges, loose, name, slot=None, *, discard=False):
    """Project the listener's equipment slots onto the five 720p grid centres."""
    loose = loose or []
    slots = {i["col"]: i for i in loose}
    failure = ("盟约之币尚未同步槽位" if name == "盟约之币" else
               ("未定位待销毁装备 · " if discard else "未定位待分配装备 · ") + name)
    targets = {c for c, item in slots.items() if item["name"] == name}
    if not targets or len(slots) != len(loose) or not all(0 <= c < 10 for c in slots):
        raise ValueError(failure)
    if slot is not None and slot not in targets:
        raise ValueError(failure)
    # Consumables of either quality can be used in any order. Worn items and
    # destruction must address the exact instance selected by the planner.
    if name not in _CONSUMABLES:
        if slot is None:
            raise ValueError(failure)
        targets = {slot}
    tier = 1 if name in _CONSUMABLES else slots[slot].get("tier")
    if tier is None:
        raise ValueError(failure)
    width = rgb.shape[1]
    cells = _equipment_cells(width, badges)
    marked = {col for col, badge in cells.items() if badge.tier == tier}

    def center(col):
        return width / 2 + (col - 5) * _PITCH, 401

    others = [item for c, item in slots.items() if c not in targets and item.get("tier") in (tier, None)]
    if marked and not others and len(marked) <= len(targets):
        return center(max(marked))

    # Missing markers are allowed. Use any target shared by every compatible
    # projection, even when its own icon and tier marker are completely hidden.
    layouts = []
    for origin, step in ((8, -1), (9, -1), (4, 1), (0, 1)):
        positions = {origin + step*c: c for c in slots}
        if not all(4 <= col <= 8 for col in positions):
            continue
        if any(col not in positions or
               (tier if positions[col] in targets else slots[positions[col]].get("tier")) not in (None, badge.tier)
               for col, badge in cells.items()):
            continue
        layouts.append({col for col, c in positions.items() if c in targets})
    if layouts:
        common = set.intersection(*layouts)
        if common:
            return center(max(common & marked or common))

    if others and len(marked) == len(targets) + len(others) and all(i["name"] != name for i in others):
        matches = _matching_columns(rgb, cells, name, tier)
        excluded = set()
        for other in {i["name"] for i in others}:
            excluded.update(_matching_columns(rgb, cells, other, tier))
        possible = marked - excluded
        if not matches & excluded:
            if len(matches) == len(targets):
                return center(max(matches))
            if not discard and len(possible) == len(targets):
                return center(max(possible))
    raise ValueError(failure + " · 装备栏方向不明确")


def scan(rgb, *, equipment=False, bench=False, field=False):
    # The scanner ignores its first 80 rows and needs a 22px edge margin.
    # Preserve the original even sampling grid and return full-client coordinates.
    top = 0 if field else 220 if equipment else 288
    bottom = 454 if bench else 380 if equipment else 334
    hits = _scan(rgb[top:bottom].mean(2, dtype="f"), _SYMBOLS)
    return [Badge(b.x, b.y + top, b.tier, b.score, b.radius) for b in hits]


def _bench(rgb, slot, tiers, badges=None, eligible=()):
    if badges is None:
        badges = scan(rgb, bench=True)
    badges = [b for b in badges if 374 <= b.y <= 427 and b.score >= .65]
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
            # Resolve orientation from the whole row first. Otherwise a hidden
            # target could cause an unrelated same-tier mirror to be sold.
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
    tied = len(ranked) > 1 and candidates[ranked[0]][0] == candidates[ranked[1]][0]
    if (not ranked or (tied and 9-slot not in eligible) or
            not candidates[ranked[0]][1] or candidates[ranked[0]][1].tier != tiers.get(slot)):
        seen = "、".join(f"{b.x}:{b.tier}阶" for b in badges) or "无"
        raise BenchNotReady(f"备战区槽位 {slot+1} 无法唯一匹配干员 · 画面阶数牌 {seen}")
    col = ranked[0]
    hit = candidates[col][1]
    return col, (hit.x+31, hit.y+57)


def _layouts(width, badges, field):
    # Fit the camera against all deployed tiers, not just the requested unit.
    from .scene_geometry import ROWS
    center = width/2
    layouts = []
    for offset in (3, 3.5, 5, 5.5):
        matched = {}
        for (r, c), level in field.items():
            top, pitch = ROWS[False][r]
            x = center+(c-offset)*pitch
            hits = [b for b in badges if b.tier == level and b.score >= .67
                    and abs(b.y-top) <= 20 and abs(b.x+28-x) < 17]
            if len(hits) == 1:
                matched[r, c] = hits[0]
        layouts.append((offset, matched))
    support = max(len(m) for _, m in layouts)
    return [(offset, m) for offset, m in layouts if support and len(m) == support]


def _deploy(width, destination, badges, field):
    from .scene_geometry import ROWS
    if not destination or len(destination) != 2 or not field:
        raise ValueError("缺少上场目标或场上定位参照")
    row, col = destination
    if not 0 <= row < 4 or not 1 <= col <= 7 or (row, col) in field:
        raise ValueError("上场格不可用")
    layouts = _layouts(width, badges, field)
    if len(layouts) != 1:
        raise ValueError("无法确认场上视角，未移动干员")
    offset, _ = layouts[0]
    top, pitch = ROWS[True][row]
    return width/2 + (col-offset)*pitch, top+62


def _field(width, row, col, tier, badges, field):
    from .scene_geometry import ROWS
    center = width/2
    layouts = _layouts(width, badges, field)
    hits = {m.get((row, col)) for _, m in layouts}
    if None in hits or len(hits) != 1:
        raise ValueError(f"场上第 {row+1} 排第 {col} 格无法唯一定位")
    b = hits.pop()
    top, pitch = ROWS[False][row]
    zoom_top, zoom_pitch = ROWS[True][row]
    x = b.x+28
    return (x, b.y+53), (center+(x-center)*zoom_pitch/pitch, zoom_top+(b.y-top)+62)


def locate(image, op, slot, tiers=None, targets=None, loose=None, field=None, destination=None):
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
    elif (op == "buy" and 1 <= slot <= 6) or (op == "reward" and 1 <= slot <= 3):
        start = shop(266 + (slot-1)*162, 116)
    elif op == "discard" and 0 <= slot < 10:
        rgb = _load_rgb(image.scaledToHeight(720, Qt.SmoothTransformation))
        badges = scan(rgb, equipment=True)
        start = board(_discard_cell(rgb, badges, loose or [], slot))
        end = shop(92, 111)
    elif op in ("equip", "sell", "give", "deploy") and 0 <= slot < 10:
        rgb = _load_rgb(image.scaledToHeight(720, Qt.SmoothTransformation))
        if targets is None:
            targets = [(-1, slot, 3)]
        badges = scan(rgb, equipment=op != "sell" and op != "deploy",
                      bench=any(r < 0 for r, _, _ in targets),
                      field=op == "deploy" or any(r >= 0 for r, _, _ in targets))
        eligible = {c for r, c, _ in targets if r < 0}
        errors = []
        for row, col, tier in sorted(targets, key=lambda u: (u[0] >= 0, u[1] != slot)):
            try:
                if row < 0:
                    column, point = _bench(rgb, col, tiers or {col: tier}, badges, eligible)
                    expanded = (rgb.shape[1]/2 + (column-5)*99, 608)
                else:
                    point, expanded = _field(rgb.shape[1], row, col, tier, badges, field or {(row, col): tier})
                break
            except ValueError as exc:
                errors.append(exc)
        else:
            raise errors[0] if errors else ValueError("没有可定位的干员")
        if op == "deploy":
            if column is None:
                raise ValueError("上场干员必须位于备战区")
            start, end = board(point), board(_deploy(rgb.shape[1], destination, badges, field))
        elif op == "give":
            item, = [i for i in loose if i.get("give")]
            if item["name"] not in ("灵巧涡轮手套", "精准狙击镜", "随身身份牌", "拟态物质") or column is None:
                raise ValueError("分配目标无效")
            start = board(_equipment_cell(rgb, badges, loose, item["name"], item["col"]))
            end = board(expanded)
        elif op == "equip":
            start = board(_equipment_cell(rgb, badges, loose, "盟约之币"))
            end = board(expanded)
        else:
            start, end = board(point), shop(92, 111)
    else:
        raise ValueError("操作或槽位无效")
    return dict(width=w, height=h, scale=scale, start=start, end=end, benchColumn=column)


def replacement_point(image, worn):
    """Match both columns by icon, independent of the order in the roster."""
    if len(worn) != 2 or "未识别装备" in worn:
        return None
    protected = {"精准狙击镜", "灵巧涡轮手套"}
    if all(name in protected for name in worn):
        return None
    rgb = _load_rgb(image.scaledToHeight(720, Qt.SmoothTransformation))
    w = rgb.shape[1]
    # The two red actions sit under their item columns on the right panel.
    for scale in (1., 1/.9, .9):
        centers = [w-round(d*scale) for d in (379, 139)]
        y = round(360+211*scale)
        def red(x):
            r, g, b = rgb[y-17:y+17, x-80:x+80].astype('f').transpose(2, 0, 1)
            return ((r > 105) & (r > g*1.6) & (r > b*1.6)).mean()
        if not all(red(x) > .62 for x in centers):
            continue
        def score(column, name):
            x = centers[column] - round(62*scale)
            top = round(360-29*scale)
            ys, xs = np.mgrid[top-6:top+7, x-6:x+7].reshape(2, -1, 1)
            best = float("inf")
            for size in (round(k*scale) for k in (52, 54, 56, 58, 60)):
                dy, dx, ref = _item_template(name, size)
                pixels = rgb[ys+dy+round(size*.1), xs+dx]
                best = min(best, float(np.abs(pixels-ref).mean((1, 2)).min()))
            return best
        scores = [{name: score(i, name) for name in set(worn) | protected} for i in range(2)]
        names = [min(s, key=s.get) for s in scores]
        if sorted(names) != sorted(worn) or any(s[n] > 28 for s, n in zip(scores, names)):
            continue
        for x, name, s in zip(centers, names, scores):
            if name not in protected and s[name]+6 < min(s[p] for p in protected):
                return round(x*image.height()/720), round(y*image.height()/720)
    return None


def replacement_confirmation_point(image, point):
    """Recognize the selected column's red outline and white confirmation checkbox."""
    frame = image.scaledToHeight(720, Qt.SmoothTransformation)
    x, y = (round(value * 720 / image.height()) for value in point)
    scale = (y - 360) / 211
    border_y = y - round(284 * scale)
    half_width = round(85 * scale)
    if x - half_width < 0 or x + half_width > frame.width():
        return None

    border = _load_rgb(frame.copy(x - half_width, border_y - 6, 2 * half_width, 13))
    r, g, b = border.astype("f").transpose(2, 0, 1)
    red = (r > 140) & (r > 1.6 * g) & (r > 1.6 * b)
    if (red.mean(axis=1) > .75).sum() < 2:
        return None

    radius = round(16 * scale)
    icon_x = x - round(45 * scale)
    icon = frame.copy(icon_x - radius, y - radius, 2 * radius, 2 * radius)
    white = _load_rgb(icon.scaled(32, 32, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)).min(axis=2) > 190
    sides = (
        white[8:24, 1:7].any(axis=1), white[8:24, 25:31].any(axis=1),
        white[1:7, 8:24].any(axis=0), white[25:31, 8:24].any(axis=0),
    )
    if all(side.mean() > .7 for side in sides) and white[11:23, 8:24].mean() > .12:
        return point
    return None
