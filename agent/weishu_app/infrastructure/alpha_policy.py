"""Local AlphaArk snapshot adapter. Never send live state to a network service."""
from collections import Counter
from functools import lru_cache
import atexit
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


resident = False
_engine = None


@lru_cache(maxsize=6)
def _table(path):
    return list(json.loads(path.read_bytes()).values())


@atexit.register
def close_engine():
    global _engine
    if _engine:
        _engine.kill()
        _engine.wait()
        _engine.stdin.close()
        _engine.stdout.close()
        _engine = None


def _execute(exe, net, payload, env, timeout):
    global _engine
    raw = json.dumps(payload).encode()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not resident or not (exe.parent/"serve-v1").is_file():
        return json.loads(subprocess.run([exe,net], input=raw, capture_output=True, timeout=timeout,
                          creationflags=flags, env=env, check=True).stdout)
    # The desktop host serializes calls and terminates the whole tree on timeout.
    if _engine is None or _engine.poll() is not None:
        _engine = subprocess.Popen([exe,net,"--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, creationflags=flags, env=env)
    try:
        _engine.stdin.write(raw+b"\n")
        _engine.stdin.flush()
        line = _engine.stdout.readline()
        if not line:
            raise subprocess.CalledProcessError(_engine.wait(), "alpha_snapshot")
        return json.loads(line)
    except Exception:
        close_engine()
        raise


def infer(request, excluded):
    from .alpha_env import BIN, DATA, NET, environment
    exe = BIN/"alpha_snapshot.exe"
    if not exe.is_file() or not NET.is_file():
        raise FileNotFoundError("missing local model")
    def table(name):
        return _table(DATA/(name+".json"))
    chess = {v["name"]:v for v in table("chess") if not v["isGolden"] and not v.get("isDiy")}
    items = {(v["name"],v["isGolden"]):v["id"] for v in table("items")}
    coach = request.get("coach",False)
    history = request.get("history") or {}
    loose = request.get("loose") or []
    positions = request.get("loosePositions") or []
    if coach and "loosePositions" in request:
        missing = Counter(loose)-Counter(p["name"] for p in positions)
        if Counter(p["name"] for p in positions)-Counter(loose):
            raise ValueError("incomplete equipment row")
        # Unlocated inventory may be in the overflow queue. It is not actionable.
        used = {p["col"] for p in positions}
        spare = (i for i in range(5,32) if i not in used)
        positions = [*positions, *(dict(name=name,col=next(spare)) for name in missing.elements())]
    if not positions:
        positions = [dict(name=name,col=i) for i,name in enumerate(loose)]
    slots = [p["col"] for p in positions]
    if len(set(slots)) != len(slots) or any(not 0<=i<32 for i in slots):
        raise ValueError("equipment slots")
    bonds = {v["name"]:v["bondId"] for v in table("bonds")}
    shop = request["shop"]
    units = [dict(id=chess[u["name"]]["goldenId" if u["elite"] else "baseId"],
                  row=u["row"],col=u["col"],direction=u.get("direction","right"),
                  justFielded=u.get("instance") in history.get("fielded",[]),
                  justBenched=u.get("instance") in history.get("benched",[]),
                  gear=[items[k,bool(u.get("gearMask",0) & (1<<i))]
                        for i,k in enumerate(u.get("equipment") or [])]) for u in request["units"]]
    rewards = shop.get("rewards") if coach else None
    offers = [dict(o,id=items[o["name"],False] if o["item"] else chess[o["name"]]["baseId"])
              for o in rewards or shop["offers"]]
    layers = {bonds[b["name"]]:b["stacks"] for b in request.get("bonds",[]) if b["name"] in bonds}
    config = request.get("context") or {}
    if "investor" in config:
        layers[bonds["投资人"]] = config["investor"]
    formation = request.get("formationRequest",False)
    payload = dict(formation=formation,preview=request.get("wave") or [],stage=request.get("stage"),turn=request["turn"],life=config.get("life",18),
                   units=units,offers=offers,layers=layers,level=shop["level"],gold=shop["gold"],
                   coach=coach,history=history,froze=history.get("froze",False),reward=bool(rewards),
                   bounties=request.get("bounties",[]),
                   slots=slots,loose=[items[p["name"],p.get("upgraded",False)] for p in positions],
                   upgrade=shop.get("upgrade"),free=shop.get("freeRefreshes"),
                   excluded=[chess[n]["baseId"] for n in excluded if n in chess],
                   disabled=[bonds[n] for n in (request.get("bans") or {}).get("names",[]) if n in bonds])
    output = _execute(exe, NET, payload, environment(), 20 if formation else 8)
    if coach and output.get("schema")!=2:
        raise ValueError("outdated snapshot")
    if formation:
        if "moves" not in output:
            raise ValueError("adapter lacks placement")
        return output
    return output["actions"]
