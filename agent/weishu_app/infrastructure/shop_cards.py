"""从卫戍协议商店画面识别底部干员和装备卡框。"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage

from ..domain.text import normalize
from .ban_image import _load_rgb
from .ocr import RegionOcr


if TYPE_CHECKING:
    from numpy.typing import NDArray


# 在商店的实际截图中复现过的 OCR 写法。
_NAME_ALIASES = {"傑克": "杰克", "青积": "青枳", "罗比拉塔": "罗比菈塔"}


@dataclass(frozen=True)
class ShopCard:
    kind: str
    box: QRectF  # 相对截图宽高的坐标


def _card_kind(badge) -> str | None:
    import numpy as np

    low, high = np.percentile(badge, (20, 94))
    if high - low < 28:
        return None
    symbol = badge > (low + high) / 2
    if not .08 <= symbol.mean() <= .78:
        return None

    # 装备徽标是上方一个、下方两个相连的圆形。干员徽标会随职业变化。
    y, x = np.ogrid[2:23, 2:24]
    equipment = ((x - 12.5) ** 2 + (y - 8.3) ** 2 <= 5.4 ** 2)
    equipment |= ((x - 7) ** 2 + (y - 18) ** 2 <= 4.6 ** 2)
    equipment |= ((x - 18) ** 2 + (y - 18) ** 2 <= 4.6 ** 2)
    similarity = (symbol & equipment).sum() / (symbol | equipment).sum()
    return "equipment" if similarity >= .58 else "operator"


def _shop_frame(image: QImage) -> QImage:
    return image if image.height() == 720 else image.scaledToHeight(720, Qt.SmoothTransformation)


def _name_roi(card: ShopCard, frame: QImage) -> tuple[int, int, int, int]:
    left = round(card.box.x() * frame.width())
    top = round(card.box.y() * frame.height())
    return left + 36, top + 153, 114, 28


def detect_shop_cards(image: QImage) -> list[ShopCard]:
    import numpy as np

    if image.isNull() or image.width() < image.height():
        return []
    frame = _shop_frame(image)
    band_top = 500
    colors = _load_rgb(frame.copy(0, band_top, frame.width(), frame.height() - band_top))
    red, green, blue = colors.transpose(2, 0, 1)
    # 金额不足会整体压暗卡牌，紫蓝色的相对色差仍在。
    purple = (blue >= 55) & (blue > 1.44 * green + 4) & (blue > 1.30 * red + 8)
    warm = (red > 90) & (red > 1.60 * green + 12) & (red > 1.38 * blue + 9)
    cyan = (green > 85) & (green > 1.65 * red + 15) & (blue > .94 * green)
    badge_color = purple | warm
    accents = badge_color | cyan
    ice = (green > 90) & (green > 1.35 * red + 5) & (blue > green.astype("int16") + 9)
    minimum = colors.min(axis=2)
    neutral = colors.max(axis=2) - minimum < 52
    label_background = (minimum > 84) & neutral
    width = frame.width()
    candidates = []
    for y in range(656 - band_top, 671 - band_top):
        # 灰卡保留阶级配色，五阶和六阶的职业徽标底色为橙红或玫红。
        badge_columns = badge_color[y + 3:y + 22].mean(axis=0)
        left_edges = (badge_columns > .65) & (np.r_[0, badge_columns[:-1]] < .46)
        right_support = np.maximum.reduce([badge_columns[i:i + width - 28] for i in range(22, 26)])
        starts = np.flatnonzero(left_edges[:-28] & (right_support > .65))
        for badge_x in starts:
            left = int(badge_x) - 7
            if not 0 <= left <= width - 156 or badge_columns[badge_x + 28] > .35:
                continue
            label = label_background[y + 3:y + 22, left + 39:left + 140].mean()
            if label < .60:
                continue
            top = y - 154
            tag = accents[top + 3:top + 22, left + 8:left + 51].mean()
            rail = accents[y + 34:y + 44, left + 10:left + 112].mean()
            high_tier = warm[y + 3:y + 22, badge_x].mean() > .65
            if tag < .32 or rail < (.12 if high_tier else .40):
                continue
            kind = _card_kind(minimum[y + 2:y + 23, badge_x + 2:badge_x + 24])
            if kind is None:
                continue
            # 徽标上下两端都有底色，卡边应从同一个徽标起点计算。
            badge = badge_color[y:y + 25, badge_x + 1:badge_x + 25]
            score = (label + tag + rail + 1.5 * (badge[:3].mean() + badge[-3:].mean())
                     - badge_color[y - 2:y, badge_x + 2:badge_x + 24].mean())
            candidates.append((score, left, int(top), kind))

        # 冰层掩盖徽标和边条的原色。名称栏与底边应同时带冰色，徽标两侧仍有亮度落差。
        if ice[y + 34:y + 44].sum() < 550:
            continue
        columns = green[y + 3:y + 17].mean(axis=0)
        slots = width - 156 + 1
        left_drop = columns[5:5 + slots] - columns[8:8 + slots]
        right_rise = columns[33:33 + slots] - columns[30:30 + slots]
        for left in np.flatnonzero((left_drop > 18) & (right_rise > 18)):
            label = ice[y + 3:y + 22, left + 39:left + 140].mean()
            rail = ice[y + 34:y + 44, left + 10:left + 112].mean()
            top = y - 154
            tag_start = accents[top + 10:top + 22, left + 7:left + 17].mean()
            if label < .45 or rail < .55 or tag_start < .55:
                continue
            # 避开徽标底部较重的冰层，逐行扣除渐变后比较浅色图案。
            badge = green[y + 1:y + 22, left + 7:left + 33]
            background = np.median(badge[:, [0, 1, 24, 25]], axis=1, keepdims=True)
            kind = _card_kind(badge[:, 2:24] - background)
            if kind is not None:
                upper_edge = green[y - 3:y + 3, left + 9:left + 30]
                top_drop = upper_edge[:3].mean() - upper_edge[3:].mean()
                score = label + rail + tag_start + (left_drop[left] + right_rise[left] + top_drop) / 30
                candidates.append((score, int(left), int(top), kind))
    found = []
    for _, left, top, kind in sorted(candidates, key=lambda card: (-card[0], card[1])):
        if all(abs(left - previous) >= 156 for previous, _, _ in found):
            found.append((left, top, kind))
    if not found:
        return []
    # 卡牌共用一排，统一上沿，避免名称字形或职业图标导致某一张独自下移。
    top = int(round(np.median([top for _, top, _ in found])))
    return [ShopCard(kind, QRectF(left / width, (top + band_top) / 720, 156 / width, 203 / 720))
            for left, _, kind in sorted(found)]


def _match_name(lines: list[dict], catalog: dict[str, str]) -> str | None:
    ids = set()
    for line in lines:
        if line["score"] < .65:
            continue
        text = normalize(line["text"]).casefold()
        operator_id = catalog.get(text) or catalog.get(_NAME_ALIASES.get(text, ""))
        if operator_id:
            ids.add(operator_id)
    return next(iter(ids)) if len(ids) == 1 else None


def identify_shop_operators(image: QImage, cards: list[ShopCard],
                            catalog: dict[str, str]) -> list[tuple[ShopCard, str]]:
    """读取干员卡片名称栏，返回已匹配的卡片与干员 ID。"""
    operators = [card for card in cards if card.kind == "operator"]
    if not operators:
        return []
    frame = _shop_frame(image)
    reader = RegionOcr(frame)
    recognized = []
    for card in operators:
        # 跳过职业徽标和立绘，只读取卡片底部的名称。
        roi = _name_roi(card, frame)
        operator_id = _match_name(reader.read(roi, only_rec=True), catalog)
        if operator_id is None:
            operator_id = _match_name(reader.read(roi), catalog)
        if operator_id is None:
            operator_id = _match_name(reader.read(roi, only_rec=True, enhance=True), catalog)
        if operator_id is not None:
            recognized.append((card, operator_id))
    return recognized


def is_battle_frame(image: QImage) -> bool:
    """识别战斗 HUD 中央的击杀数/敌人数，避免把战斗误报为商店缺失。"""
    frame = _shop_frame(image)
    if frame.isNull() or frame.width() < 900:
        return False
    width = frame.width()
    roi = (round(width * .47), 18, round(width * .11), 65)
    lines = RegionOcr(frame).read(roi)
    return any(line["score"] >= .70 and
               re.search(r"(?<!\d)\d{1,3}/\d{1,3}(?!\d)", line["text"])
               for line in lines)


def _name_signature(frame: QImage, card: ShopCard) -> NDArray:
    import numpy as np

    x, y, w, h = _name_roi(card, frame)
    gray = _load_rgb(frame.copy(x, y, w - 12, h))[:, :, 1]
    # 每行用相对亮度提取文字，减轻资金不足和冻结渐变对比较的影响。
    ink = np.maximum(np.percentile(gray, 72, axis=1, keepdims=True) - gray, 0)
    return ink >= max(9, np.percentile(ink, 95) * .40)


def _same_name(first: NDArray, second: NDArray) -> bool:
    import numpy as np

    if np.array_equal(first, second):
        return True
    total = np.count_nonzero(first) + np.count_nonzero(second)
    if total < 28:
        return True

    # 卡框定位有少量抖动，允许名称栏水平或垂直偏移几个像素。
    height, width = first.shape
    inner = first[2:-2, 2:-2]
    for y in range(5):
        for x in range(5):
            overlap = np.count_nonzero(inner & second[y:y + height - 4, x:x + width - 4])
            if 2 * overlap >= .73 * total:
                return True
    return False


@dataclass
class _TrackedSlot:
    x: int
    card: ShopCard
    name: NDArray
    stable: bool = False
    attempts: int = 0
    operator_id: str | None = None
    candidate: NDArray | None = None
    candidate_hits: int = 0
    known_names: list[NDArray] | None = None
    previous_id: str | None = None
    previous_names: list[NDArray] | None = None

    @property
    def pending(self) -> bool:
        return self.operator_id is None and self.attempts < 2


class ShopSlotTracker:
    """Keep recognized names until the same shop slot shows a different label."""

    def __init__(self) -> None:
        self._width = 0
        self._slots: list[_TrackedSlot] = []

    def observe(self, image: QImage, cards: list[ShopCard]) -> list[ShopCard]:
        operators = [card for card in cards if card.kind == "operator"]
        if not operators:
            self._slots.clear()
            return []
        frame = _shop_frame(image)
        width = frame.width()
        previous = self._slots if width == self._width else []
        self._slots = []
        self._width = width
        for card in operators:
            x = round(card.box.x() * width)
            signature = _name_signature(frame, card)
            slot = next((entry for entry in previous if abs(entry.x - x) <= 8), None)
            if slot is None:
                slot = _TrackedSlot(x, card, signature)
            elif any(_same_name(name, signature) for name in (slot.known_names or [slot.name])):
                slot.card = card
                slot.stable = True
                slot.candidate = None
                slot.candidate_hits = 0
            else:
                if slot.candidate is not None and _same_name(slot.candidate, signature):
                    slot.candidate_hits += 1
                else:
                    slot.candidate = signature
                    slot.candidate_hits = 1
                if slot.candidate_hits >= 3:
                    slot = _TrackedSlot(x, card, signature, stable=True,
                                        previous_id=slot.operator_id,
                                        previous_names=slot.known_names or [slot.name])
                else:
                    slot.card = card
            self._slots.append(slot)
        return [slot.card for slot in self._slots if slot.stable and slot.pending]

    def complete(self, cards: list[ShopCard], recognized: list[tuple[ShopCard, str]]) -> None:
        attempted = {id(card) for card in cards}
        matches = {id(card): operator_id for card, operator_id in recognized}
        for slot in self._slots:
            if id(slot.card) in attempted:
                slot.attempts += 1
                slot.operator_id = matches.get(id(slot.card))
                if slot.operator_id is not None:
                    if slot.operator_id == slot.previous_id:
                        slot.known_names = [*(slot.previous_names or []), slot.name][-4:]
                    else:
                        slot.known_names = [slot.name]
                    slot.previous_id = None
                    slot.previous_names = None

    @property
    def waiting(self) -> bool:
        return any(slot.pending for slot in self._slots)

    @property
    def recognized(self) -> list[tuple[ShopCard, str]]:
        return [(slot.card, slot.operator_id) for slot in self._slots if slot.operator_id is not None]
