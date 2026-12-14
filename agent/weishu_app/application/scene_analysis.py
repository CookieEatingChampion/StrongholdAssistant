"""单帧场面分析。只将受控字段转换为文本，不转发截图或自由 OCR 原文。"""
from dataclasses import dataclass
import re
from unicodedata import normalize as unicode_normalize

from PySide6.QtGui import QImage

from ..domain.text import normalize
from ..infrastructure.ocr import RegionOcr
from ..infrastructure.shop_cards import (
    _shop_frame, identify_shop_operators, is_battle_frame, locate_shop, read_round,
)
from ..infrastructure.shop_themes import THEMES, _matches, _nodes, match_score


def _ocr(reader, key, dx=0):
    node = _nodes()["Scene" + key]
    x, y, w, h = node["roi"]
    if x + dx < 0 or x + dx + w > reader.image.shape[1]:
        return []
    return reader.read((x + dx, y, w, h), only_rec=node["only_rec"])


def _number(reader, key, dx=0, *, maximum=99):
    lines = _ocr(reader, key, dx)
    if len(lines) != 1 or lines[0]["score"] < .65:
        return None
    text = unicode_normalize("NFKC", lines[0]["text"]).strip()
    if key == "Remaining":
        text = text.split(":")[-1].strip()
    if re.fullmatch(r"[0-9]{1,3}", text) and int(text) <= maximum:
        return int(text)
    return None


def _cost(reader, shift):
    value = _number(reader, "UpgradeCost", shift)
    return value if value is not None else _number(reader, "UpgradeInner", shift)


