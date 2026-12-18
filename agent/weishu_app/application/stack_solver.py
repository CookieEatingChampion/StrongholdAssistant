"""纯叠层搜索。状态用原始副本编号、行、列、方向、追加的转职道具表示。"""
from collections import Counter
from dataclasses import replace
from itertools import combinations, islice
from random import Random
from time import monotonic

from ..domain.models import BENCH_SIZE
from ..domain.stacking import DELTAS, RoundContext, suzuran_events, turn_stack_upper_bound, warfarin_facing
from .transfer_planner import ORB, check_inventory

DIRECTIONS = tuple(DELTAS)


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
        self.cache = {}
        self.best, self.value = (), ((-1, -1) if priority else -1, -1, -99)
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

    def score(self, state):
        if state not in self.cache:
            board, bench, buff = self.unpack(state)
            changes = warfarin_facing(self.game, board)
            if changes is None or changes:
                invalid = ((-1, -1) if self.priority else -1, -1, -99)
                if changes is None:
                    return invalid
                corrected = tuple((i,r,c,changes.get((r,c),d),item) for i,r,c,d,item in state)
                return self.score(corrected)
            report = turn_stack_upper_bound(self.game, board, bench, buff, self.context)
            total = report["total"]
            target = report["totals"].get(self.target, 0) if self.target else total
            objective = (report["totals"].get(self.priority, 0), target) if self.priority else target
            value = (objective,
                     total, -sum(bool(m[-1]) for m in state))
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
            if any(self.deps[i][:2]):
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
          wave="05", compare_model=False):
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
        for candidate in problem.variants(seed, Random(42)):
            problem.score(candidate)
            if problem.best:
                break
        if not problem.best:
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
    result = rank(problem, stage, wave, compare_model)
    score = problem.value[0]
    if priority:
        result["priorityScore"], score = score
        bound = bound[1] if bound and bound[0] == result["priorityScore"] else None
    result.update(score=score, bound=bound, optimal=proof, method=method,
                  trials=problem.trials, elapsed=round(monotonic()-start, 2))
    return result
