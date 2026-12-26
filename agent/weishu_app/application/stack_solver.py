"""纯叠层搜索。状态用原始副本编号、行、列、方向、追加的转职道具表示。"""
from collections import Counter
from dataclasses import replace
from itertools import combinations, islice
from random import Random
from time import monotonic

from ..domain.models import BENCH_SIZE
from ..domain.stacking import (
    DELTAS, SPECIAL, RoundContext, has_board_stacks, suzuran_events,
    turn_stack_upper_bound, warfarin_facing,
)
from .transfer_planner import ORB, check_inventory

DIRECTIONS = tuple(DELTAS)
IRONHIDE = "char_618_acrbot"


def ironhide_front(row, col, direction):
    dr, dc = DELTAS[direction]
    return ((row + step * dr, col + step * dc) for step in (1, 2, 3))


def dependencies(op, elite):
    text = op.trait_elite if elite else op.trait_base
    return ("身前一格" in text or op.name == "铃兰", "身后一格" in text, "同一行" in text)


class Problem:
    def __init__(self, game, stage, units, cap, inventory, buff, target, locked, pin, priority=None, context=RoundContext()):
        field = game.fields.get((stage, 1))
        if not field or not units:
            raise ValueError("请在具体地图或备战席放置干员")
        if target and target not in {b.name for b in game.bonds}:
            raise ValueError("未知目标盟约")
        self.cells = {(field.row0+r, field.col0+c): field.legend[ch].get("高度") == "高台"
                      for r, row in enumerate(field.view) for c, ch in enumerate(row)
                      if field.legend[ch].get("可部署") == "是"}
        self.game, self.units, self.target = game, units, target
        if priority not in (None, "投资人", "远见", "奇迹"):
            raise ValueError("未知优先盟约")
        self.priority = priority
        self.context = context
        self.stock = dict(sorted(check_inventory(game, inventory).items()))
        self.cap, self.locked, self.pin = cap, locked, pin
        self.old = {i for i, p in enumerate(units) if not p.bench}
        self.buff = next(((i, buff[1]) for i in self.old if buff and
                          (units[i].row, units[i].col) == buff[0]), None)
        self.ops = [game.operators[p.charId] for p in units]
        self.deps = [dependencies(o, p.elite) for o, p in zip(self.ops, units)]
        self.allowed, self.items = [], []
        for i, (p, op) in enumerate(zip(units, self.ops)):
            valid = [k for k, high in self.cells.items() if not (op.is_melee and high)]
            if pin == i:
                valid = [k for k in valid if k == (p.row, p.col)]
            self.allowed.append(valid)
            self.items.append([name for name in self.stock if not p.equips and
                               game.equip_by_name[name].grant not in op.bonds])
        self.ironhide = {i for i, op in enumerate(self.ops) if op.charId == IRONHIDE}
        self.directional = [any(deps[:2]) or i in self.ironhide for i, deps in enumerate(self.deps)]
        self.roles = {}
        if self.ironhide:
            for i, (p, op) in enumerate(zip(units, self.ops)):
                trait = op.trait_elite if p.elite else op.trait_base
                rules = op.elite_trait_rules if p.elite else op.trait_rules
                stacker = op.name in SPECIAL or op.name == "旅骨" or has_board_stacks(trait) or bool(rules.get("board_sale"))
                for item in (None, *self.items[i]):
                    piece = replace(p, equips=[ORB, item]) if item else p
                    equipment_stacks = any(has_board_stacks(game.equip_by_name[name].effect)
                                           for name in piece.equips if name in game.equip_by_name)
                    self.roles[i, item] = stacker or equipment_stacks, "不屈" in game.effective_bonds(piece)
        self.cache = {}
        self.invalid = ((-1, -1) if priority else -1, -1, -99, -1)
        self.best, self.value = (), self.invalid
        self.trials = 0
        self.ties = {}

    def unpack(self, state):
        board, buff, deployed = {}, None, set()
        for i, r, c, d, item in state:
            p = self.units[i]
            board[r, c] = replace(p, row=r, col=c, dir=d, bench=False,
                                  equips=[ORB, item] if item else p.equips)
            deployed.add(i)
            if self.buff and self.buff[0] == i:
                buff = ((r, c), self.buff[1])
        bench = [replace(p, bench=True) for i, p in enumerate(self.units) if i not in deployed]
        return board, bench, buff

    def friendly_fire(self, state):
        """Return the number of Indomitable stackers in range, or -1 for an unsafe layout."""
        if not self.ironhide:
            return 0
        danger = {cell for i, r, c, face, _ in state if i in self.ironhide
                  for cell in ironhide_front(r, c, face)}
        count = 0
        for i, r, c, _, item in state:
            if (r, c) in danger:
                stacker, indomitable = self.roles[i, item]
                if stacker and not indomitable:
                    return -1
                count += int(stacker and indomitable)
        return count

    def indomitable_preference(self, report, count):
        return count if self.target in (None, "不屈") and report["totals"].get("不屈", 0) else 0

    def score(self, state):
        if state not in self.cache:
            in_range = self.friendly_fire(state)
            if in_range < 0:
                return self.invalid
            board, bench, buff = self.unpack(state)
            changes = warfarin_facing(self.game, board)
            if changes is None or changes:
                if changes is None:
                    return self.invalid
                corrected = tuple((i,r,c,changes.get((r,c),d),item) for i,r,c,d,item in state)
                return self.score(corrected)
            report = turn_stack_upper_bound(self.game, board, bench, buff, self.context)
            total = report["total"]
            target = report["totals"].get(self.target, 0) if self.target else total
            objective = (report["totals"].get(self.priority, 0), target) if self.priority else target
            value = (objective, total, -sum(bool(m[-1]) for m in state),
                     self.indomitable_preference(report, in_range))
            self.trials += 1
            if len(self.cache) >= 50000:
                self.cache.clear()
            self.cache[state] = value
            if value > self.value:
                self.best, self.value = state, value
                self.ties.clear()
            if value == self.value and len(self.ties) < 64:
                self.ties[state] = None
        return self.cache[state]

    def groups(self):
        if self.locked:
            if 0 < len(self.old) <= self.cap:
                yield tuple(sorted(self.old))
            return
        order = sorted(range(len(self.units)), key=lambda i: (-self.units[i].elite, -self.ops[i].tier))
        for size in range(min(self.cap, len(order), len(self.cells)), max(0, len(order)-BENCH_SIZE-1), -1):
            for ids in combinations(order, size):
                if self.pin is None or self.pin in ids:
                    yield tuple(sorted(ids))

    def seed(self, ids):
        free = set(self.cells)
        state = []
        for i in sorted(ids, key=lambda k: (k != self.pin, not self.ops[k].is_melee)):
            valid = free.intersection(self.allowed[i])
            if not valid:
                return ()
            r, c = min(valid, key=lambda k: (not self.cells[k], k))
            state.append((i, r, c, "right", None))
            free.remove((r, c))
        if self.ironhide:
            protected = {(r, c) for i, r, c, _, item in state if self.roles[i, item] == (True, False)}
            for j, (i, r, c, d, item) in enumerate(state):
                if i in self.ironhide:
                    face = next((f for f in DIRECTIONS if protected.isdisjoint(ironhide_front(r, c, f))), d)
                    state[j] = (i, r, c, face, item)
        return tuple(sorted(state))

    def seed_suzuran(self):
        # 普通单步换人无法同时换上铃兰和她的目标。直接尝试同一直线的组合。
        if not any(op.name == "铃兰" for op in self.ops):
            return
        for ids in islice(self.groups(), 256):
            seed = self.seed(ids)
            if not seed:
                continue
            board, bench, _ = self.unpack(seed)
            counts = self.game.bond_counts(board, bench)
            active = {b.name for b in self.game.bonds if counts.get(b.name, 0) >= b.need}
            targets = []
            for j in ids:
                gains = list(suzuran_events(self.game, None, self.units[j], active, self.context))
                if gains:
                    totals = Counter()
                    for event in gains:
                        totals[event["bond"]] += event["base"]
                    targets.append((totals[self.priority], totals[self.target], sum(totals.values()), j))
            if not targets:
                continue
            targets.sort(reverse=True)
            for i in ids:
                if self.ops[i].name != "铃兰":
                    continue
                line = [i] + [t[-1] for t in targets[:2 if self.units[i].elite else 1]]
                for d, (dr, dc) in DELTAS.items():
                    for r, c in self.allowed[i]:
                        placed = {u: (r + k*dr, c + k*dc) for k, u in enumerate(line)}
                        if any(pos not in self.allowed[u] for u, pos in placed.items()):
                            continue
                        for u in sorted(set(ids) - set(line), key=lambda u: (len(self.allowed[u]), u)):
                            pos = next((p for p in self.allowed[u] if p not in placed.values()), None)
                            if pos is None:
                                break
                            placed[u] = pos
                        if len(placed) == len(ids):
                            self.score(tuple((u, *placed[u], d if u == i else "right", None) for u in ids))
                            break

    def variants(self, state, rng):
        used = Counter(s[-1] for s in state)
        remaining = set(range(len(self.units))) - {s[0] for s in state}
        occupied = {(s[1], s[2]): j for j, s in enumerate(state)}
        indices = list(range(len(state)))
        rng.shuffle(indices)
        for j in indices:
            i, r, c, d, item = state[j]
            def change(entry):
                return tuple(sorted(state[:j] + state[j+1:] + (entry,)))
            if self.directional[i]:
                for face in DIRECTIONS:
                    if face != d:
                        yield change((i, r, c, face, item))
            for name in self.items[i]:
                if used[name] < self.stock[name]:
                    yield change((i, r, c, d, name))
            if item:
                yield change((i, r, c, d, None))
                for k, (u, x, y, face, other) in enumerate(state):
                    if item in self.items[u] and (not other or other in self.items[i]):
                        copy = list(state)
                        copy[j], copy[k] = (i, r, c, d, other), (u, x, y, face, item)
                        yield tuple(copy)
            if self.pin == i:
                continue
            if not self.locked:
                if len(state) > max(1, len(self.units)-BENCH_SIZE):
                    yield state[:j] + state[j+1:]
                for u in sorted(remaining):
                    if (r, c) in self.allowed[u]:
                        yield change((u, r, c, d, item if item in self.items[u] else None))
                    if len(state) < self.cap:
                        pos = next((cell for cell in self.allowed[u] if cell not in occupied), None)
                        if pos:
                            yield tuple(sorted(state + ((u, *pos, "right", None),)))
            for x, y in self.allowed[i]:
                k = occupied.get((x, y))
                if k is None:
                    yield change((i, x, y, d, item))
                elif k > j and (r, c) in self.allowed[state[k][0]]:
                    u, _, _, face, other = state[k]
                    copy = list(state)
                    copy[j], copy[k] = (i, x, y, d, item), (u, r, c, face, other)
                    yield tuple(copy)

    def improve(self, steps):
        rng = Random(42)
        current = self.best
        while steps > 0:
            neighbors = list(self.variants(current, rng))
            if not neighbors:
                break
            rng.shuffle(neighbors)
            winner = current
            for candidate in neighbors:
                if steps <= 0:
                    return
                steps -= 1
                if self.score(candidate) > self.score(winner):
                    winner = candidate
            if winner != current:
                current = winner
            else:
                current = rng.choice(neighbors)
                if rng.random() < .35:
                    current = self.best
                for _ in range(rng.randrange(3)):
                    choices = list(self.variants(current, rng))
                    if choices:
                        current = rng.choice(choices)

    def result(self, state=None):
        moves = []
        for i, r, c, d, item in state or self.best:
            p = self.units[i]
            moves.append(dict(fromRow=-1 if p.bench else p.row, fromCol=p.slot if p.bench else p.col,
                              row=r, col=c, direction=d, transfer=item))
        return dict(moves=moves, summons=[], summonTotal=0)


