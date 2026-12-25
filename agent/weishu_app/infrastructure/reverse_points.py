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


def _coin_template(size):
    return _item_template("盟约之币", size)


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


def _equipment_cells(rgb, badges):
    center = rgb.shape[1]/2
    cells = {}
    for badge in badges:
        if not (311 <= badge.y <= 353 and badge.score >= .65):
            continue
        x = badge.x + 28
        column = round((x-center)/77.5 + 5)
        if 0 <= column <= 9 and abs(x-center-(column-5)*77.5) <= 17:
            cells[column] = (badge, x, badge.y+43)
    return cells


def _discard_cell(rgb, badges, loose, slot):
    target = next((i for i in loose if i.get("discard") and i["col"] == slot), None)
    if not target or target["name"] not in {"谢拉格不融冰", "战栗维式重锤", "加速维式重锤",
                                         "坚固维式重锤", "灼燃维式重锤", "电流维式重锤"}:
        raise ValueError("无效的销毁目标")
    return _loose_cell(rgb, badges, loose, target, "未定位待销毁装备")


def _loose_cell(rgb, badges, loose, target, failure):
    slot = target["col"]
    # Require the actual icon and tier. A slot alone could point at a different
    # item after overflow refills or a merge. Never guess between duplicates.
    copies = sum(i["name"] == target["name"] for i in loose)
    if copies != 1 and not target.get("give"):
        raise ValueError("同名装备无法区分，已取消操作")
    cells = _equipment_cells(rgb, badges)
    # A character may cover the bottom half. Accept the cell centre only
    # when the full visible tier layout agrees and the target tier is unique.
    if len(cells) == len(loose) >= 2 and sum(i.get("tier") == target["tier"] for i in loose) == 1:
        for origin, step in ((8, -1), (9, -1), (4, 1), (0, 1)):
            layout = {origin + step*i["col"]: i.get("tier") for i in loose}
            if layout == {col: cell[0].tier for col, cell in cells.items()}:
                return cells[origin + step*slot][1:]
    matches = []
    for badge, x, y in cells.values():
        if badge.tier != target["tier"] or not 45 <= x < rgb.shape[1]-45:
            continue
        ys, xs = np.mgrid[y+16:y+44, x-10:x+11].reshape(2, -1, 1)
        best = float("inf")
        for size in (46, 50, 54, 56, 58, 60, 62):
            dy, dx, ref = _item_template(target["name"], size)
            pixels = rgb[ys+dy, xs+dx]
            best = min(best, float(np.abs(pixels-ref).mean((1, 2)).min()))
        if best <= 29:
            matches.append((x, y))
    if not matches or len(matches) > copies:
        raise ValueError(f"{failure} · {target['name']}")
    return matches[0]


def _coin_cell(rgb, badges, loose):
    # Equipment is one row above the bench. The bottom of its icon may be
    # completely covered by a character, but its tier badge stays visible.
    cells = _equipment_cells(rgb, badges)
    coins = {item["col"] for item in loose or [] if item["name"] == "盟约之币"}
    occupied = {item["col"] for item in loose or []}
    first = [pos for badge, *pos in cells.values() if badge.tier == 1]
    if coins and len(first) == 1 and all(i["name"] == "盟约之币" or
                                      i.get("tier", 1) not in (None, 1) for i in loose):
        return tuple(first[0])
    # Determine equipment ordering independently of operator ordering.
    orders = [{9-i for i in occupied}, occupied]
    matches = [len(set(cells) & order) for order in orders]
    if coins and not any(i["name"] == "随身身份牌" for i in loose) and max(matches) >= 2 and matches[0] != matches[1]:
        mapped = {9-i for i in coins} if matches[0] > matches[1] else coins
        for col in sorted(mapped):
            if col in cells and cells[col][0].tier == 1:
                return cells[col][1:]
    # Compare only the visible upper face, locally around each tier-I cell.
    best = None
    for badge, x, y in cells.values():
        if badge.tier != 1 or x < 42 or x+42 >= rgb.shape[1]:
            continue
        for size in (38, 42, 46, 50):
            dy, dx, ref = _coin_template(size)
            mask = dy <= 0
            ys, xs = np.mgrid[y+22:y+40, x-8:x+9].reshape(2, -1, 1)
            pixels = rgb[ys+dy[mask], xs+dx[mask]]
            error = float(np.abs(pixels-ref[mask]).mean((1, 2)).min())
            if best is None or error < best[0]:
                best = (error, x, y)
    if best and best[0] <= 18:
        return best[1:]
    x, y = _coin(rgb)
    for badge, cx, cy in cells.values():
        if badge.tier == 1 and abs(cx-x) < 20 and abs(cy+30-y) < 20:
            return cx, cy
    return x, y


def _bench(rgb, slot, tiers, badges=None, eligible=()):
    if badges is None:
        badges = scan(rgb.mean(2, dtype='f'), _SYMBOLS)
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
            if not hit or hit.tier != tiers.get(slot):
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
    tied = len(ranked) > 1 and candidates[ranked[0]][0] == candidates[ranked[1]][0]
    if not ranked or (tied and 9-slot not in eligible):
        seen = "、".join(f"{b.x}:{b.tier}阶" for b in badges) or "无"
        raise ValueError(f"备战区槽位 {slot+1} 无法唯一匹配干员 · 画面阶数牌 {seen}")
    col = ranked[0]
    hit = candidates[col][1]
    return col, (hit.x+31, hit.y+57)


def _field(width, row, col, tier, badges, field):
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
        layouts.append(matched)
    support = max(map(len, layouts))
    hits = {m.get((row, col)) for m in layouts if len(m) == support}
    if not support or None in hits or len(hits) != 1:
        raise ValueError(f"场上第 {row+1} 排第 {col} 格无法唯一定位")
    b = hits.pop()
    top, pitch = ROWS[False][row]
    zoom_top, zoom_pitch = ROWS[True][row]
    x = b.x+28
    return (x, b.y+53), (center+(x-center)*zoom_pitch/pitch, zoom_top+(b.y-top)+62)


def locate(image, op, slot, tiers=None, targets=None, loose=None, field=None):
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
        badges = scan(rgb.mean(2, dtype='f'), _SYMBOLS)
        start = board(_discard_cell(rgb, badges, loose or [], slot))
        end = shop(92, 111)
    elif op in ("equip", "sell", "give") and 0 <= slot < 10:
        rgb = _load_rgb(image.scaledToHeight(720, Qt.SmoothTransformation))
        badges = scan(rgb.mean(2, dtype='f'), _SYMBOLS)
        if targets is None:
            targets = [(-1, slot, 3)]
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
                errors.append(str(exc))
        else:
            raise ValueError(errors[0] if errors else "没有可定位的干员")
        if op == "give":
            item, = [i for i in loose if i.get("give")]
            if item["name"] not in ("灵巧涡轮手套", "精准狙击镜", "随身身份牌") or column is None:
                raise ValueError("分配目标无效")
            start = board(_loose_cell(rgb, badges, loose, item, "未定位待分配装备"))
            end = board(expanded)
        elif op == "equip":
            start = board(_coin_cell(rgb, badges, loose))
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
