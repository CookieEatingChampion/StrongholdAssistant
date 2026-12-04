# -*- coding: utf-8 -*-
"""从「禁用盟约」界面截图里判断哪些盟约被禁。

主盟约 10 个一排，副盟约 10 + 6 个两排；每局图标顺序会变。
图标下的 OCR 文本提供名称，图标的亮绿或灰色提供状态。
"""
from __future__ import annotations

from itertools import combinations, pairwise

from PySide6.QtGui import QImage

from ..domain.ban_rules import NON_BANNABLE_SUB
from ..domain.text import normalize

MAIN_NAMES = ["炎", "谢拉格", "阿戈尔", "卡西米尔", "莱塔尼亚",
              "萨尔贡", "维多利亚", "叙拉古", "乌萨斯", "伊比利亚"]
SUB_NAMES = ["精准", "助力", "远见", "奇迹", "投资人", "突袭",
             "调和", "协防干员", "独行", "绝技",
             "奥术", "迅捷", "灵巧", "坚守", "不屈", "聚合"]

GREEN_MIN_FRACTION = .35


def _load_rgb(img: QImage):
    import numpy as np

    if img.isNull():
        raise ValueError("图片打不开")
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    raw = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())
    return raw[:, : w * 3].reshape(h, w, 3).astype(np.int16)


def _runs(on, gap: int) -> list[tuple[int, int]]:
    """合并短空隙，避免图标纹理或压缩把同一个亮块拆开。"""
    import numpy as np

    indices = np.flatnonzero(on)
    if not indices.size:
        return []
    return [(int(group[0]), int(group[-1])) for group in
            np.split(indices, np.flatnonzero(np.diff(indices) > gap + 1) + 1)]


def detect_ban_view(path: str | QImage, lines: list[dict] | None = None) -> dict:
    """返回禁用主副盟约、各图标的绿色像素百分比和失败原因。

    ok=False 时不要自动覆盖页面勾选，交给用户手动确认。
    """
    image = path if isinstance(path, QImage) else QImage(path)
    if image.isNull():
        raise ValueError(f"图片打不开：{path}")
    if lines is None:
        from .opening_ocr import recognize_opening

        return recognize_opening(image, include_boss=False).bans
    return _detect_image(image, lines)


def _label_words(text: str, vocabulary: list[str]) -> list[str]:
    """OCR 有时会把相邻格子的名称合并成一个文本框。"""
    remaining = normalize(text)
    words = []
    while remaining:
        name = next((n for n in vocabulary if remaining.startswith(n)), None)
        if name is None:
            return []
        words.append(name)
        remaining = remaining[len(name):]
    return words


def _row_labels(xs, y: float, dx: float, vocabulary: list[str],
                lines: list[dict]) -> list[str | None] | None:
    labels: list[str | None] = [None] * len(xs)
    for line in lines:
        box = line.get("box", [])
        if len(box) != 4 or line.get("score", 0) < .60:
            continue
        x, top, width, height = box
        dy = (top + height / 2 - y) / dx
        if not .38 <= dy <= .85:
            continue
        words = _label_words(line["text"], vocabulary)
        if not words or width > (len(words) + .36) * dx:
            continue
        center = x + width / 2
        start = round((center - xs[0]) / dx - (len(words) - 1) / 2)
        end = start + len(words)
        if not 0 <= start < end <= len(xs):
            continue
        if abs(center - (xs[start] + xs[end - 1]) / 2) > .34 * dx:
            continue
        if any(old is not None and old != new for old, new in zip(labels[start:end], words)):
            return None
        labels[start:end] = words
    return labels


def _complete_labels(labels: list[str | None], vocabulary: list[str]) -> list[str] | None:
    found = {name for name in labels if name is not None}
    gaps = labels.count(None)
    if gaps > 1 or len(found) + gaps != len(vocabulary):
        return None
    if gaps:
        labels[labels.index(None)] = next(iter(set(vocabulary) - found))
    return [name for name in labels if name is not None]


def failed_bans(reason: str) -> dict:
    return {"ok": False, "main": [], "sub": [], "scores": {}, "reason": reason}


