"""Shortest operator-only drags for a fixed lineup. Bench order is immaterial."""
from collections import defaultdict


ARROWS = dict(up="↑", down="↓", left="←", right="→")


def identity(unit):
    return unit.charId, unit.elite, tuple(sorted(unit.equips))


def shortest(p, state, trace=None):
    units = p.units
    origin = [(-1,u.slot) if u.bench else (u.row,u.col) for u in units]
    initial = {cell:i for i,cell in enumerate(origin)}
    key = lambda i: i if getattr(p,"exact_instances",False) else identity(units[i])
    goals = {(r,c):(key(i),d) for i,r,c,d,_ in state}
    groups = defaultdict(list)
    for i,u in enumerate(units):
        groups[key(i)].append(i)
    # Match interchangeable copies, keeping already correct cells. Only one
    # representative of identical reserve copies is needed at each depth.
    fixed = {cell:cell for cell,(expected,d) in goals.items() if cell in initial and
             key(initial[cell]) == expected and units[initial[cell]].dir == d}
    todo = [cell for cell in goals if cell not in fixed]
    best = None

    def assign(k, edges):
        nonlocal best
        if k == len(todo):
            paths, cycles = components(edges)
            # Each chain takes one drag per edge. A cycle saves one iff a
            # passive piece can retain its original facing throughout.
            cost = len(edges) + sum(path[0][0] >= 0 and path[-1] in initial for path in paths)\
                - sum(any(units[initial[v]].dir == goals[edges[v]][1] for v in cycle)
                                    for cycle in cycles)
            if best is None or cost < best[0]:
                best = cost, paths, cycles, dict(edges)
            return
        dest = todo[k]
        reserve = False
        for i in groups[goals[dest][0]]:
            src = origin[i]
            if src in edges or src in fixed:
                continue
            if units[i].bench:
                if reserve:
                    continue
                reserve = True
            edges[src] = dest
            assign(k+1, edges)
            del edges[src]

    def components(edges):
        remain = set(edges)
        paths, cycles = [], []
        for v in sorted(remain - set(edges.values())):
            path = []
            while v in remain:
                path.append(v)
                remain.remove(v)
                v = edges[v]
            paths.append(path+[v])
        # A board piece with no destination and no incoming edge must withdraw.
        for cell in initial:
            if cell[0] >= 0 and cell not in edges and cell not in goals:
                paths.append([cell])
        while remain:
            v = min(remain)
            cycle = []
            while v in remain:
                remain.remove(v)
                cycle.append(v)
                v = edges[v]
            cycles.append(cycle)
        return paths, cycles

    assign(0,{})
    _, paths, cycles, edges = best
    now = initial.copy()
    facing = [u.dir for u in units]
    steps = []
    top = 1
    def label(cell):
        r,c = cell
        return f"备战{c+1}" if r < 0 else f"{r-top+1}行{c-1}列"
    def drag(src,dest,face=""):
        i = now[src]
        j = now.get(dest)
        if dest[0] >= 0 and dest not in p.allowed[i]:
            raise ValueError("目标地形不可部署")
        if j is not None and src[0] >= 0 and src not in p.allowed[j]:
            raise ValueError("交换地形不可部署")
        now.pop(src)
        if j is not None:
            now[src] = j
        now[dest] = i
        if sum(r >= 0 for r,c in now) > p.cap:
            raise ValueError("步骤超出上场人数")
        facing[i] = face
        if trace is not None:
            trace.append(dict(row=dest[0], col=dest[1], fromRow=origin[i][0],
                              fromCol=origin[i][1], direction=face))
        steps.append((src,dest,i,face))
    def fill(path):
        for a,b in reversed(list(zip(path,path[1:]))):
            drag(a,b,goals[b][1])

    # Split off one final position per swap. A melee passive on ground
    # cannot travel to high ground, so instead pull its successor onto it.
    for cycle in cycles:
        passive = next((v for v in cycle if units[initial[v]].dir == goals[edges[v]][1]),None)
        start = cycle.index(passive) if passive is not None else 0
        ring = cycle[start:]+cycle[:start]
        while len(ring)>1:
            if ring[-1] in p.allowed[now[ring[0]]]:
                drag(ring[-1],ring[0],goals[ring[0]][1])
                ring = [ring[-1]] + ring[1:-1]
            else:
                drag(ring[1],ring[0],goals[edges[ring[1]]][1])
                ring.pop(1)
        if passive is None:
            drag(ring[0],ring[0],goals[ring[0]][1])

    arrivals, exits = [], []
    for path in paths:
        if path[0][0] < 0:
            if path[-1] not in initial:
                arrivals.append(path)
            else:
                for dest in path[1:]:
                    drag(path[0],dest,goals[dest][1])
        elif path[-1] in initial:
            exits.append(path)
        else:
            fill(path)
    while exits and arrivals:
        out,inc = exits.pop(),arrivals.pop()
        fill(inc[1:])
        src,dest = out[-1],inc[1]
        # Use the empty tile as the intermediate even when both zones are full.
        if dest in p.allowed[now[src]]:
            drag(src,dest,goals[dest][1])
            drag(inc[0],dest,goals[dest][1])
        else:
            drag(inc[0],src,goals[dest][1])
            drag(src,dest,goals[dest][1])
        fill(out)
    for path in exits:
        slot = next((-1,k) for k in range(10) if (-1,k) not in now)
        drag(path[-1],slot)
        fill(path)
    for path in arrivals:
        fill(path)
    assert {(r,c):(key(i),facing[i]) for (r,c),i in now.items() if r>=0} == goals
    assert len(steps) == best[0]
    instructions = []
    for src,dest,i,face in steps:
        action = "转向" if src==dest else " → "+label(dest)
        instructions.append(f"{label(src)} {p.ops[i].name}{action} {ARROWS.get(face,'')}".strip())
    return instructions, now
