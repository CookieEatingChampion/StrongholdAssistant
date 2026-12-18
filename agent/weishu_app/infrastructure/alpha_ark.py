"""Local AlphaArk placement adapter for regular maps, V3_1_1."""
import http.client
import json
import os
from dataclasses import replace
from pathlib import Path

from .paths import DATA, INSTALL_DIR
from ..domain.models import BENCH_SIZE
from ..domain.stacking import RoundContext, warfarin_facing
from ..application.transfer_planner import arrange, check_inventory

DIRECTIONS = {"LEFT", "RIGHT", "UP", "DOWN"}


def build_catalog(chess_rows, item_rows):
    chess = {(p["charId"], p["isGolden"]): p for p in chess_rows
             if p.get("charId") and not p.get("isDiy")}
    # 普通与升级同名时仍取普通版。仅有升级形态的装备按其独立名称保留。
    items = {}
    for item in item_rows:
        if not item["isGolden"] or item["name"] not in items:
            items[item["name"]] = item["id"]
    return chess, items


def resolve_piece(game, chess, items, p):
    local = game.operators.get(p.charId)
    op = chess.get((local.form_id or p.charId, p.elite)) if local else None
    if op and local.form_id and (op["name"] != local.name or op["tier"] != local.tier):
        op = None
    if not local or not op:
        label = local.name if local else p.charId
        raise ValueError(f"AlphaArk 找不到干员 {label}（{'精锐' if p.elite else '普通'}，{p.charId}）")
    missing = [i for i in p.equips if i not in items]
    if missing:
        raise ValueError(f"AlphaArk 找不到{local.name}携带的装备：{'、'.join(missing)}")
    return op


