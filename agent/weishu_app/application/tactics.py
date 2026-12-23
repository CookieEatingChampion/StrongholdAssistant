"""Single-frame preparation hints. Never infer empty bench slots from missing detections."""
from ..domain.models import BENCH_SIZE, Placement


def recommend_turn(game, scene, units, preferred=(), *, live_bonds=()):
    if not scene.phase.startswith("准备"):
        return "当前不是已确认的准备阶段，暂停建议。"
    ops = {op.name: op for op in game.operators.values()}
    board, bench = {}, []
    for u in units:
        if u.get("kind", "operator") != "operator" or u["name"] not in ops:
            continue
        p = Placement(ops[u["name"]].charId, u["row"], u["col"], elite=u.get("elite") is True)
        if p.row < 0:
            bench.append(p)
        else:
            board[p.row, p.col] = p

    def active(placed, reserve):
        counts = game.bond_counts(placed, reserve)
        return {b.name for b in game.bonds if counts.get(b.name, 0) >= b.need}

    baseline = active(board, bench)
    known = baseline | {b.name for b in scene.bonds if b.active}
    for bond in live_bonds:
        if bond["active"]:
            known.add(bond["name"])
        else:
            known.discard(bond["name"])
    incomplete = any(u.get("kind") == "unknown" or u["name"] not in ops
                     for u in units if u.get("kind") != "nonOperator")

    def gain(p, reserve):
        if incomplete:
            return []
        return sorted(active({**board, (-2, 0): p}, reserve) - known - baseline - {"独行"})

    lines = []
    live_shop = scene.phase == "准备 · 商店同步"
    open_shop = live_shop or scene.phase == "准备 · 商店展开"
    can_field = scene.remaining is not None and scene.remaining > 0
    candidates = []
    for i, p in enumerate(bench):
        extra = gain(p, bench[:i] + bench[i+1:])
        if extra:
            candidates.append((len(extra), game.operators[p.charId].name, extra))
    if candidates and (can_field or live_shop or not open_shop):
        _, name, extra = max(candidates)
        lines.append(f"有部署空位时先上备战区的{name}，可补齐{'、'.join(extra)}。")
    if live_shop:
        lines.insert(0, "已激活盟约 · " + ("、".join(sorted(known)) or "无"))
    if scene.phase == "准备 · 商店待同步":
        bonds = "、".join(sorted(known))
        status = f"已激活盟约 · {bonds}" if bonds else "当前阵容未激活盟约。"
        return "\n".join([status, *lines, "商店与金币未同步，暂无购买或刷新建议。"])
    if not open_shop:
        return "\n".join(lines + ["商店收起，暂停购买与刷新建议。"])
    if scene.gold is None:
        return "\n".join(lines + ["金币待确认，暂停消费建议。"])
    if sum(u["row"] < 0 for u in units) >= BENCH_SIZE:
        return "\n".join(lines + ["整备区疑似已满，先核对空位，不建议直接购买。"])

    options = []
    for slot, kind, name, price in scene.cards:
        if kind != "干员" or name not in ops:
            continue
        op = ops[name]
        extra = gain(Placement(op.charId, 0, 0), bench)
        wanted = op.charId in preferred
        if wanted or ((can_field or live_shop) and not candidates and extra):
            options.append((slot, name, price, wanted, extra))
    affordable = [o for o in options if o[2] is not None and 0 <= o[2] <= scene.gold]
    if affordable:
        slot, name, price, wanted, extra = max(affordable, key=lambda o: (o[3], len(o[4]), -o[2]))
        left = scene.gold - price
        reason = "目标阵容或偏好干员" if wanted else "上场可补齐" + "、".join(extra)
        lines.append(f"整备区有空位且商店可用时，买右起第{slot}格{name}（{reason}），花{price}，余{left}。")
        if not candidates and can_field and extra and not wanted:
            lines.append(f"若未触发合成，可上{name}补齐{'、'.join(extra)}。")
        if scene.level and scene.level < 6 and scene.upgrade is not None and left >= scene.upgrade:
            lines.append(f"若要扩编且费用未变，可再升本，余{left-scene.upgrade}。否则留钱。")
        else:
            lines.append(f"先留{left}，不追刷。")
    elif options:
        lines.append(f"保留{options[0][1]}，先核对价格和余额，暂不刷新。")
    else:
        targets = sorted(o.name for o in ops.values() if o.charId in preferred
                         and scene.level and o.tier <= scene.level)
        uncertain = not scene.cards or any(n == "待确认" or price is None for _, _, n, price in scene.cards)
        cost = scene.refresh
        if targets and not incomplete and not uncertain and scene.frozen is False and cost is not None:
            reserve = max(ops[n].cost for n in targets[:3])
            if scene.gold >= cost + reserve:
                lines.append(f"确认没有要留的牌后，最多刷1次，余{scene.gold-cost}。"
                             f"留{reserve}找偏好干员{'、'.join(targets[:3])}，刷后停手复核。")
        if not lines or (live_shop and len(lines) == 1):
            lines.append(f"先保留{scene.gold}金币，当前信息不足以推荐消费。")
    if incomplete:
        lines.append("有干员待确认，暂停按盟约缺口推荐。")
    return "\n".join(lines)
