"""场面分析。商店和站位可来自同一次采集的两帧。"""
from dataclasses import asdict, dataclass, replace
import logging
import subprocess
import re
from unicodedata import normalize as unicode_normalize

from PySide6.QtGui import QImage

from ..domain.text import normalize
from ..domain.stacking import ACTIVATION_ONLY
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


@dataclass(frozen=True)
class VisibleBond:
    name: str
    active: bool | None
    stacks: int | None

    def label(self):
        state = {True: "已激活", False: "未激活", None: "状态待确认"}[self.active]
        if self.name in ACTIVATION_ONLY:
            return f"{self.name} · {state}"
        count = "层数待确认" if self.stacks is None else f"{self.stacks} 层"
        return f"{self.name} · {state} · {count}"


def _activation(icon):
    # 图标内圈的着色与外圈进度无关。灰色图标也可能已有层数。
    import numpy as np
    if not icon.size or np.ptp(icon) < 15:
        return None
    chroma = np.ptp(icon, axis=2)
    _, min_sat, min_value = _nodes()["SceneBondIcon"]["lower"]
    value = icon.max(axis=2).astype(float)
    saturation = chroma * 255.0 / np.maximum(value, 1)
    if ((saturation >= min_sat) & (value >= min_value)).mean() >= .2:
        return True
    if (chroma < 25).mean() >= .85:
        return False
    return None


def _bond_grid(reader, center):
    """按左上圆弧定位盟约。奇数个居中，偶数个偏半格，紧凑布局缩放 90%。"""
    import numpy as np
    theta = np.linspace(3.4, 4.55, 13)
    candidates = []
    for scale in (1., .9):
        y = np.rint((88 + 23.6*np.sin(theta))*scale).astype(int)
        dx = np.rint(23.6*np.cos(theta)*scale).astype(int)
        for parity in (0, 1):
            xs = []
            for i in range(-12 + parity, 13, 2):
                x = center + round(i * 40 * scale)
                if not 38 <= x <= reader.image.shape[1]-38:
                    continue
                arc = reader.image[y, x+dx]
                if (arc.max(axis=1) > 115).mean() >= .6:
                    xs.append(x)
            candidates.append((len(xs), scale, xs))
    _, scale, xs = max(candidates)
    return scale, xs


