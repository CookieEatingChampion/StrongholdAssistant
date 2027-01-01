"""复核叠层条件，按本回合路线和触发机会比较候选站位。"""
from collections import Counter
from itertools import chain
import json
import math
from pathlib import Path

from ..domain.stacking import DELTAS, turn_stack_upper_bound, warfarin_facing
from ..infrastructure.paths import DATA


def path_cells(row, paths):
    if row["motion"] == "WALK":
        a, b = row["start"]
        points = paths[f"{a},{b}->9,2"]
    else:
        waypoints = [row["start"], *row["via"], [9, 2]]
        points = []
        for (a,b), (x,y) in zip(waypoints, waypoints[1:]):
            n = max(abs(a-x), abs(b-y))
            points.extend((round(a+(x-a)*i/n), round(b+(y-b)*i/n)) for i in range(n))
        points.append([9, 2])
    return [(13-r, c) for r,c in points]


def footprint(op, r, c, face, skill_cells=None):
    dr, dc = DELTAS[face]
    cells = op.range_cells if skill_cells is None else skill_cells
    return {(r + dr*x + dc*y, c + dc*x - dr*y) for y,x in cells}


def resolve_preview(data, turn, actions):
    """Match current-round action indices to the ordinary v3.1.1 spawn table."""
    if not 1 <= turn <= 13:
        return None, "非普通回合，仅比较叠层"
    key = f"{turn:02}" if turn <= 7 else f"h{turn-7:02}"
    template = data["waves"][key]
    if not actions:
        return key, f"敌情未同步 · 普通波次 {key} 模板估算"
    rows, seen, names = [], set(), Counter()
    for action in actions:
        index, count, enemy = action["index"], action["count"], action["id"]
        if (index in seen or not 0 <= index < len(template) or not 1 <= count <= 60 or
                enemy not in data["enemies"]):
            return None, "敌情与模板不匹配，仅比较叠层"
        seen.add(index)
        name, motion, speed = data["enemies"][enemy]
        src = template[index]
        if motion != src["motion"]:
            return None, "敌人路线不匹配，仅比较叠层"
        window = src["count"] * src["interval"]
        rows.append(dict(src, key=enemy, count=count, speed=speed,
                         interval=max(window/count, .05*window) if count > 1 else 0))
        names[name] += count
    data["waves"]["current"] = rows
    air = sum(row["count"] for row in rows if row["motion"] == "FLY")
    detail = "、".join(f"{name}×{n}" for name,n in names.items())
    return "current", f"本回合预览 · 地面 {sum(names.values())-air} / 飞行 {air} · {detail}"


