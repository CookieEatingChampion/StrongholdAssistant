"""One preparation snapshot. All spending branches are independent."""
from collections import Counter
from dataclasses import replace
import json
import math
import subprocess
from pathlib import Path
import sqlite3

from ..domain.ban_rules import is_operator_banned
from ..domain.models import BENCH_SIZE, Placement
from ..domain.stacking import RoundContext, turn_stack_upper_bound, warfarin_facing
from ..infrastructure.lineup_store import database_path
from ..infrastructure.paths import DATA
from .battle_rank import footprint, path_cells, resolve_preview
from ..domain.stacking import DELTAS
from .scene_advisor import _references


def report(game, request):
    cards = []
    data = dict(request,structured=True,usePolicy=True,cardsOut=cards,planOut={})
    text = (planner_advice if request["action"]=="plannerAdvice" else advise)(game,data)
    explanation = next((line for line in text.splitlines() if line.startswith(("大模型解读","解读不可用"))),None)
    if explanation:
        text = text.replace(explanation+"\n","",1)
    if request.get("coach"):
        for card in cards:
            if card["kind"]=="refresh":
                card["intents"] = ["本地推测 · "+card["reason"] if card["names"] else
                                   "经济模型建议换牌 · 刷新后没有明确且可负担的追牌目标"]
    result = dict(text=text,cards=cards,explanation=explanation,plan=data["planOut"] or None)
    if data.get("levelRank"):
        result["levelRank"] = data["levelRank"]
    if request.get("coach"):
        result["coachPhase"] = data.get("coachPhase","sync")
        if (request.get("history") or {}).get("intent"):
            from .coach_intent import filter_cards, forecast
            if cards and cards[0].get("weight") is None:
                cards[:] = filter_cards(cards, request)
                if not cards and not request["shop"].get("rewards"):
                    result["coachPhase"]="formation"
            elif not request.get("previewOnly"):
                try:
                    result["preview"] = forecast(game,request,cards)
                except (KeyError,ValueError,TypeError,IndexError,OSError,subprocess.SubprocessError):
                    result["preview"] = []
    return result


def planner_advice(game, request):
    """Build an isolated preparation snapshot from a planner draft."""
    ops = {op.name:op for op in game.operators.values()}
    names = request["cards"]
    if not 1 <= len(names) <= 10:
        return "模拟商店请填写 1 至 10 个干员名。"
    offers = []
    for slot,name in enumerate(names,1):
        if name not in ops:
            return f"未找到干员「{name}」，请核对名称。"
        op = ops[name]
        if name in request["excluded"] or op.tier > request["level"]:
            return f"{name} 已禁用或超过模拟商店等级，请修改名单或换一批。"
        offers.append(dict(slot=slot,name=name,item=False,price=op.cost,locked=False))
    shop = dict(gold=request["gold"],level=request["level"],upgrade=request.get("upgrade"),
                freeRefreshes=request["free"],offers=offers)
    scene = dict(request,shop=shop,bans=dict(exclusions={"规划器":request["excluded"]}),
                 wave=[],bonds=[],simulation=True)
    label = "模拟商店（右起） · "+"、".join(f"{o['name']}({o['price']})" for o in offers)
    return label+"\n"+advise(game,scene)


