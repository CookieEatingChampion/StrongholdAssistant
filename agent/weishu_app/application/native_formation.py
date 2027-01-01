"""Validate AlphaArk's own layout and annotate it without reranking it."""
import json
from pathlib import Path

from .battle_rank import Battle, cannon_cells, resolve_preview
from .placement_steps import shortest, ARROWS
from .stack_solver import Problem
from ..domain.stacking import turn_stack_upper_bound
from ..infrastructure.alpha_policy import infer
from ..infrastructure.paths import DATA


def native_plan(game, stage, units, cap, context, request):
    if not 1 <= context.turn <= 13:
        raise ValueError("缺少首领身份")
    p = Problem(game, stage, units, cap, {}, None, None, False, None, context=context)
    if not p.old or len(p.old)>cap:
        raise ValueError("上场人数不匹配")
    live = request["coachRoster"]
    by_cell = {(u["row"],u["col"]):u for u in live}
    ordered = [by_cell[(-1,u.slot) if u.bench else (u.row-1,u.col-2)] for u in units]
    if any(op.name!=u["name"] for op,u in zip(p.ops,ordered)):
        raise ValueError("实况身份不匹配")
    result = infer(dict(formationRequest=True,coach=True,stage=stage,turn=context.turn,
                        wave=request.get("liveWave"),units=ordered,bonds=request.get("coachBonds") or [],
                        context=dict(life=context.life,investor=context.investor),
                        shop=dict(level=context.level,gold=0,offers=[])),[])
    # Use the same deployment masks as the native engine for passive swaps too.
    if len(result["allowed"])!=len(units):
        raise ValueError("部署范围缺失")
    for i in p.old:
        p.allowed[i] = [tuple(cell) for cell in result["allowed"][i] if tuple(cell) in p.cells]
    state = tuple((i,r,c,d,None) for i,r,c,d in result["moves"])
    if (len(state)!=len(p.old) or {m[0] for m in state}!=p.old or
            len({m[1:3] for m in state})!=len(state) or
            any((r,c) not in p.allowed[i] or d not in ARROWS for i,r,c,d,_ in state)):
        raise ValueError("原生落点不合法")
    trace = []
    steps, positions = shortest(p,state,trace)
    plan = p.result(state)
    for move in plan["moves"]:
        u = units[positions[move["row"],move["col"]]]
        move.update(fromRow=u.row,fromCol=u.col)
    board, bench, buff = p.unpack(state)
    report = turn_stack_upper_bound(game,board,bench,buff,context)
    leaks = result["leaks"]
    mode = "预览批次吻合" if result["matched"] else "回合模板估算"
    notes = [f"AlphaArk 原生站位 · 复奏试战漏敌 {leaks} 名（{mode}）"]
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
                reserve=[dict(slot=u.slot,fromRow=-1,fromCol=u.slot) for u in units if u.bench],
                threats=[dict(row=r,col=c,attack=a) for (r,c),a in shells.items()])