class Battle:
    def __init__(self, problem, data, stage, wave):
        self.problem = problem
        self.minimum = problem.value[1]
        self.totals = {}
        self.actors = data["actors"]
        self.spawns = data["waves"][wave]
        self.routes = []
        self.cache = {}
        self.strike_cache = {}
        for row in self.spawns:
            path = path_cells(row, data["maps"][stage])
            self.routes.append((row, path, row["motion"] == "FLY"))
        self.count = sum(s["count"] for s in self.spawns)
        paths = data["maps"][stage]
        self.lanes = [path_cells(dict(motion="WALK", start=[r, 10]), paths) for r in (9, 12)]
        # 从蓝门逆推连续共线路段。蓝门及紧邻的一格不算有效汇流。
        common = []
        for a, b in zip(*[reversed(path) for path in self.lanes]):
            if a != b:
                break
            common.append(a)
        anchors = [cell for cell in reversed(common[1:]) if cell in problem.cells and not problem.cells[cell]]
        self.join = anchors[0] if len(common) >= 3 and anchors else None
        # 红门贴脸汇合时，沿共同路径寻找有接敌纵深、后方可部署的拦截点。
        if self.join and any(self.join in lane[:3] for lane in self.lanes):
            for cell in anchors:
                j = self.lanes[0].index(cell)
                if j < 3 or cell in self.lanes[1][:3]:
                    continue
                prev = self.lanes[0][j-1]
                behind = (2*cell[0]-prev[0], 2*cell[1]-prev[1])
                if behind in problem.cells and behind == self.lanes[0][j+1]:
                    self.join = cell
                    break
        self.lane_sets = [set(path[1:-1]) for path in self.lanes]
        # For each holding cell, look backwards along each lane towards the spawn.
        self.approach = {}
        for path in self.lanes:
            for j, cell in enumerate(path[1:-1], 1):
                self.approach.setdefault(cell, set()).update(path[max(0, j-2):j])
        self.active = [any(not fly and path[0] == lane[0] for _, path, fly in self.routes)
                       for lane in self.lanes]
        field = problem.game.fields[stage, 1]
        self.safe = {cell for cell, high in problem.cells.items()
                     if high or field.view[cell[0]-field.row0][cell[1]-field.col0] == "f"}

    def first_contact(self, state, info):
        """Check interception in traversal order. Fences allow ranged units to stand safely."""
        p = self.problem
        occupants = {(r,c): i for i,r,c,_,_ in state}
        exposed = missing = 0
        labels = []
        for j, lane in enumerate(self.lanes):
            side = "下路" if j == 0 else "上路"
            if self.active[j]:
                first = "无阻挡"
                for cell in lane[1:-1]:
                    if cell not in occupants or cell in self.safe:
                        continue
                    i = occupants[cell]
                    op = p.ops[i]
                    key = (op.form_id or op.charId) + ("+" if p.units[i].elite else "")
                    block = self.actors.get(key, [False, int(op.is_melee)])[1]
                    if not block:
                        continue
                    first = op.name
                    if not op.is_melee:
                        exposed += 1
                        first += "（远程在前）"
                    break
                labels.append(side + "首接 " + first)
            flyers = [(k, path) for k,(_,path,fly) in enumerate(self.routes) if fly and path[0] == lane[0]]
            if flyers:
                covered = 0
                for k, path in flyers:
                    # A flyer crossing the other lane must not count as early coverage of its origin.
                    early = {cell for cell in path[:max(2, (len(path)+1)//2)]
                             if abs(cell[0] - lane[0][0]) <= 1}
                    if any(power[k] > 0 and reach & early for reach, power, *_ in info.values()):
                        covered += 1
                missing += len(flyers) - covered
                labels.append(f"{side}前段对空 {covered}/{len(flyers)} 批")
        return (exposed, missing), " · ".join(labels)

    def formation(self, state, info, report):
        p = self.problem
        core = {e["owner"] for e in report["details"] if e["phase"] == "战斗中" and e["amount"] > 0}
        melee_core = {(r,c) for i,r,c,_,_ in state if p.ops[i].is_melee and (r,c) in core}
        front = set()
        for cell in melee_core:
            if cell in self.approach:
                front.add(cell)
                front.update(info[cell][0] & self.approach[cell])
        blocks = [0, 0]
        quality = weight = 0
        anchored = 0
        forward = [0, 0]
        for i,r,c,face,_ in state:
            cell = r,c
            op = p.ops[i]
            reach = info[cell][0]
            on = [cell in lane for lane in self.lane_sets]
            hits = [len(reach & lane) for lane in self.lane_sets]
            key = (op.form_id or p.units[i].charId) + ("+" if p.units[i].elite else "")
            block = self.actors.get(key, [False, int(op.is_melee)])[1]
            for j in range(2):
                if on[j] and op.is_melee and cell not in self.safe:
                    blocks[j] += block
                    if not all(on):
                        forward[j] += block
            important = cell in core
            w = 3 if important else 1
            if op.is_melee:
                if important:
                    anchored += int(cell == self.join if self.join else on[0] and not on[1])
                if self.join:
                    distance = abs(r-self.join[0]) + abs(c-self.join[1])
                    value = .55 * max(0, 1-distance/3) + .45 * sum(on)/2
                    if not important and not all(on):
                        value *= .35
                else:
                    value = (1 if on[0] else .35 if on[1] else 0) if important else float(any(on))
                    if on[0] and important:
                        value *= max(.4, 1-.12*abs(c-7))
                    elif on[0] and not on[1]:
                        value += .15
                # 非核心阻挡位尽量接漏，避免提前截停核心需要的敌人。
                if not important and any(cell in path and any(a in path and path.index(cell) < path.index(a)
                                                              for a in melee_core) for path in self.lanes):
                    value -= .9
            else:
                # 围栏、高台或后排地面均可站。前排脆皮即使能阻挡也要扣分。
                safety = 1 if cell in self.safe or not any(on) else min(
                    min(1, path.index(cell)/5) for path in self.lanes if cell in path)
                if any(cell in path and any(a in path and path.index(cell) < path.index(a)
                                            for a in melee_core) for path in self.lanes):
                    safety = 0
                elif any(on) and cell not in self.safe:
                    safety *= .55
                both = min(1, min(hits)/2)
                span = min(1, sum(hits)/7)
                focus = float(self.join in reach) if self.join else both
                if not self.join:
                    # 只扫到蓝门口不算前置覆盖两路。
                    focus *= min(1, min(sum(col >= 6 for _,col in reach & lane)
                                        for lane in self.lane_sets)/2)
                value = .3*safety + .3*span + .4*focus
                if op.profession == "医疗" and not important:
                    value = .6*safety + .4*min(1, len(reach & info.keys())/4)
            # 迎敌和重叠是同层数、同防漏条件下的软偏好，不强制某一方向。
            if op.is_melee and op.battle_skill_range:
                # Skill range can reach a different lane even when normal attacks face away from it.
                coverage = info[cell][1]
                contact = sum(row["count"] * min(1., power) for (row, _, _), power in zip(self.routes, coverage))
                value = .62 * value + .38 * contact / self.count
            elif op.is_melee and cell in self.approach:
                incoming = self.approach[cell]
                contact = len(reach & incoming) / min(2, len(incoming))
                value = .62 * value + .38 * min(1., contact)
            elif not op.is_melee and front:
                trait = op.trait_elite if p.units[i].elite else op.trait_base
                if "攻击范围内" in trait or op.profession != "医疗":
                    overlap = len(front & reach) / len(front)
                    value = .35 * value + .40 * overlap + .25 * safety
            quality += w * value
            weight += w
        # 共线三挡，分路优先下三上一，门口兜底不代替前方分防。
        cover = blocks if self.join else forward
        holes = sum(active and not n for active,n in zip(self.active, cover))
        deficit = sum(max(0, goal-n) for active,n,goal in zip(self.active, cover, [3, 3 if self.join else 1]) if active)
        layout = "单路汇流" if self.join else "双路分防"
        label = f"{layout} · 近战阻挡 下路 {cover[0]} / 上路 {cover[1]}" + ("（包含共线路段）" if self.join else "（不计蓝门兜底）")
        if front:
            count = sum(bool(info[r,c][0] & front) for i,r,c,_,_ in state if not p.ops[i].is_melee)
            label += f" · 覆盖前线 {count} 名远程"
        return (holes, deficit, -anchored), max(0, min(1, quality/weight)), label

    def exposure(self, entry):
        i, r, c, face, _ = entry
        if entry[:4] in self.cache:
            return self.cache[entry[:4]]
        op, p = self.problem.ops[i], self.problem.units[i]
        key = (op.form_id or p.charId) + ("+" if p.elite else "")
        air, block, interval, atk = self.actors.get(key, [not op.is_melee, int(op.is_melee), 1, 400])
        reach = footprint(op, r, c, face)
        skill = op.battle_skill_range.get("elite" if p.elite else "base")
        coverage, stops, visible, nearby, attacks = self._range_exposure(
            reach, op, r, c, air, block, interval, atk, front_loaded=bool(skill))
        if skill:
            skill_reach = footprint(op, r, c, face, skill["cells"])
            skill_coverage, _, skill_visible, _, skill_attacks = self._range_exposure(
                skill_reach, op, r, c, air, block, interval, atk, front_loaded=True)
            uptime = skill["uptime"]
            coverage = [(1-uptime)*base + uptime*active for base, active in zip(coverage, skill_coverage)]
            visible = (1-uptime)*visible + uptime*skill_visible
            attacks = (1-uptime)*attacks + uptime*skill_attacks
            reach |= skill_reach
        result = reach, coverage, stops, visible, nearby, attacks
        self.cache[entry[:4]] = result
        return result

    def _range_exposure(self, reach, op, r, c, air, block, interval, atk, *, front_loaded):
        windows, coverage, stops = [], [], []
        nearby = visible = 0
        for row, path, flying in self.routes:
            count = row["count"]
            if any(max(abs(x-r), abs(y-c)) == 1 for x,y in path):
                nearby += count
            hits = [j for j, cell in enumerate(path) if cell in reach]
            if hits:
                visible += count
            can_block = not flying and op.is_melee and block and (r,c) in path[1:-1] and (r,c) not in self.safe
            # 靠近蓝门的阻挡点略加权，多路汇合格可覆盖多条路线。
            stops.append(min(1, block/2) * (.8 + .2 * path.index((r,c))/(len(path)-1)) if can_block else 0)
            if (flying and not air) or op.profession == "医疗" or not hits:
                coverage.append(0)
                continue
            speed = max(.1, row["speed"])
            # 不重叠的接敌时间窗，避免将同一秒经过的敌人当成多次普攻。
            for k in range(count):
                start = row["time"] + k * row["interval"]
                for j in hits:
                    at = start + j / speed
                    windows.append((at, at + 1/speed + (2 if can_block and path[j] == (r,c) else 0)))
            # 技能开关期间分别评价每个接敌格。越晚经过的格子越偏向兜底，不能抵消前线覆盖。
            if front_loaded:
                route_power = min(1, sum(1 - j / max(1, len(path)-1) for j in hits) / 4)
            else:
                early = 1 - hits[0] / len(path)
                route_power = min(1, len(hits) / 4) * (.8 + .2*early)
            coverage.append(route_power * min(1.5, atk / max(.1, interval) / 450))
        seconds = end = 0
        for a,b in sorted(windows):
            seconds += max(0, b-max(a,end))
            end = max(end,b)
        return coverage, stops, visible, nearby, seconds / max(.1, interval)

    def strike_opportunities(self, entry, info):
        """Count opportunities before the front line, without assuming every enemy leaks."""
        i,r,c,face,_ = entry
        p = self.problem
        op, unit = p.ops[i], p.units[i]
        actor = (op.form_id or op.charId) + ("+" if unit.elite else "")
        air, _, interval, _ = self.actors.get(actor, [not op.is_melee, 0, 1, 0])
        stops = {cell for cell, values in info.items() if cell not in self.safe and any(values[2])}
        limits = tuple(next((j for j,cell in enumerate(path) if cell in stops), len(path))
                       for path in self.lanes)
        key = entry[:4], limits
        if key in self.strike_cache:
            return self.strike_cache[key]
        reach = footprint(op, r, c, face)
        windows = []
        for row, path, flying in self.routes:
            if flying and not air:
                continue
            # For flyers, only credit the first half of the route as reliable contact.
            end = (len(path)-1)//2 if flying else limits[int(path[0] == self.lanes[1][0])]
            speed = max(.1, row["speed"])
            for j,cell in enumerate(path[:end+1]):
                if cell not in reach:
                    continue
                duration = 1/speed + (2 if not flying and j == end else 0)
                for k in range(row["count"]):
                    start = row["time"] + k * row["interval"] + j/speed
                    windows.append((start, start + duration))
        skill = op.power_strike(unit.elite)
        skills = op.attack_skills.get("elite" if unit.elite else "base", [])
        recovery, cost = next(((s[1],s[2]) for s in skills if s[0] == skill), ("", 5))
        if recovery == "INCREASE_WITH_TIME":
            # A charged skill can wait for a target, but cannot bank multiple casts.
            ready, chance = cost, 0
            for start, finish in sorted(windows):
                while max(ready, start) < finish:
                    ready = max(ready, start) + cost
                    chance += 1
        else:
            seconds = last = 0
            for start, finish in sorted(windows):
                seconds += max(0, finish - max(start,last))
                last = max(last, finish)
            chance = math.floor(seconds / max(.1,interval) / max(1,cost))
        self.strike_cache[key] = chance
        return chance

    def evaluate(self, state, *, minimum=None):
        p = self.problem
        in_range = p.friendly_fire(state)
        if in_range < 0:
            return
        board, bench, buff = p.unpack(state)
        if warfarin_facing(p.game, board) != {}:
            return
        report = turn_stack_upper_bound(p.game, board, bench, buff, p.context)
        totals = report["totals"]
        if (not (self.minimum if minimum is None else minimum) <= report["total"] <= p.value[1] or
                (p.target and totals.get(p.target, 0) != (p.value[0][1] if p.priority else p.value[0])) or
                (p.priority and totals.get(p.priority, 0) != p.value[0][0])):
            return
        self.totals[state] = report["total"]
        info = {(e[1], e[2]): self.exposure(e) for e in state}
        heals, pressure = set(), set()
        damage, blocks = Counter(), Counter()
        for cell, (reach, coverage, stops, *_) in info.items():
            op = p.game.operators[board[cell].charId]
            if op.profession == "医疗":
                heals.update(reach - {cell})
            if any(stops):
                pressure.add(cell)
            for j, power in enumerate(coverage):
                damage[j] += power
                blocks[j] += stops[j]
        # 每条出怪路线单独计分，避免高密度一路掩盖另一路完全漏防。
        offense = defense = ground = 0
        for j, (row, path, flying) in enumerate(self.routes):
            n = row["count"]
            offense += n * min(1, damage[j]/2.5)
            if not flying:
                ground += n
                defense += n * min(1, blocks[j])
        if getattr(self, "shells", None):
            owners = {e["owner"] for e in report["details"]}
            self.cores[state] = {i for i,r,c,_,_ in state if (r,c) in owners}
            self.guards[state] = tuple(min(2.5, damage[j]) if flying else min(1, blocks[j])
                                       for j, (_, _, flying) in enumerate(self.routes))
        sustain = len(heals.intersection(board)) + 2 * len(heals & pressure)
        fight = (55 * offense / self.count + 25 * defense / max(1,ground)
                 + 20 * sustain / (len(board) + 2 * len(pressure)))
        entries = {entry[1:3]: entry for entry in state}
        grants = {}
        estimate, notes = report["total"], []
        for e in report["details"]:
            if e["phase"] != "战斗中" or e["owner"] not in info:
                continue
            cell = e["owner"]
            unit = board[cell]
            op = p.game.operators[unit.charId]
            trait = op.trait_elite if unit.elite else op.trait_base
            _, _, _, visible, nearby, attacks = info[cell]
            need = e["trigger_count"]
            if e["source"].startswith("华法琳") or ("开启技能" in trait and op.power_strike(unit.elite)):
                chance = self.strike_opportunities(entries[cell], info)
                if e["source"].startswith("华法琳"):
                    grants[cell] = f"华法琳 → {op.name} · 预计触发 {min(chance,need)}/{need} 次"
            elif "部署时" in trait:
                # 未模拟撤退及再部署，默认仅一次。
                chance = 1
            elif "攻击范围内" in trait:
                chance = visible
            elif "周围八格" in trait:
                chance = nearby
            elif "每击倒" in trait and "所有【" not in trait:
                chance = min(visible, math.floor(attacks))
            else:
                continue
            loss = e["amount"] * (1 - min(1, chance / max(1, need)))
            if loss:
                estimate -= loss
                notes.append(f"{e['source']} · {e['bond']} 机会 {chance}/{need}")
        notes[:0] = grants.values()
        hint = f"输出覆盖 {offense/self.count:.0%} · 地面阻挡 {defense/max(ground,1):.0%} · 治疗覆盖 {len(heals.intersection(board))} 人"
        risk, formation, label = self.formation(state, info, report)
        preference = p.indomitable_preference(report, in_range)
        if preference:
            label += f" · 大丑正前方 {preference} 名不屈叠层干员"
        coverage = round(.45*fight + 55*formation, 1)
        contact, detail = self.first_contact(state, info)
        label += "\n" + detail
        return round(estimate,1), coverage, label + "\n" + hint + ("\n" + "\n".join(notes) if notes else ""), (risk[0], *contact, *risk[1:], -preference)


def relocate(problem, state, index, dest, faces):
    if len(set(dest.values())) != len(dest):
        return
    old = {state[k][1:3] for k in dest}
    new = set(dest.values())
    if any(cell not in problem.allowed[state[k][0]] for k,cell in dest.items()):
        return
    free = sorted(old-new, key=lambda cell: problem.cells[cell])
    displaced = [index[cell] for cell in sorted(new-old) if cell in index]
    displaced.sort(key=lambda k: len(problem.allowed[state[k][0]]))
    for k in displaced:
        spot = next((a for a in free if a in problem.allowed[state[k][0]]), None)
        if spot is None:
            return
        dest[k] = spot
        free.remove(spot)
    yield tuple((u,*dest.get(k,(a,b)),faces.get(k,f),t) for k,(u,a,b,f,t) in enumerate(state))


def neighbors(problem, state):
    occupied = {(r,c) for _,r,c,_,_ in state}
    # 将面朝关系连接成组，一次搬动整组，空出的格子用于置换被挤出的干员。
    index = {(r,c): j for j,(_,r,c,_,_) in enumerate(state)}
    groups = [{j} for j in range(len(state))]
    links = {}
    for j,(i,r,c,d,_) in enumerate(state):
        dr,dc = DELTAS[d]
        front, back, _ = problem.deps[i]
        for step in ([1] if front else []) + ([-1] if back else []) + ([2] if problem.ops[i].name == "铃兰" else []):
            k = index.get((r+step*dr,c+step*dc))
            if k is not None:
                links.setdefault(k, []).append((j, step))
                group = groups[j] | groups[k]
                for member in group:
                    groups[member] = group
    # 绕同一受益者调整一个面朝系干员，同时移动受益者和其他关联干员。
    for k, followers in links.items():
        group = groups[k]
        u,a,b,_,_ = state[k]
        for j,step in followers:
            for face,(dr,dc) in DELTAS.items():
                if face == state[j][3]:
                    continue
                for x,y in problem.allowed[u]:
                    dest = {n:(state[n][1]+x-a,state[n][2]+y-b) for n in sorted(group)}
                    dest[j] = (x-step*dr, y-step*dc)
                    yield from relocate(problem, state, index, dest, {j:face})
    for j,group in enumerate(groups):
        if len(group) < 2 or j != min(group):
            continue
        i,r,c,_,_ = state[j]
        for x,y in problem.allowed[i]:
            if (x,y) == (r,c):
                continue
            dest = {k:(state[k][1]+x-r,state[k][2]+y-c) for k in sorted(group)}
            yield from relocate(problem, state, index, dest, {})
    for dr,dc in DELTAS.values():
        if all((r+dr,c+dc) in problem.allowed[i] for i,r,c,_,_ in state):
            yield tuple((i,r+dr,c+dc,d,t) for i,r,c,d,t in state)
    for j,(i,r,c,d,item) in enumerate(state):
        for face in DELTAS:
            if d != face:
                yield state[:j] + ((i,r,c,face,item),) + state[j+1:]
        for cell in problem.allowed[i]:
            if cell not in occupied:
                yield state[:j] + ((i,*cell,d,item),) + state[j+1:]
        for k in range(j):
            u,x,y,f,t = state[k]
            if (x,y) in problem.allowed[i] and (r,c) in problem.allowed[u]:
                swap = list(state)
                swap[j], swap[k] = (i,x,y,d,item), (u,r,c,f,t)
                yield tuple(swap)


def model_score(problem, stage, battle, state):
    from ..infrastructure.alpha_ark import suggest, query
    board, bench, _ = problem.unpack(state)
    snapshot = suggest(problem.game, stage, [*board.values(), *bench], problem.cap == 9,
                       export_state=True, context=problem.context)
    enemies = Counter()
    routes = []
    for row in battle.spawns:
        enemies[row["key"]] += row["count"]
        routes.append(dict(m=row["motion"], s=row["start"], e=[9,2], c=row["via"]))
    snapshot["wave"] = dict(id=None, enemies=dict(enemies), routes=routes)
    value = query(snapshot, rating=True)
    if not math.isfinite(value):
        raise ValueError("评分异常")
    return value


def reorient(problem, state):
    """Move a complete linked formation without breaking its relative facing constraints."""
    directions = {v: k for k,v in DELTAS.items()}
    for swap in (False, True):
        for sy in (-1, 1):
            for sx in (-1, 1):
                def transform(y, x):
                    return (sy*x, sx*y) if swap else (sy*y, sx*x)
                offsets = [(i, *transform(r,c), directions[transform(*DELTAS[d])], t)
                           for i,r,c,d,t in state]
                anchor, y, x, _, _ = min(offsets, key=lambda a: len(problem.allowed[a[0]]))
                for row,col in problem.allowed[anchor]:
                    shifted = tuple((i,r+row-y,c+col-x,d,t) for i,r,c,d,t in offsets)
                    invalid = [k for k,(i,r,c,_,_) in enumerate(shifted) if (r,c) not in problem.allowed[i]]
                    if not invalid:
                        yield shifted
                    elif len(invalid) == 1:
                        # Keep a linked core intact when a peripheral unit lands on an obstacle.
                        k = invalid[0]
                        i,r,c,d,t = shifted[k]
                        free = set(problem.allowed[i]) - {m[1:3] for m in shifted}
                        for a,b in sorted(free, key=lambda a: (abs(a[0]-r)+abs(a[1]-c), a))[:3]:
                            yield shifted[:k] + ((i,a,b,d,t),) + shifted[k+1:]


def retarget(problem, state):
    """Move a facing-dependent supporter and turn it in the same step."""
    index = {(r,c): j for j,(_,r,c,_,_) in enumerate(state)}
    for j,(i,r,c,face,_) in enumerate(state):
        front, back, _ = problem.deps[i]
        if not (front or back):
            continue
        for target in index:
            if target == (r,c):
                continue
            for d,(dr,dc) in DELTAS.items():
                for step in ([1] if front else []) + ([-1] if back else []):
                    dest = target[0]-step*dr, target[1]-step*dc
                    if dest in index or dest not in problem.allowed[i]:
                        continue
                    yield from relocate(problem, state, index, {j: dest}, {j:d})


def grant_variants(problem, state):
    """Compare the recipient's facing and alternative Warfarin grants together."""
    for j,(i,r,c,face,item) in enumerate(state):
        if problem.ops[i].name != "华法琳":
            continue
        for k,(target,y,x,d,t) in enumerate(state):
            if not problem.ops[target].power_strike(problem.units[target].elite):
                continue
            for toward,(dr,dc) in DELTAS.items():
                dest = (y-dr, x-dc)
                unchanged = dest == (r,c) and toward == face
                if dest != (r,c) and any(m[1:3] == dest for m in state):
                    continue
                for direction in DELTAS:
                    if unchanged and direction == d:
                        continue
                    for variant in relocate(problem, state, {}, {j:dest}, {j:toward,k:direction}):
                        yield variant, unchanged


def adjustments(problem, state):
    field = {i: (r,c,d) for i,r,c,d,_ in state}
    swaps = len(problem.old ^ field.keys())
    moved = turned = 0
    for i in problem.old & field.keys():
        unit = problem.units[i]
        r,c,d = field[i]
        if (unit.row, unit.col) != (r,c):
            moved += 1
        elif unit.dir != d:
            turned += 1
    return swaps, moved, turned


def cannon_cells(stage, devices=None):
    if devices is None:
        devices = json.loads((Path(DATA)/"cannons_v311.json").read_text()).get(stage, [])
    cells = Counter()
    for d in devices:
        if (d["key"] != "trap_196_cnnon" or not d.get("active", not d.get("hidden"))
                or not d["route"] or min(d["spCost"], d["spRecovery"]) <= 0):
            continue
        dr, dc = DELTAS[d["dir"].lower()]
        r, c = d["pos"]
        r, c = r-dr*d["distance"], c+dc*d["distance"]
        if 9 <= r <= 12 and 0 <= c <= 10:
            for y in range(max(9,r-1), min(12,r+1)+1):
                for x in range(max(0,c-1), min(10,c+1)+1):
                    cells[13-y,x] += d["atk"]
    return cells


def rank(problem, stage, wave, compare_model, live_wave=None, flexible=False, deep=False):
    data = json.loads((Path(DATA)/"route_v311.json").read_text(encoding="utf8"))
    note = ""
    shells = cannon_cells(stage)
    cores = set()
    def danger(state):
        return sum(shells[r,c] * (1 + 2*int(not problem.ops[i].is_melee)
                   + int(problem.units[i].elite) + 3*int(i in cores or any(problem.deps[i])) + int(problem.ops[i].tier>=5))
                   for i,r,c,_,_ in state)
    def describe(state, name, plan):
        from .placement_steps import shortest
        trace = []
        instructions, positions = shortest(problem,state,trace)
        plan["trace"] = trace
        reserve = {c:i for (r,c),i in positions.items() if r < 0}
        for move in plan["moves"]:
            u = problem.units[positions[move["row"],move["col"]]]
            move.update(fromRow=-1 if u.bench else u.row, fromCol=u.slot if u.bench else u.col)
        plan.update(strategy=name, steps=instructions, reserve=[
            dict(slot=slot, fromRow=-1 if u.bench else u.row, fromCol=u.slot if u.bench else u.col)
            for slot,i in sorted(reserve.items()) for u in [problem.units[i]]])
        return plan

    if live_wave is not None:
        wave, note = resolve_preview(data, problem.context.turn, live_wave)
        if wave is None and 1 <= problem.context.turn <= 13:
            # A bounty or extra enemy may not map to a regular action index.
            wave, fallback = resolve_preview(data, problem.context.turn, [])
            note = "实况批次不匹配 · " + fallback.split(" · ")[-1]
        if wave is None:
            if not shells:
                return describe(problem.best,"叠层",dict(problem.result(), battleNote=note))
            ids = {e[0] for e in problem.best}
            safe = min((s for s in problem.ties if {e[0] for e in s} == ids),
                       key=danger, default=problem.best)
            note += (f" · 盐坨子炮单发物理 {max(shells.values())} · 同层加权威胁 "
                     f"{danger(problem.best)}→{danger(safe)} · 缺少路线，阻挡与对空待核对")
            return describe(safe,"叠层",dict(problem.result(safe), battleNote=note,
                threats=[dict(row=r,col=c,attack=power) for (r,c),power in shells.items()]))
    if stage not in data["maps"]:
        result = dict(problem.result(), battleNote="此地图无路线数据，仅比较理论层数")
        return describe(problem.best,"叠层",result) if live_wave is not None else result
    if wave not in data["waves"]:
        raise ValueError("未知波次模板")
    battle = Battle(problem, data, stage, wave)
    battle.shells = shells
    battle.guards = {}
    battle.cores = {}
    pool = {}
    balanced = flexible and not problem.target
    seeds = list(problem.ties)
    if balanced:
        battle.minimum = math.ceil(problem.value[1] * .95)
        # Keep distinct field lineups even when the first 64 exact ties are similar.
        lineups = set()
        for state, value in sorted(problem.cache.items(), key=lambda pair: pair[1], reverse=True):
            if value[1] < battle.minimum:
                continue
            ids = tuple(m[0] for m in state)
            if ids not in lineups:
                seeds.append(state)
                lineups.add(ids)
                if len(lineups) >= 24:
                    break
    for state in seeds:
        score = battle.evaluate(state)
        if score:
            pool[state] = score
    if not pool:
        raise ValueError("候选站位复核失败")
    seen = set(pool)
    def order(state):
        estimate, coverage, _, risk = pool[state]
        if balanced:
            swaps, moved, turned = adjustments(problem, state)
            utility = 70 * estimate / max(1, problem.value[1]) + .30 * coverage
            if live_wave is not None:
                utility -= swaps + .5 * moved + .15 * turned
            return (*risk[:4], -utility, *risk[4:], -battle.totals[state])
        return (*risk, -estimate, -coverage)

    if deep or flexible and live_wave is None:
        # Seed several orientations before local changes, including reflected linked groups.
        for seed in sorted(pool, key=order)[:6]:
            for state in reorient(problem, seed):
                if state in seen:
                    continue
                seen.add(state)
                score = battle.evaluate(state)
                if score:
                    pool[state] = score

    # Explore several distinct positions, including a high-stack branch. A single
    # local optimum can put the healer in front even when a rotation fixes both lanes.
    expanded = set()
    for _ in range(7):
        ordered = sorted(pool, key=order)
        leader = ordered[0]
        branches = [leader]
        if deep:
            poses = set()
            for candidate in [max(ordered, key=battle.totals.get), *ordered]:
                pose = tuple((i,r,c) for i,r,c,_,_ in candidate)
                if candidate in expanded or pose in poses:
                    continue
                poses.add(pose)
                if candidate != leader:
                    branches.append(candidate)
                if len(branches) >= 4:
                    break
        candidates = (chain(neighbors(problem,b), retarget(problem,b) if deep else ())
                      for b in branches if b not in expanded)
        for state in chain.from_iterable(candidates):
            if state in seen:
                continue
            seen.add(state)
            score = battle.evaluate(state)
            if score:
                pool[state] = score
        expanded.update(branches)
        if leader == min(pool, key=order) and len(branches) == 1:
            break
    if balanced:
        # A turn alone can trade a guaranteed prep bonus for more attack-trigger stacks.
        # Compare it directly with the same layout, never compound the allowance.
        for seed in sorted(pool, key=order)[:12]:
            base, _, _, risk = pool[seed]
            for state, turn_only in grant_variants(problem, seed):
                if state in pool:
                    continue
                floor = math.ceil(problem.value[1] * .90) if turn_only else battle.minimum
                score = battle.evaluate(state, minimum=floor)
                if score is None:
                    continue
                if battle.totals[state] < battle.minimum and (score[0] <= base or score[3] != risk):
                    continue
                pool[state] = score
    baseline = min(pool, key=order)
    if live_wave is not None and balanced and pool[baseline][3][0]:
        # Only relax the stack floor to repair an actual open ground lane.
        # One legal move/swap per lane, with no change of personnel.
        for _ in range(2):
            lead = min(pool, key=order)
            holes, _, air_gap = pool[lead][3][:3]
            if not holes:
                break
            index = {e[1:3]: j for j,e in enumerate(lead)}
            for lane, active in zip(battle.lane_sets, battle.active):
                if not active:
                    continue
                for j,(i,*_) in enumerate(lead):
                    if not problem.ops[i].is_melee:
                        continue
                    for cell in sorted((lane - battle.safe).intersection(problem.allowed[i])):
                        for s in relocate(problem,lead,index,{j:cell},{}):
                            if s in pool:
                                continue
                            score = battle.evaluate(s,minimum=0)
                            if score and score[3][0]<holes and score[3][2]<=air_gap:
                                pool[s] = score
            if min(pool,key=order)==lead:
                break
    ranked = sorted(pool, key=order)
    ranked = [s for s in ranked if pool[s][3] == pool[ranked[0]][3]
              and battle.totals[s] == battle.totals[ranked[0]]]
    original = ranked[0]
    if shells:
        # Keep the economic decision and route defenses fixed.
        cores = battle.cores[original]
        lineup = sorted(i for i,*_ in original)
        def safe(s):
            return (battle.totals[s] >= battle.totals[original] and pool[s][0] >= pool[original][0]
                    and pool[s][3][:4] <= pool[original][3][:4] and pool[s][1] >= pool[original][1]-3
                    and sorted(i for i,*_ in s) == lineup
                    and all(a >= b for a,b in zip(battle.guards[s],battle.guards[original])))
        selected = min(filter(safe,pool), key=lambda s:(danger(s),order(s)))
        ranked = [selected] + [s for s in ranked if s != selected]
    def pack(state):
        estimate, fight, hint, _ = pool[state]
        return dict(problem.result(state), estimate=estimate, fight=fight, battleHint=hint,
                    candidates=len(pool), total=battle.totals[state])
    best = pack(ranked[0])
    if live_wave is not None:
        from .placement_steps import identity
        def layout(s):
            return tuple(sorted((r,c,d,identity(problem.units[i])) for i,r,c,d,_ in s))
        options = {}
        def option(s, label):
            key = layout(s)
            if key not in options:
                plan = describe(s,label,pack(s))
                if shells:
                    plan["threats"] = [dict(row=r,col=c,attack=power) for (r,c),power in shells.items()]
                    zone = "、".join(f"{r}行{c-1}列" for r,c in sorted(shells))
                    warning = (f"盐坨子炮 · 单发物理 {max(shells.values())} · {zone}\n"
                               f"加权威胁 {danger(original)}→{danger(s)} · 预计层 {pool[original][0]}→{pool[s][0]}"
                               f" · 覆盖 {pool[original][1]}→{pool[s][1]}")
                    plan["battleHint"] = warning + "\n" + plan["battleHint"]
                plan.update(score=battle.totals[s], battleNote=note + ("\n"+warning if shells else ""))
                holes, exposed, air_gap = pool[s][3][:3]
                alerts = []
                if holes:
                    alerts.append(f"{holes} 路缺近战阻挡")
                if exposed:
                    alerts.append("远程首接")
                if air_gap:
                    alerts.append(f"{air_gap} 批缺前段对空")
                plan["defenseWarning"] = " · ".join(alerts)
                plan["battleNote"] += "\n" + " · ".join(pool[s][2].splitlines()[:2])
                if pool[baseline][3][0]>holes:
                    plan["battleNote"] += (f"\n补防取舍 · 预计层 {pool[baseline][0]}→{pool[s][0]}"
                                           f" · 覆盖 {pool[baseline][1]}→{pool[s][1]}")
                options[key] = plan
            return options[key]
        first = option(ranked[0], "实战优先" if balanced else "极限叠层")
        strict = min(pool,key=lambda s: (-battle.totals[s], *pool[s][3], -pool[s][0], -pool[s][1]))
        option(strict, "极限叠层")
        # Prefer minimal manipulation among comparable defensive candidates.
        short = sorted(pool,key=lambda s: (pool[s][3][:4], sum(adjustments(problem,s)), order(s)))[:24]
        for s in short:
            option(s,"少移动")
        others = [v for v in options.values() if v is not first]
        extra = [v for v in others if v["strategy"] == "极限叠层"]
        rest = [v for v in others if v["strategy"] != "极限叠层"]
        if rest:
            extra.append(min(rest,key=lambda v:(len(v["steps"]),-v["estimate"])))
        for s in sorted(pool,key=lambda s:(pool[s][3][:4],-pool[s][1],-pool[s][0])):
            if len(extra) >= 2:
                break
            plan = option(s,"覆盖优先")
            if plan is not first and plan not in extra:
                plan["strategy"] = "覆盖优先"
                extra.append(plan)
        first["options"] = extra
        return first
    if not compare_model:
        return best
    # 尽量让模型看到不同的落点，避免前五名全是同一布局的细微转向。
    distinct = {}
    for state in ranked:
        distinct.setdefault(tuple((i,r,c,t) for i,r,c,_,t in state), state)
    shortlist = list(distinct.values())[:5]
    if len(shortlist) < 5:
        shortlist += [s for s in ranked if s not in shortlist][:5-len(shortlist)]
    try:
        values = [model_score(problem, stage, battle, state) for state in shortlist]
    except (ValueError, OSError, KeyError, TimeoutError) as error:
        best["battleNote"] = f"模型复选不可用，保留本地方案 · {error}"
        return best
    idx = max(range(len(values)), key=values.__getitem__)
    best["rating"] = round(values[0], 2)
    best["battleNote"] = f"模型复选 {len(values)} 组" + (" · 站位一致" if not idx else "")
    if idx:
        best["alternative"] = dict(pack(shortlist[idx]), rating=round(values[idx], 2))
    return best
