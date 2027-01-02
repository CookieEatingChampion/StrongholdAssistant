"""Validate AlphaArk's own layout and annotate it without reranking it."""
import json
from pathlib import Path

from .battle_rank import Battle, cannon_cells, resolve_preview
from .placement_steps import shortest, ARROWS
from .stack_solver import Problem
from ..domain.stacking import turn_stack_upper_bound
from ..infrastructure.alpha_policy import infer
from ..infrastructure.paths import DATA


def final_roster(p, ordered, stage, context, intent):
    """Replay optional lineup actions privately. Only the final target becomes a drag list."""
    selected = [dict(u) for u in ordered]
    keep = {i for i,u in enumerate(ordered) if u.get("instance") in intent["keep"]}
    if len(keep)>p.cap:
        raise ValueError("锁定人数超过部署上限")
    def occupied():
        return {i for i,u in enumerate(selected) if u["row"]>=0}
    def layers(ids):
        state = [(i,selected[i]["row"]+1,selected[i]["col"]+2,selected[i]["direction"],None) for i in ids]
        return turn_stack_upper_bound(p.game,*p.unpack(state),context)["total"]
    def place(i, remove=None):
        free = set(p.allowed[i])-{(selected[j]["row"]+1,selected[j]["col"]+2) for j in occupied() if j!=remove}
        if not free:
            return False
        r,c = min(free)
        if remove is not None:
            selected[remove].update(row=-1,col=selected[i]["col"])
        selected[i].update(row=r-1,col=c-2,direction="right")
        return True
    for i in sorted(keep-occupied()):
        remove = None
        if len(occupied())>=p.cap:
            remove = max(occupied()-keep,key=lambda j:layers(occupied()-{j}))
        if not place(i,remove):
            raise ValueError("核心没有合法部署格")
    if intent["mode"]==0:
        return selected
    moved=set()
    for _ in range(min(len(selected),p.cap)):
        current=occupied()
        if len(current)==len(selected):
            break
        def economy(roster):
            actions=infer(dict(coach=True,stage=stage,turn=context.turn,units=roster,
                               shop=dict(level=context.level,gold=0,offers=[])),[])
            return [e["action"] for e in sorted(actions,key=lambda e:-e["logit"])
                    if e["action"]["kind"] in ("bench","field","end")]
        actions=economy(selected)
        remove=None
        if len(current)>=p.cap:
            if not actions or actions[0]["kind"]!="bench" or actions[0]["uid"] in keep|moved:
                break
            remove=actions[0]["uid"]
            slot=next((c for c in range(10) if not any(u["row"]<0 and u["col"]==c for u in selected)),None)
            if slot is None:
                break
            test=[dict(u) for u in selected]
            test[remove].update(row=-1,col=slot)
            actions=economy(test)
        choices=[a["uid"] for a in actions if a["kind"]=="field" and a["uid"] not in current|moved]
        if not choices:
            break
        base=layers(current)
        best=None
        for i in choices:
            before=[dict(u) for u in selected]
            if not place(i,remove):
                continue
            score=layers(occupied())
            if remove is None or score>=base:
                if best is None or score>best[0]:
                    best=score,selected,i
            selected=before
            if best and intent["mode"]!=2:
                break
        if best is None:
            break
        _,selected,i=best
        moved.update([i,remove])
    return selected


def native_plan(game, stage, units, cap, context, request):
    if not 1 <= context.turn <= 13:
        raise ValueError("缺少首领身份")
    p = Problem(game, stage, units, cap, {}, None, None, False, None, context=context)
    if len(p.old)>cap:
        raise ValueError("上场人数不匹配")
    live = request["coachRoster"]
    by_cell = {(u["row"],u["col"]):u for u in live}
    ordered = [by_cell[(-1,u.slot) if u.bench else (u.row-1,u.col-2)] for u in units]
    if any(op.name!=u["name"] for op,u in zip(p.ops,ordered)):
        raise ValueError("实况身份不匹配")
    intent=request.get("intent")
    if intent:
        ordered=final_roster(p,ordered,stage,context,intent)
    active={i for i,u in enumerate(ordered) if u["row"]>=0}
    if not active:
        raise ValueError("没有可部署干员")
    p.exact_instances=True
    result = infer(dict(formationRequest=True,coach=True,stage=stage,turn=context.turn,
                        wave=request.get("liveWave"),units=ordered,bonds=request.get("coachBonds") or [],
                        context=dict(life=context.life,investor=context.investor),
                        shop=dict(level=context.level,gold=0,offers=[])),[])
    # Use the same deployment masks as the native engine for passive swaps too.
    if len(result["allowed"])!=len(units):
        raise ValueError("部署范围缺失")
    for i in active:
        p.allowed[i] = [tuple(cell) for cell in result["allowed"][i] if tuple(cell) in p.cells]
    state = tuple((i,r,c,d,None) for i,r,c,d in result["moves"])
    if (len(state)!=len(active) or {m[0] for m in state}!=active or
            len({m[1:3] for m in state})!=len(state) or
            any((r,c) not in p.allowed[i] or d not in ARROWS for i,r,c,d,_ in state)):
        raise ValueError("原生落点不合法")
    trace = []
    steps, positions = shortest(p,state,trace)
    plan = p.result(state)
    for move in plan["moves"]:
        u = units[positions[move["row"],move["col"]]]
        move.update(fromRow=-1 if u.bench else u.row,fromCol=u.slot if u.bench else u.col)
    board, bench, buff = p.unpack(state)
    report = turn_stack_upper_bound(game,board,bench,buff,context)
    leaks = result["leaks"]
    mode = "预览批次吻合" if result["matched"] else "回合模板估算"
    notes = [f"AlphaArk 原生站位 · 复奏试战漏敌 {leaks} 名（{mode}）"]
    if intent:
        original = [(i,u.row,u.col,u.dir,None) for i,u in enumerate(units) if not u.bench]
        previous = turn_stack_upper_bound(game,*p.unpack(original),context)["total"]
        notes.append(f"叠层上限 {previous} → {report['total']}（{report['total']-previous:+}）")
    risks = [f"模拟漏敌 {leaks} 名"] if leaks else []
    data = json.loads((Path(DATA)/"route_v311.json").read_text(encoding="utf8"))
    wave, note = resolve_preview(data,context.turn,request.get("liveWave") or [])
    if not wave:
        wave,_ = resolve_preview(data,context.turn,[])
        note = "敌情不匹配 · 按回合模板复核"
    battle = Battle(p,data,stage,wave)
    info = {m[1:3]:battle.exposure(m) for m in state}
    (holes,*_),_,label = battle.formation(state,info,report)
    (exposed,gaps),detail = battle.first_contact(state,info)
    notes.extend([note,label,detail])
    if holes:
        risks.append(f"{holes} 路缺近战阻挡")
    if exposed:
        risks.append("远程首接")
    if gaps:
        risks.append(f"{gaps} 批缺前段对空")
    shells = cannon_cells(stage)
    for i,r,c,_,_ in state:
        if (r,c) in shells:
            risks.append(f"{p.ops[i].name} 受炮击 {shells[r,c]}")
    return dict(plan,steps=steps,trace=trace,score=report["total"],strategy="AlphaArk 原生站位",
                battleNote="\n".join(notes),defenseWarning=" · ".join(risks),
                reserve=[dict(slot=c,fromRow=-1 if units[i].bench else units[i].row,
                              fromCol=units[i].slot if units[i].bench else units[i].col)
                         for (r,c),i in positions.items() if r<0],
                threats=[dict(row=r,col=c,attack=a) for (r,c),a in shells.items()])