def _roman_level(frame, theme, center):
    """识别 I～VI。I 的笔画间距恒定，V 的两笔向下收拢。"""
    import numpy as np
    from ..infrastructure.shop_themes import _gray

    x, y, w, h = _nodes()["Scene" + theme.title() + "Numeral"]["roi"]
    if center - 30 < 0:
        return None
    gray = _gray(frame.copy(x + center - 225, y, w, h))
    if theme == "closure":
        gray = 255 - gray

    def strokes(row):
        if np.ptp(row) < 35:
            return []
        active = row > row.min() + .58 * np.ptp(row)
        edges = np.flatnonzero(np.diff(np.r_[0, active, 0])).reshape(-1, 2)
        return [(a + b) / 2 for a, b in edges if 4 <= b - a <= 14 and a > 0 and b < w]

    upper = strokes(gray[1:4].mean(axis=0))
    lower = strokes(gray[h * 2 // 3:h * 2 // 3 + 2].mean(axis=0))
    if len(upper) != len(lower) or not 1 <= len(upper) <= 3:
        return None
    if abs((upper[0] + upper[-1]) / 2 - w / 2) > 7:
        return None
    convergence = np.diff(upper) - np.diff(lower)
    if len(upper) == 2 and convergence[0] >= 4:
        return 5
    if len(upper) == 3:
        if convergence[1] >= 4 and convergence[0] <= 1:
            return 4
        if convergence[0] >= 4 and convergence[1] <= 1:
            return 6
    if all(abs(v) <= 2 for v in convergence):
        return len(upper)
    return None


def _level(frame, reader, theme, first):
    # 升级卡位于整排商品左侧，购买后最左侧可能已空。
    title = theme.title()
    for center in (387, 225, 63):
        x = center + frame.width() - 1280
        if x >= first:
            continue
        shift = x - 225
        for level in range(1, 7):
            key = f"Scene{title}Level{level}"
            if key in _nodes() and _matches(frame, key, shift):
                return level, None if level == 6 else _cost(reader, shift)
        label = "".join(r["text"] for r in _ocr(reader, "UpgradeLabel", shift))
        if "满级" in label:
            return 6, None
        if "升级" in label:
            level = _roman_level(frame, theme, x)
            return level, None if level == 6 else _cost(reader, shift)
    return None, None


def _bonds(game, frame):
    reader = RegionOcr(frame)
    names = {item.name for item in game.bonds}
    found = {}
    for row in _ocr(reader, "Bonds", frame.width() // 2 - 640):
        name = row["text"].strip()
        if name not in names or row["score"] < .7:
            continue
        x, y, w, _ = row["box"]
        if 106 <= y <= 126:
            found[name] = _number(reader, "BondCount", x + w // 2 - 640, maximum=999)
    return found


def _value(number):
    return str(number) if number is not None else "待确认"


@dataclass(frozen=True)
class Scene:
    phase: str
    turn: int | None
    theme: str | None = None
    gold: int | None = None
    level: int | None = None
    upgrade: int | None = None
    refresh: int | None = None
    remaining: int | None = None
    frozen: bool | None = None
    cards: tuple = ()
    bonds: tuple = ()

    def text(self) -> str:
        lines = [f"阶段：{self.phase}　回合：{_value(self.turn)}"]
        if self.theme:
            lines.append("主题：" + THEMES[self.theme])
        if self.phase == "准备 · 商店展开":
            upgrade = "已满级" if self.level == 6 else _value(self.upgrade)
            freeze = {True: "已冻结", False: "未冻结", None: "待确认"}[self.frozen]
            lines.extend([f"金币：{_value(self.gold)}　等级：{_value(self.level)}　可放置：{_value(self.remaining)}",
                          f"升级费用：{upgrade}　刷新费用：{_value(self.refresh)}　冻结：{freeze}"])
            for slot, kind, name, price in self.cards:
                lines.append(f"右起第 {slot} 格 · {kind} · {name} · 价格 {_value(price)}")
            if not self.cards:
                lines.append("未识别到商品，请核对空位或遮挡")
        if self.bonds:
            lines.append("可见盟约及层数：" + "、".join(f"{n} {_value(v)}" for n, v in self.bonds))
        return "\n".join(lines)


def _client_frame(image: QImage) -> QImage:
    """仅在顶部存在纯色标题栏且剩余画面接近 16:9 时去掉窗口装饰。"""
    from ..infrastructure.shop_themes import _gray

    width = image.width()
    height = round(width * 9 / 16)
    extra = image.height() - height
    if 18 <= extra <= 84:
        band = _gray(image.copy(width // 4, 0, width // 2, extra + 4))
        if band[4:extra - 4].std() < 6:
            for y in range(extra - 2, extra + 1):
                if band[y].std() > 10 or abs(band[y].mean() - band[8].mean()) > 60:
                    return image.copy(0, y, width, height)
    return image


def analyze_scene(game, image: QImage) -> Scene:
    if image.isNull() or image.width() < image.height():
        raise ValueError("请提供完整的横屏游戏画面")
    frame = _shop_frame(_client_frame(image))
    turn = read_round(frame)
    shop, cards, _ = locate_shop(frame, pc=True)
    if not cards:
        if is_battle_frame(frame):
            return Scene("战斗", turn, bonds=tuple(_bonds(game, frame).items()))
        for theme in THEMES:
            if _matches(frame, "Scene" + theme.title() + "Collapsed", frame.width() - 1280):
                return Scene("准备 · 商店收起", turn, theme)
    theme = cards[0].theme if cards else None
    dx = shop.width() - 1280
    frozen = None
    for candidate in ([theme] if theme else THEMES):
        prefix = "Scene" + candidate.title()
        ice = match_score(shop, prefix + "Frozen", dx)
        normal = match_score(shop, prefix + "Normal", dx)
        if max(ice, normal) >= .72 and abs(ice - normal) > .025:
            theme, frozen = candidate, ice > normal
            break
    if not theme:
        return Scene("未识别到商店或战斗", turn)
    reader = RegionOcr(shop)
    gold = _number(reader, "Gold", dx, maximum=999)
    if gold is None:
        gold = _number(reader, "GoldInner", dx, maximum=999)
    if gold is None and theme == "original" and _matches(shop, "SceneOriginalZero", dx):
        gold = 0
    first = min((round(c.box.x() * shop.width()) for c in cards), default=shop.width())
    level, upgrade = _level(shop, reader, theme, first)
    catalog = {normalize(item.name).casefold(): item.name
               for item in (*game.operators.values(), *game.equips)}
    names = {id(c): n for c, n in identify_shop_operators(shop, cards, catalog)}
    items = []
    for card in cards:
        x = round(card.box.x() * shop.width())
        price = _number(reader, theme.title() + "Price", x - 936)
        if price is None:
            node = _nodes()["Scene" + theme.title() + "Price"]
            px, py, w, h = node["roi"]
            rows = reader.read((px + x - 936 + 3, py + 2, w - 6, h - 4), only_rec=True)
            if len(rows) == 1 and rows[0]["score"] >= .70:
                raw = unicode_normalize("NFKC", rows[0]["text"]).strip()
                if re.fullmatch(r"[0-9]", raw):
                    price = int(raw)
        slot = 1 + round((shop.width() - 344 - x) / 162)
        kind = "装备" if card.kind == "equipment" else "干员"
        items.append((slot, kind, names.get(id(card), "待确认"), price))
    return Scene("准备 · 商店展开", turn, theme, gold, level, upgrade,
                 _number(reader, "RefreshCost", dx), _number(reader, "Remaining", dx, maximum=20),
                 frozen, tuple(items), tuple(_bonds(game, frame).items()))


def _unit_text(units):
    lines = []
    for item in units:
        pos = (f"备战第{item['col']+1}格" if item["row"] < 0
               else f"场上第{item['row']+1}行第{item['col']+1}列")
        elite = {None:"精锐待确认", True:"精锐", False:"普通"}[item["elite"]]
        lines.append(f"{pos} · {item['name'] or '身份待确认'} · {elite}")
    return lines



def _options(scene):
    if scene.phase != "准备 · 商店展开":
        return ["当前未展开商店，暂停购买和刷新建议。"]
    if scene.gold is None:
        return ["金币待确认，不能判断购买力。"]
    lines = [f"保留金币 {scene.gold}"]
    costs = [("升本",scene.upgrade),("刷新",scene.refresh)]
    costs.extend((f"购买右起第{slot}格 {name}",price)
                 for slot,_,name,price in scene.cards if name != "待确认")
    for action, price in costs:
        if price is not None and price <= scene.gold:
            lines.append(f"{action}，花费 {price}，剩余 {scene.gold-price}")
    return lines

def review_scene(game, image):
    from ..infrastructure.battle_units import read_units
    scene = analyze_scene(game, image)
    frame = _shop_frame(_client_frame(image))
    ready = scene.phase.startswith("准备")
    collapsed = scene.phase.endswith("收起")
    units = []
    note = "仅在准备阶段识别站位"
    scale = 1.
    if ready:
        _, _, scale = locate_shop(frame, pc=True)
        units, available = read_units(game, frame, collapsed=collapsed, factor=scale)
        note = "位置从左上角起算，遮挡可能导致漏检" if available else "本机没有小人索引，仅提供位置和人工确认"
    summary = scene.text()
    return dict(summary=summary, note=note, units=units, ready=ready, width=frame.width(),
                shopNames=[name for _,kind,name,_ in scene.cards if kind=="干员"], options=_options(scene),
                top=image.height()-_client_frame(image).height(), scale=scale, collapsed=collapsed)


def scene_text(result):
    return "\n".join([result['summary'],result['note'],*_unit_text(result['units'])])


def remember_scene(game, image, request):
    from ..infrastructure.battle_units import save_corrections
    frame = _shop_frame(_client_frame(image))
    return save_corrections(game,frame,request["corrections"],collapsed=request["collapsed"],
                            factor=.9 if request.get("scale") == .9 else 1.)