def _detect_image(image: QImage, lines: list[dict],
                  icon_regions: list[tuple[int, int, int, int]] | None = None) -> dict:
    import numpy as np

    arr = _load_rgb(image)
    h, w, _ = arr.shape
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    mask = (2 * g - r - b > 70) & (g > 90)
    regions = icon_regions or [(0, 0, int(w * .75), h)]
    bands = []
    for x, y, rw, rh in regions:
        icons = mask[y:y + rh, x:x + rw]
        for top, bottom in _runs(icons.sum(axis=1) > max(3, w // 260), max(2, h // 180)):
            height = bottom - top + 1
            if not h * .025 <= height <= h * .15:
                continue
            projection = icons[top:bottom + 1].sum(axis=0)
            centers = [x + (lo + hi) / 2 for lo, hi in
                       _runs(projection > max(2, height // 14), max(2, height // 14))
                       if height * .36 <= hi - lo + 1 <= height * 1.6]
            if centers:
                bands.append((y + (top + bottom) / 2, height, np.array(centers)))
    bands.sort(key=lambda band: band[0])

    candidates = {}
    for (y1, h1, _), (y2, h2, sub_x), (y3, h3, _) in combinations(bands, 3):
        if (len(sub_x) < 5 or min(h1, h3) < .63 * h2
                or max(h1, h3) > 1.5 * h2 or not 1.15 <= (y2 - y1) / (y3 - y2) <= 1.8):
            continue
        # 至少五个亮图标落在十列中，最近的一对至多相隔两列。
        grids = set()
        for left, right in pairwise(sub_x):
            for gap in (1, 2):
                dx = (right - left) / gap
                if 1.05 <= dx / h2 <= 1.9:
                    grids.update((round(left - col * dx, 1), round(dx, 1))
                                 for col in range(10 - gap))
        for x0, dx in grids:
            xs = x0 + dx * np.arange(10)
            if xs[0] < .33 * dx or xs[-1] > w - .33 * dx:
                continue
            main_row = _row_labels(xs, y1, dx, MAIN_NAMES, lines)
            sub_first = _row_labels(xs, y2, dx, SUB_NAMES, lines)
            sub_last = _row_labels(xs[:6], y3, dx, SUB_NAMES, lines)
            if main_row is None or sub_first is None or sub_last is None:
                continue
            main_names = _complete_labels(main_row, MAIN_NAMES)
            sub_names = _complete_labels(sub_first + sub_last, SUB_NAMES)
            if main_names is None or sub_names is None:
                continue

            radius = max(3, round(dx * .22))
            if y1 < radius or y3 + radius >= h:
                continue
            yy, xx = np.ogrid[-radius:radius + 1, -radius:radius + 1]
            disc = xx * xx + yy * yy <= radius * radius
            values = {}
            active = set()
            for y, names in zip((y1, y2, y3), (main_names, sub_names[:10], sub_names[10:])):
                cy = round(y)
                for x, name in zip(xs, names):
                    cx = round(x)
                    patch = np.s_[cy - radius:cy + radius + 1, cx - radius:cx + radius + 1]
                    fraction = float(mask[patch][disc].mean())
                    # 灰色图标仍有明亮的图案。空白、拆行或被裁掉不能当成禁用。
                    if .12 < fraction < GREEN_MIN_FRACTION or g[patch][disc].std() < 12:
                        break
                    values[name] = round(fraction * 100, 1)
                    if fraction >= GREEN_MIN_FRACTION:
                        active.add(name)
                else:
                    continue
                break
            if len(values) != len(MAIN_NAMES) + len(SUB_NAMES) or not NON_BANNABLE_SUB <= active:
                continue
            main = tuple(name for name in MAIN_NAMES if name not in active)
            sub = tuple(name for name in SUB_NAMES if name not in active)
            if len(main) == len(sub) == 5:
                candidates[(main, sub)] = values

    if len(candidates) != 1:
        reason = ("找到多组可能的禁用结果" if candidates else "无法可靠匹配三排盟约名称和图标状态")
        return failed_bans(reason)
    (main, sub), values = next(iter(candidates.items()))
    return {"ok": True, "main": list(main), "sub": list(sub), "scores": values, "reason": ""}
