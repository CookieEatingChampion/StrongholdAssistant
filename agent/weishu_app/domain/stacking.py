"""按场面计算单回合叠层：基础事件、上限加算与乘算、上限外加算。"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from .models import GameData, Placement

PHASES = {"准备阶段开始时": "准备阶段开始", "休整期开始时": "准备阶段开始",
          "进入休整期时": "准备阶段开始", "准备阶段结束时": "准备阶段结束",
          "休整期结束时": "准备阶段结束", "战斗中": "战斗中", "战斗开始时": "战斗中"}
PHASE_MARKER = re.compile("「(" + "|".join((*PHASES, "获得时", "售出时", "刷新时")) + ")」")
CAP = re.compile(r"每(?:回合|场战斗)(?:至多|最多)叠加(\d+)层")
NAMED_AMOUNT = re.compile(r"((?:【[^】]+】\s*)+)(?:盟约)?层数\s*\+\s*(\d+)")
DELTAS = {"right": (0, 1), "down": (1, 0), "left": (0, -1), "up": (-1, 0)}
UNRESOLVED = ("售出价格",)
DYNAMIC_COUNTS = ("每获得过", "每进行过", "每消耗")
SPECIAL = {"华法琳", "阿米娅", "薇薇安娜", "凛御银灰", "Mon3tr", "塞雷娅"}


def _relative(p: Placement, direction: str,
              coord: tuple[int, int] | None = None) -> tuple[int, int]:
    dr, dc = DELTAS[p.dir]
    sign = 1 if direction == "front" else -1
    row, col = coord if coord is not None else (p.row, p.col)
    return row + sign * dr, col + sign * dc


def _near(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) == 1


def _phase_blocks(text: str):
    """相邻的两个触发标记共享一段说明，分开书写的效果独立处理。"""
    parts = PHASE_MARKER.split(text)
    if len(parts) == 1:
        for label, phase in PHASES.items():
            if text.startswith(label):
                yield [phase], text
                break
        return
    pending = []
    for label, body in zip(parts[1::2], parts[2::2]):
        if label in PHASES:
            pending.append(PHASES[label])
        if body.strip(" \t\r\n；;"):
            if pending:
                yield list(dict.fromkeys(pending)), body
            pending.clear()


def _layer_specs(text: str):
    named = list(NAMED_AMOUNT.finditer(text))
    if named:
        for index, match in enumerate(named):
            end = named[index + 1].start() if index + 1 < len(named) else len(text)
            cap = CAP.search(text, match.end(), end)
            yield re.findall(r"【([^】]+)】", match[1]), int(match[2]), int(cap[1]) if cap else 0
    elif match := re.search(r"层数\s*\+\s*(\d+)", text):
        cap = CAP.search(text, match.end())
        yield [], int(match[1]), int(cap[1]) if cap else 0


def _trait_events(game: GameData, owner: tuple[int, int], placement: Placement,
                  text: str, board: dict, active: set[str],
                  source: str | None = None, *,
                  bench_count: int = 0, rules: dict | None = None,
                  phase_filter: str | None = None) -> list[dict]:
    rules = rules or {}
    op = game.operators[placement.charId]
    name = source or op.name + ("（精锐）" if placement.elite else "")
    events = []
    for phases, body in _phase_blocks(text):
        if phase_filter:
            phases = [phase for phase in phases if phase == phase_filter]
        if not phases:
            continue
        # 棘刺一类效果使用玩家提供的售出价；已知金额已够上限时无需补齐其余。
        if sale := rules.get("board_sale"):
            prices = [p.sale_price for p in board.values()]
            amount = min(sale["limit"], sum(price or 0 for price in prices) * sale["multiplier"])
            if not amount or (amount < sale["limit"] and None in prices):
                continue
            names = re.findall(r"【([^】]+)】", body)
            specs = [(names, amount, 0)]
        elif any(word in body for word in UNRESOLVED):
            continue
        else:
            specs = _layer_specs(body)

        factor = 1
        if "同一行每有1名干员" in body:
            factor = sum(coord[0] == owner[0] for coord in board)
        elif "场上每有一名携带装备的干员" in body:
            factor = sum(bool(q.equips) for q in board.values())
        elif "整备区每有一名干员" in body:
            factor = bench_count
        elif "场上每有一名不同阶" in body:
            tags = re.findall(r"【([^】]+)】", body)
            factor = len({game.operators[q.charId].tier for q in board.values()
                          if q.charId in game.operators and
                          (not tags or tags[0] in game.effective_bonds(q))})

        targets: list[tuple[str, tuple[int, int], Placement | None]] = [
            ("自身", owner, placement)]
        if "自身及身前一格" in body or "自身以及身前一格" in body:
            cell = _relative(placement, "front", owner)
            targets.append(("身前一格", cell, board.get(cell)))
        elif "自身及身后一格" in body or "自身以及身后一格" in body:
            cell = _relative(placement, "back", owner)
            targets.append(("身后一格", cell, board.get(cell)))
        elif "身前一格干员" in body or "身后一格干员" in body:
            continue

        for named, per, cap in specs:
            if not cap and (any(word in body for word in DYNAMIC_COUNTS)
                            or ("战斗中" in phases and
                                any(word in body for word in ("每次", "每有", "每击倒", "部署时")))):
                continue
            if not cap:
                per *= factor
            if not per:
                continue
            for label, cell, target in targets:
                if target is None:
                    continue
                if "已激活的核心盟约" in body:
                    bonds = [bond.name for bond in game.bonds if bond.kind == "主盟约"]
                elif "已激活的附加盟约" in body:
                    bonds = rules.get("sub_bonds", [])
                else:
                    bonds = named or (game.effective_bonds(target) if "盟约" in body else [])
                origin = name
                if len(targets) > 1:
                    origin += f"→{label}·{game.operators[target.charId].name}({cell[0]},{cell[1]})"
                for bond in dict.fromkeys(bonds):
                    if bond in active:
                        for phase in phases:
                            events.append({"owner": owner, "source": origin, "bond": bond,
                                           "base": cap or per, "per": per,
                                           "cap": bool(cap), "phase": phase})
    return events


def _modifiers(game: GameData, owner: tuple[int, int], board: dict,
               squad_buff: tuple[tuple[int, int], int] | None = None) -> tuple[int, float, int]:
    target = board[owner]
    target_bonds = set(game.effective_bonds(target))
    flat = squad_buff[1] if squad_buff and owner == squad_buff[0] else 0
    percent = 0.0
    extra = 0
    for source_coord, p in board.items():
        op = game.operators.get(p.charId)
        if not op:
            continue
        text = op.trait_elite if p.elite else op.trait_base
        if op.name == "薇薇安娜" and p is not target:
            if target_bonds & set(game.effective_bonds(p)):
                flat += 14 if p.elite else 7
        elif op.name == "Mon3tr" and _near(source_coord, owner):
            percent += 0.60 if p.elite else 0.30
        elif op.name == "凛御银灰" and (
                _relative(p, "front", source_coord) == owner
                or (source_coord == owner and "自身及身前一格" in text)):
            eligible = set(re.findall(r"【([^】]+)】", text))
            if target_bonds & eligible:
                percent += 1.50 if p.elite else 0.75
        elif op.name == "阿米娅" and _relative(p, "front", source_coord) == owner:
            extra += 2 if p.elite else 1
    return flat, percent, extra


def _sale_events(game: GameData, owner: tuple[int, int], placement: Placement,
                 board: dict, active: set[str]) -> list[dict]:
    """旅骨按受益干员各自输入的售出价叠层，避免猜测售价。"""
    events = []
    front_cell = _relative(placement, "front", owner)
    for label, cell, target in (("自身", owner, placement),
                                ("身前一格", front_cell, board.get(front_cell))):
        if target is None or target.sale_price is None:
            continue
        amount = target.sale_price * (2 if placement.elite else 1)
        if not amount:
            continue
        for bond in game.effective_bonds(target):
            if bond in active:
                events.append({"owner": owner, "source": "旅骨→" + label +
                               "·" + game.operators[target.charId].name +
                               f"({cell[0]},{cell[1]})",
                               "bond": bond, "base": amount, "per": amount,
                               "cap": False, "phase": "准备阶段结束"})
    return events


def turn_stack_upper_bound(game: GameData, placements: dict,
                           bench: list[Placement] | None = None,
                           squad_buff: tuple[tuple[int, int], int] | None = None) -> dict:
    """可重复触发事件假设达到上限；盟约激活状态取本回合场面的静态值。"""
    board = dict(placements)
    bench = bench or []
    counts = game.bond_counts(board, bench)
    active = {bond.name for bond in game.bonds
              if counts.get(bond.name, 0) >= bond.need}
    events: list[dict] = []
    for coord, placement in board.items():
        op = game.operators.get(placement.charId)
        if not op:
            continue
        if op.name not in SPECIAL:
            trait = op.trait_elite if placement.elite else op.trait_base
            rules = op.elite_trait_rules if placement.elite else op.trait_rules
            events.extend(_trait_events(game, coord, placement, trait, board, active,
                                         bench_count=len(bench), rules=rules))
            if op.name == "旅骨":
                events.extend(_sale_events(game, coord, placement, board, active))
        for name in placement.equips:
            equip = game.equip_by_name.get(name)
            if equip and name != "变形同构体":
                events.extend(_trait_events(game, coord, placement, equip.effect,
                                             board, active, op.name + "·" + name))
    for index, placement in enumerate(bench):
        op = game.operators.get(placement.charId)
        if op and placement.elite and op.elite_trait_rules.get("sub_bonds"):
            if "此干员在整备区也生效" in op.trait_elite:
                events.extend(_trait_events(game, (-1, index), placement, op.trait_elite,
                                             board, active, op.name + "（精锐·整备区）",
                                             rules=op.elite_trait_rules))
    granted_traits: set[tuple[tuple[int, int], str, int, int]] = set()
    for coord, placement in board.items():
        op = game.operators.get(placement.charId)
        if not op:
            continue
        if op.name == "华法琳":
            front_coord = _relative(placement, "front", coord)
            front = board.get(front_coord)
            if front:
                # 同名赋予特质在同一目标上只存在一份；普通和精锐数值不同，
                # 视为两种特质，可以同时触发。
                per = 2 if placement.elite else 1
                cap = 14 if placement.elite else 7
                trait_key = (front_coord, "华法琳·开启技能叠层", per, cap)
                if trait_key in granted_traits:
                    continue
                granted_traits.add(trait_key)
                for bond in game.effective_bonds(front):
                    if bond in active:
                        events.append({"owner": front_coord,
                                       "source": ("华法琳（精锐）→" if placement.elite else "华法琳→")
                                       + game.operators[front.charId].name,
                                       "bond": bond, "base": cap,
                                       "per": per,
                                       "cap": True, "phase": "战斗中"})
        elif op.name == "塞雷娅":
            front = board.get(_relative(placement, "front", coord))
            if front:
                front_op = game.operators.get(front.charId)
                if front_op:
                    copied = front_op.trait_elite if front.elite else front_op.trait_base
                    if "休整期结束时" in copied:
                        events.extend(_trait_events(game, coord, placement, copied,
                                                     board, active, "塞雷娅·复制", bench_count=len(bench),
                                                     rules=(front_op.elite_trait_rules if front.elite
                                                            else front_op.trait_rules),
                                                     phase_filter="准备阶段结束"))
    totals: dict[str, int] = defaultdict(int)
    details: list[dict] = []
    for event in events:
        combat = event["phase"] == "战斗中"
        flat, percent, extra_per_trigger = (
            _modifiers(game, event["owner"], board, squad_buff)
            if combat and event["owner"] in board else (0, 0.0, 0)
        )
        capped_combat = combat and event["cap"]
        base = event["base"]
        if capped_combat:
            base = math.floor((base + flat) * (1 + percent))
        # 每种效果独立打满自己的上限。阿米娅只加在战斗触发上，
        # 额外层数既不占该效果上限，也不改变打满该效果所需的次数。
        trigger_count = math.ceil(base / event["per"]) if capped_combat else 1
        extra = extra_per_trigger * trigger_count
        amount = base + extra
        totals[event["bond"]] += amount
        details.append({"source": event["source"], "bond": event["bond"],
                        "amount": amount, "phase": event["phase"],
                        "base": event["base"], "flat": flat if capped_combat else 0,
                        "multiplier": 1 + percent if capped_combat else 1,
                        "squad_bonus": (squad_buff[1] if capped_combat and squad_buff
                                         and event["owner"] == squad_buff[0] else 0),
                        "trigger_count": trigger_count, "extra_per_trigger": extra_per_trigger,
                        "extra": extra})
    return {"totals": dict(sorted(totals.items())), "details": details,
            "active": sorted(active), "total": sum(totals.values())}
