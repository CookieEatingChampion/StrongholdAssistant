"""从卫戍协议商店画面识别底部干员和装备卡框。"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage

from ..domain.text import normalize
from .ban_image import _load_rgb
from .ocr import RegionOcr
from .shop_themes import matches_zheya, round_theme, shop_theme, themed_battle, themed_slots


if TYPE_CHECKING:
    from numpy.typing import NDArray


# 在商店的实际截图中复现过的 OCR 写法。
_NAME_ALIASES = {"傑克": "杰克", "青积": "青枳", "罗比拉塔": "罗比菈塔"}


@dataclass(frozen=True)
class ShopCard:
    kind: str
    box: QRectF  # 相对截图宽高的坐标
    theme: str = "closure"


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
    if card.theme == "original":
        return left + 29, 672, 110, 26
    if card.theme == "ursus":
        return left + 38, 661, 108, 28
    return left + 36, top + 153, 114, 28


def detect_shop_cards(image: QImage) -> list[ShopCard]:
    import numpy as np

    if image.isNull() or image.width() < image.height():
        return []
    frame = _shop_frame(image)
    theme = shop_theme(frame)
    if theme != "closure":
        width = frame.width()
        return [ShopCard(kind, QRectF(x / width, 511 / 720, 156 / width, 203 / 720), theme)
                for x, kind in themed_slots(frame, theme)]
    # 只分析顶部阶数条与底部名称栏，跳过会播放流光的立绘。
    colors = np.concatenate((_load_rgb(frame.copy(0, 500, frame.width(), 40)),
                             _load_rgb(frame.copy(0, 652, frame.width(), 68))))
    # 拼接后，名称栏的原始 y 坐标减去 652 - 40。
    band_top = 652 - 40
    tag_offset = 154 - (band_top - 500)
    red, green, blue = colors.transpose(2, 0, 1).astype(np.float32, order="C")
    # 金额不足会整体压暗卡牌，紫蓝色的相对色差仍在。
    purple = (blue >= 55) & (blue > 1.44 * green + 4) & (blue > 1.30 * red + 8)
    warm = (red > 90) & (red > 1.60 * green + 12) & (red > 1.38 * blue + 9)
    cyan = (green > 85) & (green > 1.65 * red + 15) & (blue > .94 * green)
    badge_color = purple | warm
    accents = badge_color | cyan
    ice = (green > 90) & (green > 1.35 * red + 5) & (blue > green + 9)
    minimum = np.minimum(np.minimum(red, green), blue)
    neutral = np.maximum(np.maximum(red, green), blue) - minimum < 52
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
            top = y - tag_offset
            tag = accents[top + 3:top + 22, left + 8:left + 51].mean()
            rail = accents[y + 34:y + 44, left + 10:left + 112].mean()
            high_tier = warm[y + 3:y + 22, badge_x].mean() > .65
            if tag < .32 or (not high_tier and rail < .40):
                continue
            # 徽标上下两端都有底色，卡边应从同一个徽标起点计算。
            badge = badge_color[y:y + 25, badge_x + 1:badge_x + 25]
            score = (label + tag + rail + 1.5 * (badge[:3].mean() + badge[-3:].mean())
                     - badge_color[y - 2:y, badge_x + 2:badge_x + 24].mean())
            candidates.append((score, left, int(top), None))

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
            top = y - tag_offset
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
            if kind is None:
                y = top + tag_offset
                kind = _card_kind(minimum[y + 2:y + 23, left + 9:left + 31])
            if kind is not None:
                found.append((left, top, kind))
    if not found:
        return []
    # 卡牌共用一排，统一上沿，避免名称字形或职业图标导致某一张独自下移。
    top = int(round(np.median([top for _, top, _ in found])))
    # 从已知卡位推算同排漏检位置。徽标受流光遮挡时，仍可独立读取名称。
    anchor = found[0][0]
    y = top + tag_offset
    for left in range(anchor % 162, width - 155, 162):
        if any(abs(left - other) < 150 for other, _, _ in found):
            continue
        label = label_background[y + 3:y + 22, left + 39:left + 140]
        # 流光覆盖底边时，使用同排格距、名称底板、阶数条及徽标，不依赖底边。
        tag = accents[top + 3:top + 22, left + 8:left + 51].mean()
        badge = badge_color[y:y + 25, left + 7:left + 33].mean()
        # PC 光标可能遮住整个阶数条，强徽标和底边共同验证该格。
        rail = accents[y + 34:y + 44, left + 10:left + 112].mean()
        if label.mean() >= .60 and badge > .18 and (tag >= .25 or (rail >= .55 and badge >= .45)):
            found.append((left, top, "operator"))
    return [ShopCard(kind, QRectF(left / width, (top + 500) / 720, 156 / width, 203 / 720))
            for left, _, kind in sorted(found)]


def locate_shop(image: QImage, *, pc: bool) -> tuple[QImage, list[ShopCard], float]:
    """PC 有紧凑和标准两种布局。商店锚定右下角，按实际格距选择。"""
    frame = _shop_frame(image)
    if not pc or frame.isNull():
        return frame, detect_shop_cards(frame), 1.
    width = frame.width()
    compact = frame.copy(width - round(width * .9), 72, round(width * .9), 648)
    compact = compact.scaled(width, 720, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    layouts = [(compact, detect_shop_cards(compact), .9), (frame, detect_shop_cards(frame), 1.)]

    def rank(layout):
        _, cards, scale = layout
        aligned = sum(abs((width - card.box.x() * width - 344 + 81) % 162 - 81) <= 6
                      for card in cards)
        return aligned, len(cards), scale

    return max(layouts, key=rank)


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


def read_round(image: QImage) -> int | None:
    """按游戏中心定位回合标签，兼容三种主题与 PC 紧凑布局。"""
    if image.isNull() or image.width() < image.height():
        return None
    for factor in (1., .9):
        number = _read_round_badge(image, image.height() / 720 * factor)
        if number is not None:
            return number
    frame = _shop_frame(image)
    for factor in (1., .9):
        # PC 紧凑模式的顶部 HUD 相对屏幕中心缩放。
        hud = frame.copy((frame.width() - round(480 * factor)) // 2, 0,
                         round(480 * factor), round(72 * factor)).scaled(
                             480, 72, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        theme = round_theme(hud)
        if not theme:
            continue
        if theme == "ursus":
            # 横向降采样消除数字底板的竖条纹。
            badge = hud.copy(66, 24, 32, 18).scaled(16, 18, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            badge = hud.copy(78, 21, 38, 24)
            red, green, blue = _load_rgb(badge).transpose(2, 0, 1)
            if ((red > 100) & (abs(red - blue) < 25) & (abs(red - green) < 25)).mean() < .30:
                continue
        number = _round_number(badge.scaled(32, 25, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        if number:
            return number
    return None


def _read_round_badge(image: QImage, scale: float) -> int | None:
    badge = image.copy(round(image.width() / 2 - 156 * scale), round(19 * scale),
                       round(32 * scale), round(25 * scale)).scaled(32, 25, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    red, green, blue = _load_rgb(badge).transpose(2, 0, 1)
    if ((green > 135) & (blue > 150) & (green > red + 70)).mean() < .24:
        return None
    number = _round_number(badge)
    if number == 1:
        # A tight crop can truncate the second digit. Retry with a wider margin.
        wide = image.copy(round(image.width() / 2 - 160 * scale), round(19 * scale),
                          round(40 * scale), round(25 * scale))
        alt = _round_number(wide.scaled(64, 40, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        if alt is not None and 10 <= alt <= 15:
            return alt
    return number or _round_number(badge.copy(2, 1, 28, 23))


def _round_number(badge: QImage) -> int | None:
    for line in RegionOcr(badge).read((0, 0, badge.width(), badge.height()), only_rec=True):
        text = re.sub(r"\s+", "", line["text"]).replace("？", "?")
        if line["score"] >= .85:
            if text == "??":
                return 15
            if re.fullmatch(r"[1-9]|1[0-5]", text):
                return int(text)
    return None


class RoundTracker:
    def __init__(self):
        self.empty_frames = 0
        self.new_game = False
        self.current = 0
        self.candidate = None
        self.hits = 0

    def observe(self, number: int | None) -> int | None:
        if number is None:
            self.empty_frames += 1
            if self.empty_frames >= 12:
                self.new_game = True
        else:
            self.empty_frames = 0
            if number >= 10:
                self.new_game = False
        # Within a running game 10..15 often look like 1. A missing HUD
        # followed by a stable 1, or an explicit opening reset, starts a new game.
        if number == 1 and self.current >= 9 and not self.new_game:
            return None
        self.hits = self.hits + 1 if number == self.candidate else 1
        self.candidate = number
        if not number or number == self.current or self.hits < 2:
            return None
        if number < self.current and (number != 1 or self.hits < 3):
            return None
        self.current = number
        self.new_game = False
        return number


def equipment_sources(game) -> dict[str, set[str]]:
    sources = {}
    for op in game.operators.values():
        trait = op.trait_base or ""
        if not trait.startswith("「获得时」获得"):
            continue
        for item in game.equips:
            if item.name in trait or ("特殊维式重锤" in trait and item.name.endswith("维式重锤")
                                      and item.name != "终极维式重锤"):
                sources.setdefault("equip:" + item.name, set()).add(op.charId)
    return sources


def identify_shop_operators(image: QImage, cards: list[ShopCard],
                            catalog: dict[str, str]) -> list[tuple[ShopCard, str]]:
    """读取干员卡片名称栏，返回已匹配的卡片与干员 ID。"""
    operators = [card for card in cards if card.kind in ("operator", "equipment")]
    if not operators:
        return []
    frame = _shop_frame(image)

    recognized = []
    for card in operators:
        # 跳过职业徽标和立绘，只读取卡片底部的名称。
        x, y, w, h = _name_roi(card, frame)
        # 仅保留文字，去掉名称栏上下边缘，避开流光装饰。
        label = frame.copy(x, y + 2, w, h - 4)
        label = label.convertToFormat(QImage.Format_Grayscale8)
        if card.theme != "closure":
            label.invertPixels()
        reader = RegionOcr(label)
        roi = (0, 0, w, h - 4)
        lines = reader.read(roi, only_rec=True)
        operator_id = _match_name(lines, catalog)
        # 终端冻结渐变下“折桠”的末字可能被吞掉，复核完整字形。
        if (operator_id is None and card.theme == "original" and len(lines) == 1
                and lines[0]["text"].strip() == "折" and lines[0]["score"] >= .90
                and "折桠" in catalog and matches_zheya(frame, round(card.box.x() * frame.width()))):
            operator_id = catalog["折桠"]
        # 短名称右侧的流光和装饰可能被当成额外字符。
        if operator_id is None and _name_signature(frame, card)[:, 44:90].sum() <= 24:
            short = reader.read((1, 0, 42, h - 4), only_rec=True)
            operator_id = _match_name(short, catalog)
        if operator_id is None:
            operator_id = _match_name(RegionOcr(frame.copy(x, y, w, h)).read((0, 0, w, h), only_rec=True), catalog)
        if operator_id is None:
            lines = reader.read(roi, only_rec=True, enhance=True)
            operator_id = _match_name(lines, catalog)
            if operator_id is None:
                logging.getLogger("stronghold.capture").info("商店名称未匹配 x=%d OCR=%s", x, lines)
        if operator_id is not None:
            recognized.append((card, operator_id))
    return recognized


def is_battle_frame(image: QImage) -> bool:
    """识别战斗 HUD 中央的击杀数/敌人数，避免把战斗误报为商店缺失。"""
    frame = _shop_frame(image)
    if frame.isNull() or frame.width() < 900:
        return False
    if themed_battle(frame):
        return True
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
    if card.theme != "closure":
        gray = 255 - gray
    # 每行用相对亮度提取文字，减轻资金不足和冻结渐变对比较的影响。
    ink = np.maximum(np.percentile(gray, 72, axis=1, keepdims=True) - gray, 0)
    return ink >= max(9, np.percentile(ink, 95) * .40)


def _same_name(first: NDArray, second: NDArray, *, threshold: float = .73) -> bool:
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
            if 2 * overlap >= threshold * total:
                return True
    return False


@dataclass
class _TrackedSlot:
    x: int
    card: ShopCard
    name: NDArray
    stable: bool = False
    attempts: int = 0
    retry_at: float = 0.0
    hold_until: float = 0.0
    operator_id: str | None = None
    candidate: NDArray | None = None
    candidate_hits: int = 0
    misses: int = 0
    known_names: list[NDArray] | None = None
    previous_id: str | None = None
    previous_names: list[NDArray] | None = None

    @property
    def pending(self) -> bool:
        return self.operator_id is None and monotonic() >= self.retry_at


class ShopSlotTracker:
    """Keep recognized names until the same shop slot shows a different label."""

    def __init__(self, include_equipment: bool = False) -> None:
        self.include_equipment = include_equipment
        self._width = 0
        self._slots: list[_TrackedSlot] = []

    @property
    def positions(self) -> list[int]:
        return [slot.x for slot in self._slots]

    def changed_positions(self, image: QImage, cards: list[ShopCard]) -> set[int]:
        """只与已缓存的整排比较，不让刷新前的迟到帧改变基准。"""
        frame = _shop_frame(image)
        changed = set()
        for card in cards:
            if not self.include_equipment and card.kind != "operator":
                continue
            x = round(card.box.x() * frame.width())
            slot = next((s for s in self._slots if abs(s.x - x) <= 8), None)
            if slot is None or frame.width() != self._width:
                changed.add(x)
                continue
            signature = _name_signature(frame, card)
            if not any(_same_name(name, signature, threshold=.88) for name in (slot.known_names or [slot.name])):
                changed.add(slot.x)
        return changed

    def observe(self, image: QImage, cards: list[ShopCard], *, refresh=False,
                purchases: tuple[int, ...] = ()) -> list[ShopCard]:
        operators = [card for card in cards if self.include_equipment or card.kind == "operator"]
        if not cards:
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
                slot = _TrackedSlot(x, card, signature, stable=True)
            elif any(_same_name(name, signature) for name in (slot.known_names or [slot.name])):
                slot.stable = True
                slot.candidate = None
                slot.candidate_hits = 0
                if refresh and slot.operator_id:
                    # 点击不代表成功。重新校验同名槽位时仍显示上次确认的结果。
                    slot = _TrackedSlot(x, card, signature, stable=True,
                                        previous_id=slot.operator_id, previous_names=slot.known_names,
                                        hold_until=monotonic() + .32)
            else:
                if slot.candidate is not None and _same_name(slot.candidate, signature):
                    slot.candidate_hits += 1
                else:
                    slot.candidate = signature
                    slot.candidate_hits = 1
                if refresh or slot.candidate_hits >= 2:
                    logging.getLogger("stronghold.capture").info(
                        "商店槽位 x=%d 名称变化，复核 %s", x, slot.operator_id)
                    slot = _TrackedSlot(x, card, signature, stable=True,
                                        previous_id=slot.operator_id,
                                        previous_names=slot.known_names or [slot.name],
                                        hold_until=0 if refresh else monotonic() + .32)
                else:
                    slot.stable = False
            slot.misses = 0
            self._slots.append(slot)
        for slot in previous:
            if any(abs(entry.x - slot.x) <= 8 for entry in self._slots):
                continue
            x, y, w, h = _name_roi(slot.card, frame)
            label = _load_rgb(frame.copy(x, y, w, h))[:, :, 1]
            if (slot.card.theme == "closure" and slot.operator_id and (label > 84).mean() > .60 and slot.name.sum() >= 28
                    and any(_same_name(n, _name_signature(frame, slot.card))
                            for n in (slot.known_names or [slot.name]))):
                slot.misses = 0
                slot.stable = True
                self._slots.append(slot)
                continue
            slot.misses += 1
            if slot.misses < 2 and not any(abs(pos - slot.x) <= 8 for pos in purchases):
                slot.stable = False
                self._slots.append(slot)
            else:
                logging.getLogger("stronghold.capture").info(
                    "商店槽位 x=%d 已消失，原卡 %s", slot.x, slot.operator_id)
        self._slots.sort(key=lambda slot: slot.x)
        return self.pending_cards

    @property
    def pending_cards(self) -> list[ShopCard]:
        ready = [slot for slot in self._slots if slot.stable and slot.pending]
        return [slot.card for slot in sorted(ready, key=lambda slot: slot.attempts)]

    def next_read(self) -> ShopCard | None:
        return next(iter(self.pending_cards), None)

    @property
    def fingerprint(self) -> tuple | None:
        if any(not slot.stable or (slot.operator_id is None and slot.attempts < 2)
               for slot in self._slots):
            return None
        # 标准商店槽距 162，使用同排相对槽位，避免逐像素坐标漂移。
        return tuple((round((slot.x - self._width / 2) / 162), slot.operator_id)
                     for slot in self._slots)

    def complete(self, cards: list[ShopCard], recognized: list[tuple[ShopCard, str]]) -> None:
        attempted = {id(card) for card in cards}
        matches = {id(card): operator_id for card, operator_id in recognized}
        for slot in self._slots:
            if slot.stable and id(slot.card) in attempted:
                match = matches.get(id(slot.card))
                if slot.operator_id is not None:
                    continue
                slot.attempts += 1
                if match is None:
                    slot.retry_at = monotonic() + (.08, .25, .6, 1.5, 3)[min(slot.attempts - 1, 4)]
                else:
                    logging.getLogger("stronghold.capture").info(
                        "商店槽位 x=%d %s → %s，尝试 %d 次", slot.x, slot.previous_id, match, slot.attempts)
                    slot.operator_id = match
                    if slot.operator_id == slot.previous_id:
                        slot.known_names = [*(slot.previous_names or []), slot.name][-4:]
                    else:
                        slot.known_names = [slot.name]
                    slot.previous_id = None
                    slot.previous_names = None

    @property
    def unstable(self) -> bool:
        return any(not slot.stable for slot in self._slots)

    @property
    def waiting(self) -> bool:
        return any(slot.operator_id is None or not slot.stable for slot in self._slots)

    @property
    def recognized(self) -> list[tuple[ShopCard, str]]:
        now = monotonic()
        return [(slot.card, key) for slot in self._slots
                if (key := slot.operator_id or (slot.previous_id if now < slot.hold_until else None))]