def query(state, alternatives=False, rating=False):
    client = http.client.HTTPConnection("127.0.0.1", 8850, timeout=4)
    try:
        body = json.dumps(dict(state=state, mode="a", K=0 if rating else 16, seed=42, plans=alternatives)).encode()
        client.request("POST", "/", body, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError("站位服务没有接受当前局面")
        result = json.loads(response.read(65536))
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("请先运行 tools\\AlphaArk.cmd 启动本地服务，或切换到离线极限叠层") from exc
    finally:
        client.close()
    if not isinstance(result, dict) or result.get("fallback") or result.get("error"):
        raise ValueError("AlphaArk 未生成有效方案，保留原站位")
    if rating:
        if not isinstance(result.get("vStart"), (float, int)):
            raise ValueError("当前 AlphaArk 未提供站位评分")
        return result["vStart"]
    return (result.get("plan"), result.get("plans") or []) if alternatives else result.get("plan")


def placement_moves(plan, sources, tiles, melee):
    """保留原棋盘坐标，确保同名副本换位时也能带走各自的装备。"""
    seen, occupied, moves = set(), set(), []
    if not isinstance(plan, list):
        raise ValueError("缺少站位方案")
    for entry in plan:
        if not isinstance(entry, list) or len(entry) != 3:
            raise ValueError("站位格式错误")
        uid, key, direction = entry
        if (type(uid) is not int or uid not in sources or uid in seen or
                not isinstance(key, str) or key not in tiles or key in occupied or
                not isinstance(direction, str) or direction not in DIRECTIONS or
                (uid in melee and tiles[key] != "melee")):
            raise ValueError("站位冲突或不可部署，保留原站位")
        seen.add(uid)
        occupied.add(key)
        r, c = map(int, key.split(","))
        row, col = sources[uid]
        moves.append(dict(fromRow=row, fromCol=col, row=13-r, col=c, direction=direction.lower()))
    if seen != set(sources):
        raise ValueError("站位缺少场上干员")
    return moves


def select_lineup(game, roster, tiles, cap, inventory=None):
    """逐次移除边际收益最低的副本。每次评估都重新计算备战区盟约。"""
    selected = set(roster)
    ground = sum(t == "melee" for t in tiles.values())
    melee = {i for i, p in roster.items() if game.operators[p.charId].is_melee}
    limit = min(cap, len(tiles))

    def score(ids):
        field = {i: roster[i] for i in ids}
        counts = game.bond_counts(field, [p for i, p in roster.items() if i not in ids])
        if inventory:
            # 选人时估算可补齐的盟约，最终分配按实际位置、装备格和层数重新搜索。
            available = {p.charId for p in field.values() if not p.equips}
            for name, amount in inventory.items():
                grant = game.equip_by_name[name].grant
                eligible = {cid for cid in available if grant not in game.operators[cid].bonds}
                counts[grant] = counts.get(grant, 0) + min(amount, len(eligible))
        active = sum(3 if b.kind == "主盟约" else 2 for b in game.bonds
                     if counts.get(b.name, 0) >= b.need)
        strength = sum(game.operators[p.charId].tier + 3 * p.elite + len(p.equips)
                       for p in field.values())
        return active + strength, sum(not p.bench for p in field.values())

    while len(selected) > limit or len(selected & melee) > ground:
        candidates = selected & melee if len(selected & melee) > ground else selected
        selected.remove(max(candidates, key=lambda i: (*score(selected - {i}), i)))
    if not selected or len(roster) - len(selected) > BENCH_SIZE:
        raise ValueError("可部署格或备战席不足，无法保留全部干员")
    # 先放近战。远程优先保留原位，其次使用高台。
    free = dict(tiles)
    positions = {}
    for i in sorted(selected, key=lambda i: (i not in melee, roster[i].bench, i)):
        p = roster[i]
        old = f"{13-p.row},{p.col}"
        valid = [k for k in free if i not in melee or free[k] == "melee"]
        key = min(valid, key=lambda k: (k != old, free[k] != "ranged"))
        positions[i] = key
        del free[key]
    return positions, melee & selected


def summon_markers(plan, records, tables, tokens, tiles):
    """按引擎的朝向、射程和地形规则匹配空位，优先安置受限的召唤物。"""
    free = set(tiles) - {k for _, k, _ in plan}
    requests = []
    for uid, key, direction in plan:
        owner = tables["chess"][records[uid]["chessId"]]
        r, c = map(int, key.split(","))
        for tid, count in owner.get("tokens") or []:
            if not tokens[tid]["placeable"]:
                continue
            rule = tables["tokens"][tid]
            adjacent = tid == "token_10032_jesca2_jckshd"
            grid = [(1,0), (-1,0), (0,1), (0,-1)] if adjacent else owner.get("ownerGrid") or []
            cells = set()
            for a, b in grid:
                dr, dc = {"RIGHT": (a,b), "UP": (b,-a), "LEFT": (-a,-b), "DOWN": (-b,a)}[direction]
                cells.add(f"{r+dr},{c+dc}")
            place = rule["place"]
            allowed = {k for k in free if place == "all" or tiles[k] == place
                       or (place == "high" and tiles[k] == "ranged")}
            if adjacent or rule.get("ownerRange"):
                allowed &= cells
            if rule.get("ownerRangeOutside"):
                allowed -= cells
            def distance(k):
                x, y = map(int, k.split(","))
                return abs(x-r) + abs(y-c), -y, x
            choices = sorted(allowed, key=distance)
            requests.extend([(choices, tokens[tid]["name"], uid)] * count)
    requests.sort(key=lambda item: len(item[0]))
    assigned = {}
    def assign(index, visited):
        for key in requests[index][0]:
            if key in visited:
                continue
            visited.add(key)
            if key not in assigned or assign(assigned[key], visited):
                assigned[key] = index
                return True
        return False
    for i in range(len(requests)):
        assign(i, set())
    markers = []
    for key, index in assigned.items():
        r, c = map(int, key.split(","))
        _, name, uid = requests[index]
        markers.append(dict(row=13-r, col=c, name=name, owner=records[uid]["name"]))
    return markers, len(requests)


def suggest(game, stage, units, personnel=False, summons=False, transfers=None, squad_buff=None,
            *, balanced=False, export_state=False, context=RoundContext()):
    field = game.fields.get((stage, 1))
    if not field or not units:
        raise ValueError("请先选择普通地图，并在场上或备战席放置干员")
    home = Path(os.environ.get("ALPHA_ARK_HOME", Path(INSTALL_DIR) / "debug/alpha-ark"))
    data = home / "data/versions/act3autochess-v3_1_1"
    tables_file = home / "engine/tables_v3_1_1.json"
    files = [data / (name + ".json") for name in ("chess", "items", "stages", "tokens")]
    bundled = None
    if not all(path.is_file() for path in [tables_file, *files]):
        bundled = json.loads((Path(DATA) / "alpha_placement_v311.json").read_text(encoding="utf-8"))

    def read(key):
        if bundled is not None:
            return bundled[key]
        path = tables_file if key == "tables" else data / (key + ".json")
        return json.loads(path.read_text(encoding="utf-8"))

    terrain = read("stages").get(stage)
    if not terrain or not terrain["active"]:
        raise ValueError("AlphaArk 尚未支持这张地图")
    chess, items = build_catalog(read("chess").values(), read("items").values())
    tiles = {}
    for r in range(1, 5):
        for c in range(3, 10):
            info = field.legend[field.matrix[r][c]]
            if info.get("可部署") == "是":
                tiles[f"{13-r},{c}"] = "ranged" if info.get("高度") == "高台" else "melee"
    cap = 9 if personnel else 8
    roster = dict(enumerate(units, 1))
    records = {i: resolve_piece(game, chess, items, p) for i, p in roster.items()}
    inventory = check_inventory(game, {} if transfers is None else transfers)
    positions, melee = select_lineup(game, roster, tiles, cap, inventory)
    if export_state:
        positions = {i: f"{13-p.row},{p.col}" for i, p in roster.items() if not p.bench}
    buff_uid = next((i for i in positions if squad_buff and not roster[i].bench and
                     (roster[i].row, roster[i].col) == squad_buff[0]), None)
    def at_cell(uid, key, direction):
        r, c = map(int, key.split(","))
        return replace(roster[uid], row=13-r, col=c, bench=False, dir=direction.lower())

    def allocate(candidate):
        placed = [at_cell(i, key, d) for i, key, d in candidate]
        layout = {(p.row, p.col): p for p in placed}
        buff = next(((cell, squad_buff[1]) for cell, (i, _, _) in zip(layout, candidate)
                     if i == buff_uid), None)
        return arrange(game, layout, bench, inventory, buff, width=4 if sum(inventory.values()) <= 5 else 2, context=context)

    sources, pieces, board = {}, [], {}
    bench = [p for uid, p in roster.items() if uid not in positions]
    seed = [(i, k, roster[i].dir) for i, k in positions.items()]
    equipped = allocate(seed)[1] if inventory else {}
    bond_ids = {b.name: b.bid for b in game.bonds}
    for uid, p in roster.items():
        op = records[uid]
        at = positions.get(uid)
        if at:
            sources[uid] = (-1, p.slot) if p.bench else (p.row, p.col)
            p = at_cell(uid, at, p.dir)
            p = equipped.get((p.row, p.col), p)
            board[at] = p
        piece = dict(uid=uid, id=op["chessId"], e=int(p.elite), t=op["tier"],
                     it=[items[i] for i in p.equips], at=at, d=p.dir.upper())
        if set(game.effective_bonds(p)) - set(game.operators[p.charId].bonds):
            piece["rec"] = dict(position=op["position"], rangeGrid=op["rangeGrid"],
                                canHitFly=op["canHitFly"],
                                bonds=[bond_ids[b] for b in game.effective_bonds(p) if b in bond_ids])
        pieces.append(piece)
    counts = game.bond_counts(board, bench)
    bonds = {b.bid: [counts[b.name], int(counts[b.name] >= b.need), 0]
             for b in game.bonds if b.name in counts}
    layers = {}
    active_layers = context.other
    if context.investor:
        investor = bond_ids["投资人"]
        entry = bonds.setdefault(investor, [0, 0, 0])
        entry[2] = layers[investor] = context.investor
        if entry[1]:
            active_layers += context.investor
    routes = []
    for key in terrain["groundPaths"]:
        start, end = [list(map(int, v.split(","))) for v in key.split("->")]
        if end == [9, 2] and start in ([9, 10], [12, 10]):
            routes.append(dict(m="WALK", s=start, e=end, c=[]))
    state = dict(stage=stage, round=context.turn, boss=False, hidden=False, bossId=None,
                 lp=context.life, lvl=context.level, cap=cap, actLayers=active_layers,
                 layers=layers, bonds=bonds, pieces=pieces, deployMap=list(tiles.items()),
                 wave=dict(id=None, enemies={}, routes=routes))
    if export_state:
        return state
    plan, candidates = query(state, alternatives=True)
    shortlist = []
    moves, markers, total = [], [], 0
    best, seen = None, set()
    if summons:
        tables = read("tables")
        tokens = read("tokens")
    # 部分先锋在模型中可站高台。先校验本地限制，最后再尝试服务返回的初始布局。
    for candidate in [plan, *candidates[1:], *candidates[:1]]:
        try:
            alternative = placement_moves(candidate, sources, tiles, melee)
        except ValueError:
            continue
        layout = {(m["row"], m["col"]): at_cell(i, key, d)
                  for m, (i, key, d) in zip(alternative, candidate)}
        changes = warfarin_facing(game, layout)
        if changes is None:
            continue
        if changes:
            for move in alternative:
                move["direction"] = changes.get((move["row"], move["col"]), move["direction"])
            candidate = [[uid, key, m["direction"].upper()]
                         for (uid, key, _), m in zip(candidate, alternative)]
        other = []
        if summons:
            other, total = summon_markers(candidate, records, tables, tokens, tiles)
        if len(other) < len(markers):
            continue
        score = ()
        if inventory or balanced:
            signature = tuple(sorted(map(tuple, candidate)))
            if signature in seen:
                continue
            seen.add(signature)
            score, proposed, allocation = allocate(candidate)
            for move in alternative:
                move["transfer"] = allocation[move["row"], move["col"]]
            if balanced:
                shortlist.append((len(other), score[0], alternative, other, proposed))
        rank = (len(other), score)
        if best is None or rank > best:
            moves, markers, best = alternative, other, rank
        if not inventory and not balanced and len(markers) == total:
            break
    if not moves:
        raise ValueError("没有可部署的站位方案，保留原站位")
    if balanced:
        # 同等召唤物覆盖下，比较原推荐与叠层较高的三个候选。逐个重建已装备的实际局面。
        eligible = [row for row in shortlist if row[0] == len(markers)]
        top = [eligible[0], *sorted(eligible[1:], key=lambda row: -row[1])[:3]]
        ratings = []
        for _, _, _, _, proposed in top:
            snapshot = suggest(game, stage, [*proposed.values(), *bench], personnel, export_state=True, context=context)
            ratings.append(query(snapshot, rating=True))
        def scale(value, values):
            return (value-min(values)) / (max(values)-min(values) or 1)
        layers = [row[1] for row in top]
        idx = max(range(len(top)), key=lambda i: scale(ratings[i], ratings) + scale(layers[i], layers))
        _, score, moves, markers, _ = top[idx]
        return dict(moves=moves, summons=markers, summonTotal=total, score=score,
                    method="均衡", rating=round(ratings[idx], 2), trials=len(top))
    return dict(moves=moves, summons=markers, summonTotal=total)