def _bond_count(reader, roi):
    x, y, w, h = roi
    # 宽框识别多位数，窄框复核易与 O 混淆的单个零。
    for width in (w, round(w*.56)):
        box = (x+(w-width)//2, y, width, h)
        lines = reader.read(box, only_rec=True)
        if len(lines) != 1:
            continue
        raw = unicode_normalize("NFKC", lines[0]["text"]).strip()
        score = lines[0]["score"]
        if re.fullmatch(r"[0-9]{1,3}", raw) and score >= .70:
            return int(raw)
        if width < w and raw in ("O", "o", "0") and score >= .32:
            return 0
    return None


def _bonds(game, frame):
    reader = RegionOcr(frame)
    names = {item.name for item in game.bonds}
    scale, centers = _bond_grid(reader, frame.width()//2)
    found = {}
    for center in centers:
        def roi(key):
            x, y, w, h = _nodes()["SceneBond" + key]["roi"]
            return (center + round((x-640)*scale), round(y*scale), round(w*scale), round(h*scale))

        for key in ("Name", "ShortName"):
            rows = reader.read(roi(key), only_rec=True)
            if len(rows) != 1 or rows[0]["score"] < .7:
                continue
            name = rows[0]["text"].strip()
            if name in names:
                x, y, w, h = roi("Icon")
                active = _activation(reader.image[y:y+h, x:x+w])
                stacks = None if name in ACTIVATION_ONLY else _bond_count(reader, roi("Count"))
                found[name] = VisibleBond(name, active, stacks)
                break
    return tuple(found.values())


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

    def text(self, *, detailed=True) -> str:
        lines = [f"阶段：{self.phase}　回合：{_value(self.turn)}"]
        if self.theme:
            lines.append("主题：" + THEMES[self.theme])
        if detailed and self.phase == "准备 · 商店展开":
            upgrade = "已满级" if self.level == 6 else _value(self.upgrade)
            freeze = {True: "已冻结", False: "未冻结", None: "待确认"}[self.frozen]
            lines.extend([f"金币：{_value(self.gold)}　等级：{_value(self.level)}　可放置：{_value(self.remaining)}",
                          f"升级费用：{upgrade}　刷新费用：{_value(self.refresh)}　冻结：{freeze}"])
            for slot, kind, name, price in self.cards:
                lines.append(f"右起第 {slot} 格 · {kind} · {name} · 价格 {_value(price)}")
            if not self.cards:
                lines.append("未识别到商品，请核对空位或遮挡")
        if self.bonds:
            lines.extend(b.label() for b in self.bonds)
        elif not detailed:
            lines.append("未识别到顶部盟约")
        return "\n".join(lines)


def _client_frame(image: QImage) -> QImage:
    """识别 Windows 浅色标题栏，保留客户区原始比例及坐标。"""
    from ..infrastructure.shop_themes import _gray

    width = image.width()
    if width >= 900 and image.height() >= 480:
        band = _gray(image.copy(width//4, 0, width//2, 86))
        if band[4:17].std() < 6 and band[8].mean() > 195:
            for y in range(18, 85):
                if band[y].std() > 14 or band[y].mean() < band[8].mean()-60:
                    if 1.45 <= width/(image.height()-y) <= 2.5:
                        return image.copy(0, y, width, image.height()-y)
                    break
    height = round(width * 9 / 16)
    extra = image.height() - height
    if 18 <= extra <= 84:
        band = _gray(image.copy(width // 4, 0, width // 2, extra + 4))
        if band[4:extra - 4].std() < 6:
            for y in range(extra - 2, extra + 1):
                if band[y].std() > 10 or abs(band[y].mean() - band[8].mean()) > 60:
                    return image.copy(0, y, width, height)
    return image


def analyze_scene(game, image: QImage, *, detailed=True) -> Scene:
    if image.isNull() or image.width() < image.height():
        raise ValueError("请提供完整的横屏游戏画面")
    frame = _shop_frame(_client_frame(image))
    turn = read_round(frame)
    shop, cards, _ = locate_shop(frame, pc=True)
    if not cards:
        if is_battle_frame(frame):
            return Scene("战斗", turn, bonds=_bonds(game, frame))
        from .scene_capture import shop_state
        state = shop_state(frame)
        if state and not state.opened:
            return Scene("准备 · 商店收起", turn, state.theme, bonds=_bonds(game, frame))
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
        from ..infrastructure.battle_units import infer_layout
        collapsed = infer_layout(frame)
        if collapsed is not None:
            phase = "准备 · 商店收起" if collapsed else "准备 · 商店展开"
            return Scene(phase, turn, bonds=_bonds(game, frame))
        return Scene("未识别到商店或战斗", turn)
    if not detailed:
        return Scene("准备 · 商店展开", turn, theme, bonds=_bonds(game, frame))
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
                 frozen, tuple(items), _bonds(game, frame))


def _unit_text(units):
    lines = []
    for item in units:
        pos = (f"备战第{item['col']+1}格" if item["row"] < 0
               else f"场上第{item['row']+1}行第{item['col']+1}列")
        if item.get("kind") == "nonOperator":
            lines.append(f"{pos} · 疑似召唤物或道具")
            continue
        if item.get("kind") == "unknown":
            lines.append(f"{pos} · 类型待确认")
            continue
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

def _field_units(game, client, frame, scale, full):
    from ..infrastructure import liuxing_scene as engine
    from ..infrastructure.battle_units import read_units
    field, grid, fit = engine.crop_field(client, frame, scale)
    bench = engine.crop_bench(client)
    reason = "快速顾问" if not full else "未找到已校验的流形 v2.0.25"
    if full:
        try:
            app = engine.installation()
            if app:
                placed, reserve = engine.run(app, field, bench)
                units = engine.map_units(game, placed, frame.width(), grid, fit, scale)
                waiting = engine.map_units(game, reserve, frame.width(), grid, fit, scale, bench=True)
                return units + waiting, (f"场上 {len(units)} 格 · 备战区 {len(waiting)} 格 · "
                                         "普通和精锐为识别结果，请核对")
        except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
            logging.getLogger("stronghold.capture").warning("流形识别失败 · %s", exc)
            reason = str(exc) if isinstance(exc, RuntimeError) else "流形识别失败或超时"
    units, available = read_units(game, _shop_frame(field), collapsed=True, factor=scale, field_only=True)
    reserve, _ = read_units(game, _shop_frame(bench), collapsed=True, factor=scale, bench_only=True)
    return units + reserve, reason + (" · 使用本地模型或模板" if available else " · 索引不可用，请手动补录")


def review_scene(game, image, *, tactical=False, shop_image=None, full=False):
    from ..infrastructure.battle_units import read_units
    scene = analyze_scene(game, image, detailed=tactical)
    client = _client_frame(image)
    frame = _shop_frame(client)
    ready = scene.phase.startswith("准备")
    collapsed = scene.phase.endswith("收起")
    units = []
    note = "仅在准备阶段识别站位"
    scale = 1.
    if ready:
        _, _, scale = locate_shop(frame, pc=True)
        if collapsed and tactical:
            from .scene_capture import shop_state
            state = shop_state(frame)
            if state and not state.opened:
                scale = state.scale
            units, note = _field_units(game, client, frame, scale, full)
        else:
            units, available = read_units(game, frame, collapsed=collapsed, factor=scale)
            note = "位置从左上角起算，遮挡可能导致漏检" if available else "内置场面索引缺失或损坏，仍可手动确认干员"
    summary = scene.text(detailed=False)
    result = dict(summary=summary, note=note, units=units, ready=ready, width=frame.width(),
                bonds=[dict(asdict(b), activationOnly=b.name in ACTIVATION_ONLY) for b in scene.bonds],
                top=image.height()-client.height(), scale=scale, collapsed=collapsed)
    if tactical:
        if shop_image is not None:
            shop = analyze_scene(game, shop_image, detailed=True)
            if (collapsed and shop.phase == "准备 · 商店展开" and image.size() == shop_image.size()
                    and (not shop.theme or not scene.theme or shop.theme == scene.theme)
                    and (shop.turn is None or scene.turn is None or shop.turn == scene.turn)):
                scene = replace(shop, turn=scene.turn or shop.turn, bonds=scene.bonds)
                result["summary"] = replace(scene, phase="准备 · 商店已记录并收起").text(detailed=False)
            else:
                result["note"] += " · 两帧回合或商店状态不一致，未合并商店信息"
        if scene.phase == "准备 · 商店展开":
            result["shop"] = {k: v for k, v in asdict(scene).items() if k not in ("bonds", "phase")}
        from .tactics import recommend_turn
        from ..infrastructure.preferences import load_preferred_ids, preferences_path
        try:
            preferred = load_preferred_ids(preferences_path())
        except (OSError, ValueError):
            preferred = ()
            result["note"] += " · 偏好不可用"
        result["advice"] = recommend_turn(game, scene, units, preferred)
        result["economy"] = scene.text().split("\n")
        result["economy"] = [line for line in result["economy"]
                             if line.startswith(("金币", "升级费用", "右起第"))]
    return result


def scene_text(result):
    return "\n".join([result['summary'],result['note'],*_unit_text(result['units'])])


def remember_scene(game, image, request, *, reviewed=False):
    from ..infrastructure.battle_units import save_corrections
    frame = _shop_frame(_client_frame(image))
    return save_corrections(game,frame,request["corrections"],collapsed=request["collapsed"],
                            factor=.9 if request.get("scale") == .9 else 1., reviewed=reviewed)
