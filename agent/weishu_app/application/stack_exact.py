"""按上场副本及转职组合分解问题，CP-SAT 优化每组的位置和朝向。"""
from collections import Counter
from itertools import product
from time import monotonic

from ortools.sat.python import cp_model

from ..domain.stacking import DELTAS, TOP_LAYER, _modifiers, event_amount, stack_events, suzuran_events
from .stack_solver import ironhide_front


def assignments(problem, state):
    left = Counter(problem.stock)
    def visit(j, placed):
        if j == len(state):
            yield placed
            return
        i, r, c, d, _ = state[j]
        for item in [None, *problem.items[i]]:
            if item and not left[item]:
                continue
            left[item] -= 1
            yield from visit(j+1, placed + ((i, r, c, d, item),))
            left[item] += 1
    yield from visit(0, ())


def signature(state):
    return tuple((v[0], v[-1]) for v in state)


def configurations(problem):
    first = problem.best
    yield first
    # 先精修同阵容中仅移动一组转职的方案，再枚举其余组合。
    seen = {signature(first)}
    alternatives = []
    for j, (_, _, _, _, item) in enumerate(first):
        if not item:
            continue
        for k, (uid, _, _, _, other) in enumerate(first):
            if other or item not in problem.items[uid]:
                continue
            changed = list(first)
            changed[j] = (*first[j][:4], None)
            changed[k] = (*first[k][:4], item)
            alternatives.append(tuple(changed))
    for candidate in sorted(alternatives, key=problem.score, reverse=True):
        seen.add(signature(candidate))
        yield candidate
    if not problem.locked and any(op.name == "铃兰" for op in problem.ops):
        # 精修单次换人后的位置。换下上限加成干员可能让出更高的乘区。
        reserve = sorted(set(range(len(problem.units))) - {m[0] for m in first})
        swaps = []
        for uid in reserve:
            for j, (old, r, c, d, item) in enumerate(first):
                if old == problem.pin or (r, c) not in problem.allowed[uid]:
                    continue
                changed = list(first)
                changed[j] = (uid, r, c, d, item if item in problem.items[uid] else None)
                swaps.append(tuple(sorted(changed)))
        for candidate in sorted(swaps, key=problem.score, reverse=True):
            seen.add(signature(candidate))
            yield candidate
    for ids in problem.groups():
        seed = problem.seed(ids)
        if seed:
            for state in assignments(problem, seed):
                if signature(state) not in seen:
                    yield state


