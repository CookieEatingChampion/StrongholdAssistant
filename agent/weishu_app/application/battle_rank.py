"""同分站位的路线与触发机会估计。只比较求解器已验证的同层数候选。"""
from collections import Counter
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


def footprint(op, r, c, face):
    dr, dc = DELTAS[face]
    return {(r + dr*x + dc*y, c + dc*x - dr*y) for y,x in op.range_cells}


class Battle:
    def __init__(self, problem, data, stage, wave):
        self.problem = problem
        self.actors = data["actors"]
        self.spawns = data["waves"][wave]
        self.routes = []
        self.cache = {}
        for row in self.spawns:
            path = path_cells(row, data["maps"][stage])
            self.routes.append((row, path, row["motion"] == "FLY"))
        self.count = sum(s["count"] for s in self.spawns)

    def exposure(self, entry):
        i, r, c, face, _ = entry
        if entry[:4] in self.cache:
            return self.cache[entry[:4]]
        op, p = self.problem.ops[i], self.problem.units[i]
        key = (op.form_id or p.charId) + ("+" if p.elite else "")
        air, block, interval, atk = self.actors.get(key, [not op.is_melee, int(op.is_melee), 1, 400])
        reach = footprint(op, r, c, face)
        windows, coverage, stops = [], [], []
        nearby = visible = 0
        for row, path, flying in self.routes:
            count = row["count"]
            if any(max(abs(x-r), abs(y-c)) == 1 for x,y in path):
                nearby += count
            hits = [j for j, cell in enumerate(path) if cell in reach]
            if hits:
                visible += count
            can_block = not flying and op.is_melee and block and (r,c) in path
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
            # 同等覆盖格数优先较早接敌，输出按基础攻击和攻击间隔归一。
            early = 1 - hits[0] / len(path)
            coverage.append(min(1, len(hits) / 4) * (.8 + .2*early) * min(1.5, atk / max(.1, interval) / 450))
        seconds = end = 0
        for a,b in sorted(windows):
            seconds += max(0, b-max(a,end))
            end = max(end,b)
        result = reach, coverage, stops, visible, nearby, seconds / max(.1, interval)
        self.cache[entry[:4]] = result
        return result

    def evaluate(self, state):
        p = self.problem
        board, bench, buff = p.unpack(state)
        if warfarin_facing(p.game, board) != {}:
            return
        report = turn_stack_upper_bound(p.game, board, bench, buff, p.context)
        totals = report["totals"]
        if (report["total"] != p.value[1] or
                (p.target and totals.get(p.target, 0) != (p.value[0][1] if p.priority else p.value[0])) or
                (p.priority and totals.get(p.priority, 0) != p.value[0][0])):
            return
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
        sustain = len(heals.intersection(board)) + 2 * len(heals & pressure)
        fight = (55 * offense / self.count + 25 * defense / max(1,ground)
                 + 20 * sustain / (len(board) + 2 * len(pressure)))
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
                skill = op.power_strike(unit.elite)
                costs = op.attack_skills.get("elite" if unit.elite else "base", [])
                cost = next((s[2] for s in costs if s[0] == skill), 5)
                chance = math.floor(attacks / max(1,cost))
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
        hint = f"输出覆盖 {offense/self.count:.0%} · 地面阻挡 {defense/max(ground,1):.0%} · 治疗覆盖 {len(heals.intersection(board))} 人"
        return round(estimate,1), round(fight,1), hint + ("\n" + "\n".join(notes) if notes else "")


def neighbors(problem, state):
    occupied = {(r,c) for _,r,c,_,_ in state}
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


def rank(problem, stage, wave, compare_model):
    data = json.loads((Path(DATA)/"route_v311.json").read_text(encoding="utf8"))
    if stage not in data["maps"]:
        return dict(problem.result(), battleNote="此地图无路线数据，仅比较理论层数")
    if wave not in data["waves"]:
        raise ValueError("未知波次模板")
    battle = Battle(problem, data, stage, wave)
    pool = {}
    for state in problem.ties:
        score = battle.evaluate(state)
        if score:
            pool[state] = score
    if not pool:
        raise ValueError("候选站位复核失败")
    seen = set(pool)
    for _ in range(3):
        leader = max(pool, key=lambda s: pool[s][:2])
        for state in neighbors(problem, leader):
            if state in seen:
                continue
            seen.add(state)
            score = battle.evaluate(state)
            if score:
                pool[state] = score
        if leader == max(pool, key=lambda s: pool[s][:2]):
            break
    ranked = sorted(pool, key=lambda s: pool[s][:2], reverse=True)
    def pack(state):
        estimate, fight, hint = pool[state]
        return dict(problem.result(state), estimate=estimate, fight=fight, battleHint=hint,
                    candidates=len(pool), total=problem.value[1])
    best = pack(ranked[0])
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
