"""Solo V3.1.1 special drafts. A title alone is often shared by multiple enemies."""
import json
import math
from pathlib import Path
import re
import subprocess
import unicodedata

from ..infrastructure.paths import DATA


def pool(turn):
    return [c for c in json.loads((Path(DATA)/"bounties_v311.json").read_text(encoding="utf8"))
            if c["turn"]==turn]


def _norm(text):
    return re.sub(r"[^\w]","",unicodedata.normalize("NFKC",text)).lower()


def recognize(turn, lines):
    cards = pool(turn)
    hits = {}
    for line in lines:
        text = _norm(line["text"])
        if len(line.get("box",[]))!=4 or line.get("score",1)<0.65:
            continue
        matches = []
        for card in cards:
            name = _norm(card["enemy"])
            if name and (text==name or name in text and
                         (len(name)>=2 or "悬赏" in text or "添加" in text)):
                matches.append((len(name),card))
        if not matches:
            continue
        _,card = max(matches,key=lambda p:p[0])
        x,y,w,h = line["box"]
        hits.setdefault(card["effectId"],(x+w/2,y+h/2))
    if len(hits)==6:
        rows = sorted(hits,key=lambda key:hits[key][1])
        if hits[rows[3]][1]-hits[rows[2]][1]<25:
            return []
        result = []
        for row in (rows[:3],rows[3:]):
            row.sort(key=lambda key:hits[key][0])
            if any(hits[b][0]-hits[a][0]<25 for a,b in zip(row,row[1:])):
                return []
            result.extend(row)
        return result
    if len(hits)!=3:
        return []
    spread = [max(v[i] for v in hits.values())-min(v[i] for v in hits.values()) for i in (0,1)]
    axis = int(spread[1]>spread[0])
    ordered = sorted(hits,key=lambda k:hits[k][axis])
    if any(hits[b][axis]-hits[a][axis]<25 for a,b in zip(ordered,ordered[1:])):
        return []
    return ordered


def recommend(game, request):
    by_id = {c["effectId"]:c for c in pool(request["turn"])}
    slots = request["ids"]
    occupied = set(request.get("occupied") or [])
    if len(slots) not in (3,6) or not occupied < set(range(len(slots))):
        raise ValueError("请核对悬赏位置和占用状态")
    available = [i for i in range(len(slots)) if i not in occupied]
    ids = [slots[i] for i in available]
    if len(set(ids))!=len(ids) or any(i not in by_id for i in ids):
        raise ValueError("请填写本轮可选悬赏")
    cards = [by_id[i] for i in ids]
    if request.get("shop") and request.get("stage") and request.get("units"):
        from ..infrastructure.alpha_policy import infer
        try:
            bans = request.get("bans") or {}
            excluded = {n for group in (bans.get("exclusions") or {}).values() for n in group}
            draft = dict(request,coach=True,bounties=cards,shop=dict(request["shop"],offers=[],rewards=[]))
            actions = infer(draft,excluded)
            scores = {a["action"]["idx"]:a["logit"] for a in actions
                      if a["action"]["kind"]=="card" and math.isfinite(a["logit"])}
            if set(scores)==set(range(len(cards))):
                return dict(index=available[max(scores,key=scores.get)],source="AlphaArk · 悬赏评分")
        except (KeyError,ValueError,TypeError,OSError,subprocess.SubprocessError):
            pass
    ranged = {o.name for o in game.operators.values() if o.profession in ("狙击","术师")}
    air = any(u["row"]>=0 and u["name"] in ranged for u in request.get("units",[]))
    def value(i):
        c = cards[i]
        return (c["coin"]*c["rounds"]/(1+c["hp"]*c["count"]/15000)
                * (0.25 if c["air"] and not air else 1))
    return dict(index=available[max(range(len(cards)),key=value)],source="本地估算 · 奖金、生命和对空")
