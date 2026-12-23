"""禁用盟约与干员可用性规则。"""
from __future__ import annotations

from .models import GameData, Operator


NON_BANNABLE_SUB = {"投资人", "协防干员", "绝技", "调和"}


def is_operator_banned(op: Operator, banned: set[str], excluded: set[str] | None = None) -> bool:
    # A complete server list can explicitly keep members of a banned bond.
    if excluded is not None:
        if op.name in excluded:
            return True
        if banned.intersection(op.main + op.sub):
            return False
    if op.main:
        return all(b in banned for b in op.main)
    if op.sub:
        return all(b in banned for b in op.sub)
    return False


def banned_reason(op: Operator, banned: set[str]) -> str:
    if op.main and all(b in banned for b in op.main):
        return "主盟约全禁：" + "、".join(op.main)
    if not op.main and op.sub and all(b in banned for b in op.sub):
        return "副盟约全禁：" + "、".join(op.sub)
    return ""


def analyze(game: GameData, banned: set[str], excluded: set[str] | None = None) -> dict:
    """返回禁用干员、可用干员、以及「禁用盟约下仍然可用」的干员。"""
    banned_ops: list[Operator] = []
    usable: list[Operator] = []
    by_bond: dict[str, list[Operator]] = {b: [] for b in banned}

    for op in game.operators.values():
        if is_operator_banned(op, banned, excluded):
            banned_ops.append(op)
            continue
        usable.append(op)
        for bond in set(op.main + op.sub):
            if bond in banned:
                by_bond.setdefault(bond, []).append(op)

    key = lambda o: (o.tier, o.name)
    banned_ops.sort(key=key)
    usable.sort(key=key)
    for ops in by_bond.values():
        ops.sort(key=key)
    return {
        "banned": banned_ops,
        "usable": usable,
        "by_bond": {k: v for k, v in by_bond.items() if v},
    }