def solve(game, stage, units, cap=8, inventory=None, buff=None, target=None,
          seconds=3, locked=False, pin=None, priority=None, context=RoundContext(),
          wave="05", compare_model=False, *, live_wave=None, flexible=False):
    start = monotonic()
    if seconds not in (1, 3, 10, 60) or cap not in (8, 9):
        raise ValueError("无效搜索预算或人数上限")
    # 原坐标只用于锁定、副本增益及结果回填。不让拖放顺序改变搜索路径。
    def key(p):
        cell = (p.row, p.col)
        return (p.charId, p.elite, tuple(p.equips), -1 if p.sale_price is None else p.sale_price,
                locked and p.bench, bool(not p.bench and buff and cell == buff[0]),
                bool(not p.bench and pin and cell == (pin["row"], pin["col"])))
    units = sorted(units, key=key)
    pinned = None
    if pin:
        pinned = next((i for i,p in enumerate(units) if not p.bench and
                       (p.row, p.col) == (pin["row"], pin["col"])), None)
        if pinned is None:
            raise ValueError("锁定的干员不在场上")
    problem = Problem(game, stage, units, cap, inventory or {}, buff, target, locked, pinned, priority, context)
    seed = next((s for ids in problem.groups() if (s := problem.seed(ids))), ())
    if not seed:
        raise ValueError("人数、锁定条件或部署位置冲突，请检查阵容")
    problem.score(seed)
    problem.seed_suzuran()
    if not problem.best:
        seeds = (problem.seed(ids) for ids in islice(problem.groups(), 32)) if problem.ironhide else (seed,)
        for candidate_seed in seeds:
            if candidate_seed:
                problem.score(candidate_seed)
                if not problem.best:
                    for candidate in problem.variants(candidate_seed, Random(42)):
                        problem.score(candidate)
                        if problem.best:
                            break
            if problem.best:
                break
        if not problem.best:
            if problem.ironhide:
                raise ValueError("未找到满足大丑友伤范围及叠层条件的站位，请调整阵容或固定位置")
            raise ValueError("华法琳被不符合强力击条件的干员包围，请调整站位")
    problem.improve(1200 if seconds == 1 else seconds * 1300)
    proof, bound, method = False, None, "局部搜索"
    if seconds > 1:
        try:
            from .stack_exact import optimize
        except ImportError:
            method = "未安装精确求解器"
        else:
            proof, bound = optimize(problem, float("inf"), limit=seconds * 2)
            method = "CP-SAT"

    from .battle_rank import rank
    if live_wave is not None and (locked or pin or target or inventory or compare_model):
        raise ValueError("实况站位不支持固定位置或重分装备")
    if live_wave is not None and flexible:
        original = tuple((i,u.row,u.col,u.dir,None) for i,u in enumerate(problem.units) if not u.bench)
        if (0 < len(original) <= problem.cap and
                all((r,c) in problem.allowed[i] and face in DELTAS for i,r,c,face,_ in original)):
            problem.score(original)
            if original in problem.cache:
                problem.ties[original] = None  # rechecked against the final floor by Battle
    result = rank(problem, stage, wave, compare_model, live_wave, flexible, deep=seconds >= 10)
    score = problem.value[0]
    if priority:
        result["priorityScore"], score = score
        bound = bound[1] if bound and bound[0] == result["priorityScore"] else None
    if flexible and not target and result.get("total", score) != score:
        proof = False
        result["battleNote"] = "实战取舍，上限最高找到 " + str(score) + " 层" + (
            " · " + result["battleNote"] if result.get("battleNote") else "")
        score = result["total"]
    result.update(score=score, bound=bound, optimal=proof, method=method,
                  trials=problem.trials, elapsed=round(monotonic()-start, 2))
    return result
