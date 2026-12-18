"""转职库存按完整组合计数。已有装备锁定，候选方案不改动输入副本。"""
from dataclasses import replace

from ..domain.stacking import RoundContext, turn_stack_upper_bound

ORB = "变形同构体"


def check_inventory(game, inventory):
    if not isinstance(inventory, dict):
        raise ValueError("转职库存格式错误")
    for name, count in inventory.items():
        item = game.equip_by_name.get(name)
        if not item or not item.grant or type(count) is not int or not 0 <= count <= 99:
            raise ValueError(f"转职道具或数量无效：{name}")
    return {name: count for name, count in inventory.items() if count}


def arrange(game, lineup, bench, inventory, buff=None, width=4, context=RoundContext()):
    """以叠层上限、激活数、节省组合为序，保留多个分配分支以支持两组同时开盟约。"""
    cells = list(lineup)
    default = tuple(lineup.values())

    def score(pieces):
        board = dict(zip(cells, pieces))
        stack = turn_stack_upper_bound(game, board, bench, buff, context)
        return stack["total"], len(stack["active"]), -sum(a is not b for a, b in zip(default, pieces))

    initial = (None,) * len(cells)
    pool = {initial: (score(default), default)}
    def top(states):
        keep = sorted(states, key=lambda k: states[k][0], reverse=True)[:width]
        return {k: states[k] for k in keep}

    # 同盟约的不同道具相邻处理。中间保留未激活组合，避免第一件无收益时直接剪掉。
    for name in sorted(inventory, key=lambda n: game.equip_by_name[n].grant):
        grant = game.equip_by_name[name].grant
        frontier = pool
        for _ in range(min(inventory[name], len(cells))):
            options = {}
            for assignment, (_, pieces) in frontier.items():
                for i, p in enumerate(pieces):
                    if p.equips or grant in game.operators[p.charId].bonds:
                        continue
                    key = assignment[:i] + (name,) + assignment[i+1:]
                    if key in options:
                        continue
                    updated = pieces[:i] + (replace(p, equips=[ORB, name]),) + pieces[i+1:]
                    options[key] = score(updated), updated
            if not options:
                break
            frontier = top(options)
            pool = top({**pool, **frontier})
    assignment, (value, pieces) = max(pool.items(), key=lambda pair: pair[1][0])
    return value, dict(zip(cells, pieces)), dict(zip(cells, assignment))