def advise(game, request):
    ops = {o.name:o for o in game.operators.values()}
    turn, shop = request.get("turn"), request.get("shop")
    units = request["units"]
    if any(u["name"] not in ops or u.get("elite") is None for u in units):
        return "身份待同步，暂停消费建议。"
    board, bench = {}, []
    for u in units:
        p = Placement(ops[u["name"]].charId,u["row"],u["col"],u.get("equipment") or [],
                      u.get("direction") or "right",u["row"]<0, u["col"],u["elite"])
        if p.bench:
            bench.append(p)
        else:
            board[p.row,p.col] = p
    bonds = request.get("bonds") or []
    active = {b["name"] for b in bonds if b["active"]}
    lines = ["已激活盟约 · " + (("、".join(sorted(active)) or "无") if bonds else "待同步")]
    if not shop or not turn or not 1 <= turn <= 15:
        return "\n".join(lines + ["回合或商店与金币未同步，暂停消费建议。"])
    gold, level = shop.get("gold"),shop.get("level")
    if type(gold) != int or gold < 0 or type(level) != int or not 1 <= level <= 6:
        return "金币或等级待核对，暂停消费。"
    coach = request.get("coach", False)
    rewards = shop.get("rewards") or []
    offers = rewards or shop["offers"]
    free = shop.get("freeRefreshes")
    room = BENCH_SIZE-len(bench)
    lines.insert(0,f"金币 {gold} · 商店 {level} 级 · 免费刷新 {free if free is not None else '待确认'} · 备战余 {room} 格")
    data = json.loads((Path(DATA)/"route_v311.json").read_text(encoding="utf8"))
    wave, note = resolve_preview(data,turn,request.get("wave") or [])
    lines.append(f"模拟第 {turn} 回合 · "+(f"普通波次 {wave} 模板估算" if wave else "非普通波次，仅比较叠层") if request.get("simulation") else note)
    air = wave == "current" and any(row["motion"]=="FLY" for row in data["waves"][wave])
    field = game.fields.get((request.get("stage"),1))
    cells = {(r,c):field.legend[t].get("高度") == "高台"
             for r,row in enumerate(field.view) for c,t in enumerate(row)
             if field.legend[t].get("可部署") == "是"} if field else {}
    if not board.keys() <= cells.keys():
        cells = {}
    simulated = request.get("simulation",False)
    config = request["context"] if simulated else {}
    ctx = RoundContext(turn=turn,level=level,life=config.get("life",18),other=config.get("other",0),
                       investor=config.get("investor",next((b["stacks"] for b in bonds if b["name"]=="投资人"),0)))
    buff = request.get("buff") if simulated else None
    squad = ((buff["row"],buff["col"]),buff["rounds"]) if buff else None
    def evaluate(line, reserve):
        return turn_stack_upper_bound(game,line,reserve,squad_buff=squad,context=ctx)
    base = evaluate(board,bench)
    before = set(base["active"])
    if simulated:
        active = before
        lines[1] = "推演激活盟约 · "+("、".join(sorted(active)) or "无")
    if cells or not simulated:
        lines.append(f"当前理论 +{base['total']} 层（生命 {ctx.life}，未计战损）。")
    if not cells:
        lines.append("仅分析阵容与经济，具体落点请切换至赛季地图。" if simulated else "地图待确认，暂不指定落点。")
    if bonds and before != active:
        lines.append("推演与实况盟约有差异，增减仅作参考，以局内显示为准。")
    owned = {p.charId for p in [*board.values(),*bench]}
    copies = Counter(p.charId for p in [*board.values(),*bench] if not p.elite)
    preferred = set(request.get("preferred") or ())
    available = {ops[o["name"]].charId for o in offers if not o["item"] and o["name"] in ops}
    try:
        refs = _references(game,owned,available,Path(database_path()),structured=True)
    except (sqlite3.Error,ValueError,OSError,TypeError,KeyError):
        refs = []
    cores = set().union(*(core for _,core in refs))
    bans = request.get("bans") or {}
    exclusions = bans.get("exclusions")
    excluded = {n for group in (exclusions or {}).values() for n in group}
    def banned(op):
        return is_operator_banned(op,set(bans.get("names",[])),excluded if exclusions is not None else None)
    # Plans are local hypotheses. Never substitute them for the policy logits.
    previous = request.get("previousPlan") or {}
    prior = previous.get("target") if previous.get("start",turn)<=turn else None
    from ..infrastructure.alpha_policy import pool
    excluded_names = [o.name for o in ops.values() if banned(o)]
    possible = pool(game,6,excluded_names,units)
    counts_now = game.bond_counts(board,bench)
    thresholds = {b.name:b.need for b in game.bonds}
    def opens(op):
        if len(board)>=8 or op.charId in owned:
            return []
        counts = game.bond_counts({**board,(-2,-2):Placement(op.charId,-2,-2)},bench)
        return sorted(b for b,need in thresholds.items() if counts_now.get(b,0)<need<=counts.get(b,0))
    def needed(op):
        return 2 if op.charId=="char_274_astesi" else 3
    def objective(op):
        if op.name not in possible:
            return None
        n = copies[op.charId]
        if n and n == needed(op)-1:
            return 4, "精锐合成"
        if op.charId not in owned:
            if op.charId in preferred:
                return 3, "目标构筑"
            if op.charId in cores:
                return 2, "攻略核心"
            if op.tier<=level and (gain:=opens(op)):
                return 1.5, "补齐"+"、".join(gain)
        if n and n < needed(op):
            return 1, "积累副本"
        return None
    goals = []
    for op in ops.values():
        if goal := objective(op):
            rank, why = goal
            goals.append((rank,op.name==prior,op.charId in available,op.tier<=level,-op.cost,op.name,why))
    target = None
    plan = request.get("planOut",{})
    if goals:
        *_,target,goal = max(goals)
        op = ops[target]
        keep = prior == target and previous.get("start",turn) <= turn
        start = previous.get("start",turn) if keep else turn
        count = copies[op.charId]
        detail = "尚未入队"
        if count:
            detail = f"已有 {count} 张，还差 {needed(op)-count} 张合成"
        if op.tier > level:
            step = f"先升至 {op.tier} 本，再找{target}"
        elif room <= 0:
            step = "先腾出备战位，再核对商店"
        elif op.charId in available:
            price = min((o["price"] for o in offers if not o["item"] and o["name"]==target
                         and type(o.get("price"))==int and o["price"]>=0),default=None)
            step = "已出现，价格待确认" if price is None else f"已出现，需 {price} 金" + (f"，还缺 {price-gold} 金" if price>gold else "，可直接抓取")
        else:
            step = f"留意{target}，本回合预留 {op.cost} 金" if gold>=op.cost else f"本回合距原价还差 {op.cost-gold} 金，先不追牌"
        change = f"延续第 {start} 回合目标" if keep and start<turn else "本局目标"
        if prior and not keep:
            change = f"从{prior}转向{target}"
        plan.update(target=target,start=start,title=f"{goal} · {target}",detail=f"{change} · {detail}。{step}。")
    else:
        plan.update(start=turn,target=None,title="稳住本回合",detail="先补对空覆盖" if air else "暂无明确追牌目标，优先核对阵容和站位。")

    def profile(op):
        why, value = [], 0
        if op.name == target:
            why.append("推进"+plan["title"])
            value += 12
        if op.charId in preferred:
            why.append("目标阵容或偏好")
            value += 50
        if op.charId in cores and op.charId not in owned:
            why.append("匹配攻略核心")
            value += 12
        if copies[op.charId]:
            n = copies[op.charId]
            why.append(f"已有普通副本×{n}，核对合成")
            value += 35 if n >= (1 if op.charId=="char_274_astesi" else 2) else 5
        if op.charId not in owned and len(board)<8:
            if op.is_melee and not any(game.operators[p.charId].is_melee for p in board.values()):
                why.append("缺近战首接，优先核对阻挡")
                value += 18
            if air and op.profession == "狙击":
                why.append("本波有飞行，核对对空射程")
                value += 10
        return value,why

    paths = data["maps"].get(request.get("stage"))
    routes = [(row["motion"],path_cells(row,paths)) for row in data["waves"][wave]] if paths and wave else []
    def coverage(op,cell,face,piece):
        pos = field.row0+cell[0],field.col0+cell[1]
        reach = footprint(op,*pos,face)
        # Weight early contact more strongly than tiles behind the holding line.
        count = sum(2*(1-i/len(route)) for motion,route in routes
                    if motion=="WALK" or op.profession=="狙击"
                    for i,tile in enumerate(route) if tile in reach)
        score = count/max(1,len(routes))
        if any(m=="WALK" and pos in route for m,route in routes):
            score += 3 if op.is_melee else -2
        boosted = False
        for (r,c),ally in board.items():
            if (r,c)==cell or game.operators[ally.charId].name!="华法琳":
                continue
            dr,dc = DELTAS.get(ally.dir,(0,0))
            if (r+dr,c+dc)==cell and op.power_strike(piece.elite):
                boosted = True
                score += 8 if count else 0
        return score,boosted and count>0

    def trial(op, index=None):
        # Compare single drags, never assume a sale or a merge. Existing units keep their facing.
        piece = bench[index] if index is not None else Placement(op.charId,0,0)
        reserve = bench if index is None else bench[:index]+bench[index+1:]
        best = None
        for cell,high in cells.items():
            old = board.get(cell)
            if (not old and len(board)>=8) or (high and op.is_melee):
                continue
            for face,arrow in (("right","→"),("up","↑"),("down","↓"),("left","←")):
                p = replace(piece,row=cell[0],col=cell[1],bench=False,dir=face)
                line = {**board,cell:p}
                if warfarin_facing(game,line) != {}:
                    continue
                after = evaluate(line,reserve+([replace(old,bench=True,row=-1)] if old else []))
                gain = sorted(set(after["active"])-before)
                loss = sorted(before-set(after["active"]))
                delta = after["total"]-base["total"]
                if index is not None and (loss or (delta<=0 and not gain)):
                    continue
                score = 20*len(gain)-30*len(loss) + max(-15,min(15,delta/3)) - (4 if old else 0)
                exposure,boosted = coverage(op,cell,face,p)
                score += exposure
                if best is None or score > best[0]:
                    move = f"{cell[0]+1}行{cell[1]+1}列 {arrow}"
                    if old:
                        move += " 换下"+game.operators[old.charId].name
                    benefit = f"，理论层差{delta:+d}"
                    if boosted:
                        benefit += "，可接华法琳增幅，核对强力击技能"
                    if gain:
                        benefit += "，新开"+"、".join(gain)
                    if loss:
                        benefit += "，失去"+"、".join(loss)
                    best = score,move+benefit,gain,loss,delta,exposure
        return best

    def refresh_targets(refresh):
        remaining = pool(game,level,excluded_names,units)
        targets = []
        for op in ops.values():
            if op.name not in remaining or op.cost+refresh>gold or op.charId in available:
                continue
            value,why = profile(op)
            if op.charId not in owned and len(board)<8:
                gain = opens(op)
                if gain:
                    value += 20*len(gain)
                    why.append("有空位时可补"+"、".join(gain))
            if value>0:
                targets.append((value,op.name,op.cost,"，".join(why)))
        targets.sort(key=lambda t:(-t[0],t[2],t[1]))
        return targets[:3] if room>0 else []

    # A full hand does not by itself justify selling a unit.
    blocked_cards = [o for o in offers if room<=0 and not o["item"] and o["name"] in ops
                     and type(o.get("price"))==int and 0<=o["price"]<=gold
                     and (rewards or not banned(ops[o["name"]]))]
    choices = []
    purchases = []
    policy = {}
    unavailable = "当前场景不支持经济模型"
    if request.get("usePolicy") and (coach or offers and not rewards) and len(offers)<=8 and len(board)<=9:
        from ..infrastructure.alpha_policy import infer
        try:
            actions = infer(request,excluded_names)
            if coach:
                from .coach_policy import native_cards
                cards = native_cards(request,actions,cells,excluded_names)
                if blocked_cards and rewards and not any(c["kind"]=="offer" for c in cards):
                    # A board sale or equip does not free a bench slot.
                    cards = [c for c in cards if c["kind"]=="field" or
                             c["kind"]=="sell" and units[c["unitIndex"]]["row"]<0]
                for card in cards:
                    if card["kind"]=="refresh":
                        targets = refresh_targets(card["cost"])
                        card["names"] = [t[1] for t in targets]
                        card["reason"] = " · ".join(f"{name}（预留{cost}金，{why}）" for _,name,cost,why in targets)
                if cards:
                    request["levelRank"] = next((i for i,c in enumerate(cards,1) if c["kind"]=="level"),None)
                    from .coach_intent import filter_cards
                    cards = filter_cards(cards,request)
                    if not cards:
                        request["coachPhase"]="sync" if rewards else "formation"
                        return "当前约束下无其他可执行候选"
                    request["cardsOut"].extend(cards[:5])
                    request["coachPhase"] = {"end":"formation","offer":"reward"}.get(cards[0]["kind"],"spend")
                    return "AlphaArk · 原生动作排序"
                unavailable = "当前动作与实况不匹配"
            else:
                policy = {(a["action"]["kind"],a["action"].get("idx")):a["logit"] for a in actions
                          if math.isfinite(a["logit"])}
        except FileNotFoundError:
            unavailable = "本机未安装经济引擎或数据"
        except subprocess.TimeoutExpired:
            unavailable = "经济推理超时"
        except subprocess.CalledProcessError as exc:
            unavailable = f"经济引擎异常退出（{exc.returncode}）"
        except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):
            unavailable = "经济模型未能解析局面或读取数据"

    def add(score,label,cost,why,then,kind,index=None,names=()):
        choices.append(dict(score=score,kind=kind,index=index,names=list(names),
                            action=label,cost=cost,left=gold-cost,reason=why,next=then))
    uncertain = (not offers and not coach) or any(o["name"]=="待确认" or type(o.get("price"))!=int or o["price"]<0 for o in offers)
    blocked = []
    for idx,o in enumerate(offers):
        name, price = o["name"], o.get("price")
        if coach and rewards and o["item"] and name != "待确认" and price == 0:
            add(0,"奖励选取 "+name,0,"装备奖励","核对装备栏","buy",idx,[name])
            continue
        if o["item"] and name!="待确认" and (("buy",idx) in policy or coach and not rewards) and type(price)==int and 0<=price<=gold:
            add(0,"买装备 "+name,price,"装备候选，未模拟装备收益","先核对背包空间及适用干员","buy",idx)
            continue
        if o["item"] or name not in ops or type(price)!=int or price<0:
            continue
        op = ops[name]
        if price>gold or room<=0 or (not rewards and banned(op)):
            blocked.append(name+("余额不足" if price>gold else "备战已满" if room<=0 else "禁用信息冲突"))
            continue
        score,why = profile(op)
        next_step = "确认合成和备战位置，再生成站位"
        result = trial(op) if op.charId not in owned else None
        if result:
            bonus,move,gain,loss,delta,exposure = result
            score += bonus
            next_step = "未合成时可试"+move+"，执行前复核分路和对空"
        significant = bool(why) or (result is not None and bonus>6)
        if not why:
            why.append(f"{op.profession} · "+ "、".join(op.bonds))
        action = ("奖励选取 " if rewards else f"买右起第{o['slot']}格 ")+name
        if ("buy",idx) in policy or (significant and score>0) or rewards or not board or coach:
            add(score-price,action,price,"，".join(why),next_step,"buy",idx,[name])
            tags, facts = [], []
            def mark(tag, fact):
                tags.append(tag)
                facts.append(fact)
            n = copies[op.charId]
            if n:
                left = needed(op)-n-1
                mark("精锐合成" if left<=0 else "凑对子",
                     f"已有 {n} 张普通卡，再拿一张" + ("可合成精锐" if left<=0 else f"后还差 {left} 张合成"))
            if op.name == target:
                mark("推进规划",plan["title"])
            if op.charId in preferred or op.charId in cores:
                mark("核心构筑" if op.charId in cores else "目标构筑",
                     "属于本地攻略核心" if op.charId in cores else "符合目标阵容或偏好")
            if not result and (opened:=opens(op)):
                mark("盟约激活","若可直接上场，人数可满足"+"、".join(opened))
            if result:
                if gain:
                    mark("盟约激活","按下方站位新开"+"、".join(gain))
                if loss:
                    facts.append("代价是失去"+"、".join(loss))
                if delta>0:
                    mark("盟约叠层",f"换阵后本回合理论多 {delta} 层")
                if exposure>0 and air and op.profession=="狙击":
                    mark("针对飞行","本波有飞行单位，需核对射程")
                if exposure>0 and not gain and delta<=0:
                    mark("单卡补强","可覆盖本波路径，收益依赖技能和朝向")
            if "获得时" in op.trait_base and any(w in op.trait_base for w in ("盟约之币","金币","免费刷新")):
                mark("经济运营",op.trait_base)
            if not tags and len(board)<8 and op.charId not in owned:
                mark("过渡补位",f"场上还有 {8-len(board)} 个空位，可补{op.profession}")
            card = choices[-1]
            card["intents"] = tags or ["候选抓取"]
            if facts:
                card["reason"] = "；".join(facts)
            purchases.append((card,op))
    # A conditional second purchase assumes no merge, sale, or reuse of bench space.
    # Do not combine independent deployment deltas or mutually exclusive rewards.
    if not rewards and room>=2:
        for first,op in purchases:
            alternatives = [(c,o) for c,o in purchases if o.charId!=op.charId
                            and c["cost"]<=first["left"] and c["score"]>0]
            if target and op.name!=target and ops[target].tier<=level:
                alternatives = [(c,o) for c,o in alternatives if o.name==target or c["cost"]+ops[target].cost<=first["left"]]
            if alternatives:
                second,_ = max(alternatives,key=lambda pair:pair[0]["score"])
                first["next"] = (f"若未合成、仍有空位且原牌未变，可再{second['action']}"
                                 f"（{second['reason']}），再花 {second['cost']}，余 {first['left']-second['cost']}，"
                                 "两张到手后重算站位。若只买首张，"+first["next"])
    if blocked:
        lines.append("暂缓 · "+"、".join(blocked))
    if rewards:
        lines.append("奖励三选一，选后重新同步。装备不参与干员排序。")
    else:
        upgrade = shop.get("upgrade")
        if type(upgrade)==int and level<6 and 0<=upgrade<=gold:
            unlock = sorted(op.name for op in ops.values() if op.tier==level+1 and op.charId in preferred and not banned(op))
            add(22 if unlock else 2,f"升至 {level+1} 级",upgrade,
                "可找目标 "+"、".join(unlock) if unlock else "拓宽后续可见卡池","升完核对新价格和余钱，暂不连刷","level")
        refresh = 0 if free and free>0 else 1
        targets = refresh_targets(refresh)
        if uncertain or any(o["locked"] for o in offers):
            lines.append("商店信息不全或有锁牌，暂停刷新。")
        elif targets and room>0:
            wanted = " · ".join(f"{i}. {name}（预留{cost}，{reason}）" for i,(_,name,cost,reason) in enumerate(targets[:3],1))
            add(min(30,targets[0][0]/2)+(6 if not refresh else 0),
                "确认无保留牌且刷新费用≤"+str(refresh)+"后刷一次",refresh,"依次找 "+wanted,
                "命中按顺序核对价格买一张，未命中停刷，按新商店重算升本或抓取。剩余卡池未知","refresh",names=[t[1] for t in targets[:3]])
    choices.sort(key=lambda x:-x["score"])
    status = "本地规则推演"
    if policy:
        # Keep only legal actions scored by the policy. Local heuristics annotate, never rerank.
        add(0,"结束经济操作",0,"不再消费，保留当前阵容","确认装备与站位后再准备开战","end")
        ranked = [c for c in choices if (c["kind"],c["index"]) in policy]
        ranked.sort(key=lambda c:-policy[c["kind"],c["index"]])
        if ranked:
            choices = ranked
            from ..infrastructure.alpha_env import HOME
            meta = HOME/"models.json"
            version = json.loads(meta.read_bytes())["Economy"] if meta.is_file() else "v0.3.2"
            status = f"AlphaArk {version} · 可执行经济候选，权重不代表胜率"
            top = policy[choices[0]["kind"],choices[0]["index"]]
            total = sum(math.exp(policy[c["kind"],c["index"]]-top) for c in choices)
            for c in choices:
                c["logit"] = policy[c["kind"],c["index"]]
                c["weight"] = 100*math.exp(c["logit"]-top)/total
    elif request.get("usePolicy"):
        status += " · "+unavailable
    if coach:
        if blocked_cards and not (rewards and choices):
            from .coach_policy import label
            wanted = max(blocked_cards,key=lambda o:profile(ops[o["name"]])[0])
            gain = profile(ops[wanted["name"]])[0]
            def keep(i):
                u = units[i]
                op = ops[u["name"]]
                return (bool(u.get("equipment")),u["elite"],op.charId in preferred|cores,
                        u["name"] in (target,wanted["name"]),copies[op.charId]>=2,
                        profile(op)[0],op.tier,-u["col"])
            reserve = sorted((i for i,u in enumerate(units) if u["row"]<0),key=keep)
            placements = [(i,r,c) for i in reversed(reserve) for (r,c),high in sorted(cells.items())
                          if (r,c) not in board and not high
                          and units[i].get("instance") not in (request.get("history") or {}).get("benched",[])]
            reason = "腾位后比较奖励" if rewards else "腾位后再评估购买"+wanted["name"]
            if len(board)<8 and placements:
                i,r,c = placements[0]
                add(0,"上场"+label(units[i]),0,reason,"核对上场","field",names=[units[i]["name"]])
                choices[-1].update(unitIndex=i,row=r,col=c,intents=[reason,"临时站位 · 朝右"])
                choices = [choices[-1]]
            elif reserve and (rewards or (not any(keep(reserve[0])[:5]) and gain>keep(reserve[0])[5])):
                i = reserve[0]
                add(0,"出售"+label(units[i]),0,reason,"核对余额","sell",names=[units[i]["name"]])
                choices[-1].update(unitIndex=i,intents=[reason,"本地估算 · 保留装备、精锐和核心优先"])
                choices = [choices[-1]]
        if not choices and not rewards:
            from .coach_policy import label
            for item in request.get("loosePositions") or []:
                if not 0<=item["col"]<5 or item["name"] not in ("坚守盾牌","维式重锤","盟约之币"):
                    continue
                for i,u in enumerate(units):
                    if u["row"]<0 or u.get("equipment"):
                        continue
                    if item["name"]=="坚守盾牌" and not ops[u["name"]].is_melee:
                        continue
                    gear = ("升级版" if item.get("upgraded") else "") + item["name"]
                    add(0,f"将{gear}交给"+label(u),0,"装备分配","核对装备栏","equip",names=[u["name"]])
                    choices[-1].update(unitIndex=i,gearSlot=item["col"],intents=[f"装备栏第 {item['col']+1} 格"])
                    break
        if choices:
            request["coachPhase"] = "reward" if rewards else "spend"
        elif rewards or uncertain or (level<6 and shop.get("upgrade") is None and gold>0):
            request["coachPhase"] = "sync"
        else:
            request["coachPhase"] = "formation"
    request["levelRank"] = next((i for i,c in enumerate(choices,1) if c["kind"]=="level"),None)
    # Keep an affordable upgrade available to the rule-based coach and advisor.
    upgrade_card = next((c for c in choices[5:] if c["kind"]=="level"),None)
    choices = choices[:5]
    if upgrade_card is not None:
        choices.append(upgrade_card)
    for c in choices:
        if "intents" not in c:
            c["intents"] = [{"end":"保留资源","level":"升本扩池","refresh":"搜索目标","buy":"装备补强"}[c["kind"]]]
        if c["kind"]=="buy" and c["names"] and target and c["names"][0]!=target and not rewards:
            planned = ops[target]
            if planned.tier<=level and c["left"]<planned.cost and planned.charId not in available:
                c["next"] = f"买后不足以按原价拿{target}（{planned.cost} 金），需取舍。"+c["next"]
    lines.append(status+" · 各方案独立，执行首步后重新生成")
    if policy:
        lines.append("单步模拟 · 未知首领、历史操作与策略未还原。站位、刷新目标及后续分支来自规则推演。")
    if request.get("useModel") and choices:
        from ..infrastructure.advisor_model import explain
        try:
            context = dict(turn=turn,gold=gold,level=level,room=room,air=air,active=sorted(active),plan=plan)
            sentence = explain(context,[{k:v for k,v in c.items() if k!="score"} for c in choices])
            lines.append("大模型解读（仅供参考） · "+sentence)
        except Exception:
            lines.append("解读不可用，保留原始决策与本地说明。")
    if request.get("structured"):
        request["cardsOut"].extend(choices)
    for i,c in enumerate([] if request.get("structured") else choices):
        lines.append(("首选" if i==0 else f"备选 {i}")+f" · {c['action']}，花 {c['cost']}，至少余 {c['left']}。{c['reason']}。\n  → {c['next']}。")
    if not choices:
        lines.append("暂无可确认的消费方案，先核对奖励、装备和备战空位。")
    if bench and cells and not coach:
        swaps = []
        for i,piece in enumerate(bench):
            op = game.operators[piece.charId]
            result = trial(op,i)
            if result:
                score,move,*_ = result
                swaps.append((score,f"备战{piece.slot+1} {op.name} → {move}"))
        if swaps:
            lines.append("不消费备选 · "+max(swaps)[1]+"。仅单格试算，复核首接后再换。")
    lines.append("开战前 · 核对近战首接"+("和飞行路线" if air else "")+("，在规划器复核站位。" if simulated else "，在实况棋盘对照新站位。")+"价格、锁定或阵容变化即停止。本回合余钱默认不结转。")
    if request.get("formation"):
        lines.append("保持原阵容时 · "+request["formation"])
    if refs:
        lines.append("本地阵容参考（仅已审核，攻略与当前版本可能不同）")
        lines.extend(summary for summary,_ in refs)
    return "\n".join(lines)
