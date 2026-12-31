"""Translate scored AlphaArk actions using indices from this exact snapshot."""
import math


def label(unit):
    row, col = unit["row"], unit["col"]
    where = f"备战{col+1}" if row < 0 else f"{row+1}行{col+1}列"
    return where + " · " + ("精锐" if unit["elite"] else "") + unit["name"]


def native_cards(request, actions, cells, excluded):
    shop, units = request["shop"], request["units"]
    gold = shop["gold"]
    rewards = shop.get("rewards") or []
    offers = rewards or shop["offers"]
    free = 10 - sum(u["row"] < 0 for u in units)
    loose = request.get("loosePositions") or []
    history = request.get("history") or {}
    ranked = []

    def at(seq, index):
        return seq[index] if type(index) is int and 0 <= index < len(seq) else None

    for entry in actions:
        a, score = entry["action"], entry["logit"]
        if type(score) not in (int,float) or not math.isfinite(score):
            continue
        kind = a["kind"]
        if rewards and kind not in ("offer","sell","field","equip"):
            continue
        cost = income = 0
        names = []
        extra = {}
        if kind in ("offer","buy"):
            o = at(offers,a.get("idx"))
            if not o or (kind=="offer") != bool(rewards) or o["name"]=="待确认":
                continue
            if not o["item"] and (free<=0 or not rewards and o["name"] in excluded):
                continue
            cost = o.get("price")
            extra["index"] = a["idx"]
            name = o["name"]
            names = [name]
            action = ("选择" if rewards else "购买")+name
            intent = "奖励选择" if rewards else "购入装备" if o["item"] else "招募干员"
        elif kind=="level":
            if shop["level"]>=6:
                continue
            cost = shop.get("upgrade")
            action, intent = f"升至 {shop['level']+1} 级","商店升级"
        elif kind=="refresh":
            if any(o["locked"] or o["name"]=="待确认" for o in offers):
                continue
            cost = 0 if (shop.get("freeRefreshes") or 0)>0 else 1
            action, intent = "刷新一次" if cost else "免费刷新一次","搜索目标"
        elif kind=="freeze":
            if history.get("froze") or not offers or any(o["locked"] for o in offers):
                continue
            action, intent = "锁定商店","保留商店"
        elif kind=="end":
            action, intent = "结束消费","进入调阵"
        elif kind in ("sell","field","bench","equip"):
            idx = a.get("target" if kind=="equip" else "uid")
            unit = at(units,idx)
            if not unit:
                continue
            extra["unitIndex"] = idx
            names = [unit["name"]]
            who = label(unit)
            if kind=="sell":
                income = a.get("income",0)
                if type(income) is not int or income<0:
                    continue
                action, intent = "出售"+who,"腾出位置" if free<=0 else "回收资金"
            elif kind=="equip":
                item = at(loose,a.get("item"))
                if not item or not 0<=item["col"]<5:
                    continue
                extra["gearSlot"] = item["col"]
                gear = ("升级版" if item.get("upgraded") else "")+item["name"]
                action, intent = f"将{gear}交给{who}",f"装备栏第 {item['col']+1} 格"
            elif kind=="field":
                pos = a.get("row"),a.get("col")
                if (unit["row"]>=0 or pos not in cells or
                        any((u["row"],u["col"])==pos for u in units) or
                        unit.get("instance") in history.get("benched",[])):
                    continue
                extra.update(row=pos[0],col=pos[1])
                action, intent = "上场"+who,"临时站位 · 朝右"
            else:
                if unit["row"]<0 or free<=0 or unit.get("instance") in history.get("fielded",[]):
                    continue
                action, intent = "撤回备战区 · "+who,"调整上场阵容"
        else:
            continue
        if type(cost) is not int or not 0<=cost<=gold:
            continue
        ranked.append(dict(kind=kind,action=action,reason=intent,next="",names=names,cost=cost,
                           left=gold-cost+income,logit=score,intents=[intent],**extra))
    ranked.sort(key=lambda c:-c["logit"])
    if ranked:
        total = sum(math.exp(c["logit"]-ranked[0]["logit"]) for c in ranked)
        for c in ranked:
            c["weight"] = 100*math.exp(c["logit"]-ranked[0]["logit"])/total
    return ranked