def fixed(problem, state, deadline):
    model = cp_model.CpModel()
    board, bench, buff = problem.unpack(state)
    pieces = list(board.values())
    game = problem.game
    names = [problem.ops[m[0]].name for m in state]
    n = len(state)
    positions, rows, directions = [], [], []
    offsets = {d: dr*16+dc for d, (dr, dc) in DELTAS.items()}
    def variable(values):
        return model.new_int_var_from_domain(cp_model.Domain.from_values(list(values)), "")
    for i, r, c, d, _ in state:
        allowed = problem.allowed[i]
        pos = variable([x*16+y for x, y in allowed])
        row = variable(sorted({x for x, y in allowed}))
        model.add_division_equality(row, pos, 16)
        delta = variable(offsets.values() if problem.directional[i] else [offsets[d]])
        model.add_hint(pos, r*16+c)
        model.add_hint(delta, offsets[d])
        positions.append(pos)
        rows.append(row)
        directions.append(delta)
    model.add_all_different(positions)
    for j, (uid, *_) in enumerate(state):
        if uid not in problem.ironhide:
            continue
        danger = [(r*16+c, offsets[face], cell) for r, c in problem.allowed[uid]
                  for face in offsets for cell in ironhide_front(r, c, face)]
        for k, (other, _, _, _, item) in enumerate(state):
            if k == j or problem.roles[other, item] != (True, False):
                continue
            allowed = set(problem.allowed[other])
            forbidden = [(pos, offset, r*16+c) for pos, offset, (r, c) in danger if (r, c) in allowed]
            if forbidden:
                model.add_forbidden_assignments([positions[j], directions[j], positions[k]], forbidden)
    for j, name in enumerate(names):
        if name == "华法琳":
            for k, p in enumerate(pieces):
                if k != j and not game.operators[p.charId].power_strike(p.elite):
                    model.add(positions[j] + directions[j] != positions[k])

    def equals(a, b):
        flag = model.new_bool_var("")
        model.add(a == b).only_enforce_if(flag)
        model.add(a != b).only_enforce_if(~flag)
        return flag

    def relation(j, k):
        if names[j] == "Mon3tr":
            return sum(equals(positions[j]-positions[k], diff) for diff in (-17,-16,-15,-1,1,15,16,17))
        return equals(positions[j]+directions[j], positions[k])

    def rewards(entries, mods=(0, 0, 0)):
        primary = secondary = 0
        for e in entries:
            if e["bond"] == TOP_LAYER:
                continue
            amount = event_amount(e, mods if e["phase"] == "战斗中" else (0,0,0))[0]
            if problem.priority == e["bond"]:
                primary += amount
            if not problem.target or problem.target == e["bond"]:
                secondary += amount
        return primary, secondary

    # 无棋盘归属的助力、备战区事件与位置无关。
    events, activated = stack_events(game, board, bench, context=problem.context)
    terms = [rewards(e for e in events if e["owner"] not in board)]
    scale = terms[0][1] + 1
    for k, (uid, *_) in enumerate(state):
        front, back, same_row = problem.deps[uid]
        same_row |= names[k] == "塞雷娅" and "罗比菈塔" in names
        others = [j for j in range(n) if j != k]
        if names[k] == "铃兰":
            # 第一、二格独立计分，第二格不要求第一格有人。
            for j in others:
                a, b = rewards(suzuran_events(game, None, pieces[j], activated, problem.context))
                if not a and not b:
                    continue
                for step in range(1, 3 if pieces[k].elite else 2):
                    hit = equals(positions[k] + step * directions[k], positions[j])
                    terms.append((a * hit, b * hit))
                    scale += b
            continue
        eligible = problem.ops[uid].power_strike(pieces[k].elite)
        links = [j for j in others if names[j] in ("凛御银灰", "Mon3tr", "阿米娅")
                 or names[j] == "华法琳" and eligible]
        # 每个收益表只依赖本人的前后格、同行人数和指向本人的增益。
        peers = [-1, *others] if front or back else [-1]
        counts = range(1, n+1) if same_row else [1]
        table = []
        for peer, count, flags in product(peers, counts, product((0,1), repeat=len(links))):
            if monotonic() >= deadline:
                return None, None, False
            # 构造与该局部关系等价的局面，复用正式规则提取该干员的所有结算事件。
            cells = [(10+j, 10+j*3) for j in range(n)]
            cells[k] = (0, 0)
            if peer >= 0:
                cells[peer] = (0, -1 if back else 1)
            vertical = peer >= 0 and same_row and count < n
            if vertical:
                cells[peer] = (-1, 0)
            if same_row:
                required = count - 1 - int(peer >= 0 and not vertical)
                for j in [j for j in others if j != peer][:required]:
                    cells[j] = (0, 10+j*3)
            synthetic = dict(zip(cells, pieces))
            old_direction = pieces[k].dir
            pieces[k].dir = "up" if vertical else "right"
            active = {cells[j] for j, yes in zip(links, flags) if yes}
            grants = {cells[j]: cells[k] for j in links if names[j] == "华法琳" and cells[j] in active}
            events, _ = stack_events(game, synthetic, bench, grants=grants, context=problem.context)
            local_buff = (cells[k], buff[1]) if buff and buff[0] == list(board)[k] else None
            mods = _modifiers(game, cells[k], synthetic, local_buff, links=active)
            pieces[k].dir = old_direction
            value = rewards((e for e in events if e["owner"] == cells[k]), mods)
            table.append((peer, count, *flags, value))
        values = {entry[-1] for entry in table}
        scale += max(v[1] for v in values)
        if len(values) == 1:
            terms.append(values.pop())
            continue
        # 剪掉不改变收益的维度，包括与本干员无关的朝向和增益。
        columns = []
        for idx in range(2 + len(links)):
            groups = {}
            for entry in table:
                groups.setdefault(entry[:idx] + entry[idx+1:-1], set()).add(entry[-1])
            if any(len(group) > 1 for group in groups.values()):
                columns.append(idx)
        args = []
        for idx in columns:
            if idx == 0:
                target = positions[k] + (-directions[k] if back else directions[k])
                expr = sum((j+1)*equals(target, positions[j]) for j in others)-1
            elif idx == 1:
                expr = 1 + sum(equals(rows[j], rows[k]) for j in others)
            else:
                expr = relation(links[idx-2], k)
            var = variable(sorted({row[idx] for row in table}))
            model.add(var == expr)
            args.append(var)
        reward = tuple(variable(sorted({v[j] for v in values})) for j in (0, 1))
        reduced = {tuple(row[idx] for idx in columns) + row[-1] for row in table}
        model.add_allowed_assignments([*args, *reward], sorted(reduced))
        terms.append(reward)
    # 本组合次目标的可达上界加一，保证任何一层优先盟约都不能被次目标抵消。
    model.maximize(sum(primary * scale + secondary for primary, secondary in terms))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_deterministic_time = 0.15
    if monotonic() >= deadline:
        return None, None, False
    if deadline != float("inf"):
        solver.parameters.max_time_in_seconds = max(0, deadline - monotonic())
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, None, False
    dirs = {v: k for k, v in offsets.items()}
    result = tuple((m[0], *divmod(solver.value(pos), 16), dirs[solver.value(d)], m[-1])
                   for m, pos, d in zip(state, positions, directions))
    value = problem.score(result)[0]
    def unpack(v):
        return divmod(round(v), scale) if problem.priority else round(v)
    if value != unpack(solver.objective_value):
        return value, None, False
    return value, unpack(solver.best_objective_bound), status == cp_model.OPTIMAL


def optimize(problem, deadline, limit=None):
    bound = (0, 0) if problem.priority else 0
    for index, state in enumerate(configurations(problem)):
        if (limit is not None and index >= limit) or monotonic() >= deadline:
            return False, None
        _, upper, _ = fixed(problem, state, deadline)
        if upper is None:
            return False, None
        bound = max(bound, upper)
    return bound == problem.value[0], bound
