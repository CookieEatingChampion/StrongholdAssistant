"""Local AlphaArk snapshot adapter. Never send live state to a network service."""
from collections import Counter
import json
from pathlib import Path
import subprocess

# V3_1_1 mode_single_20, ordinary operator slots. Offers don't consume copies.
SLOTS = (0,3,4,4,5,5,5)
HIDDEN = {"char_616_pithst","char_618_acrbot"}
COPIES = (0,12,14,18,16,8,5)


def pool(game, level, excluded, units):
    used = Counter()
    for u in units:
        used[u["name"]] += (2 if u["name"]=="星极" else 3) if u["elite"] else 1
    return {o.name:COPIES[o.tier]-used[o.name] for o in game.operators.values()
            if o.charId not in HIDDEN and 1<=o.tier<=level and o.name not in excluded and COPIES[o.tier]>used[o.name]}


def roll(game, request, rng):
    level = request["level"]
    weights = pool(game,level,request["excluded"],request["units"])
    return rng.choices(list(weights),weights=list(weights.values()),k=SLOTS[level]) if weights else []


def infer(request, excluded):
    from .alpha_env import BIN, DATA, NET, environment
    exe = BIN/"alpha_snapshot.exe"
    if not exe.is_file() or not NET.is_file():
        raise FileNotFoundError("missing local model")
    def table(name):
        return json.loads((DATA/(name+".json")).read_text(encoding="utf8")).values()
    chess = {v["name"]:v for v in table("chess") if not v["isGolden"] and not v.get("isDiy")}
    items = {}
    for v in table("items"):
        if not v["isGolden"] or v["name"] not in items:
            items[v["name"]] = v["id"]
    bonds = {v["name"]:v["bondId"] for v in table("bonds")}
    shop = request["shop"]
    units = [dict(id=chess[u["name"]]["goldenId" if u["elite"] else "baseId"],
                  row=u["row"],col=u["col"],direction=u.get("direction","right"),
                  gear=[items[k] for k in u.get("equipment") or []]) for u in request["units"]]
    offers = [dict(o,id=items[o["name"]] if o["item"] else chess[o["name"]]["baseId"])
              for o in shop["offers"]]
    layers = {bonds[b["name"]]:b["stacks"] for b in request.get("bonds",[]) if b["name"] in bonds}
    config = request.get("context") or {}
    if "investor" in config:
        layers[bonds["投资人"]] = config["investor"]
    payload = dict(stage=request.get("stage"),turn=request["turn"],life=config.get("life",18),
                   units=units,offers=offers,layers=layers,loose=[items[n] for n in request.get("loose") or []],level=shop["level"],gold=shop["gold"],
                   upgrade=shop.get("upgrade"),free=shop.get("freeRefreshes"),
                   excluded=[chess[n]["baseId"] for n in excluded if n in chess],
                   disabled=[bonds[n] for n in (request.get("bans") or {}).get("names",[]) if n in bonds])
    result = subprocess.run([exe,NET],input=json.dumps(payload).encode(),capture_output=True,timeout=8,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),env=environment(),check=True)
    return json.loads(result.stdout)["actions"]
