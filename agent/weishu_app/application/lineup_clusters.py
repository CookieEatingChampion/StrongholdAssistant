"""Group recommendation cards by terminal roster and transition path."""
from __future__ import annotations


def _names(stage: dict) -> set[str]:
    return {unit["name"] for unit in stage.get("units", [])
            if isinstance(unit, dict) and isinstance(unit.get("name"), str)}


def _features(card: dict) -> tuple[set[str], set[str], set[str], set[str]]:
    stages = card.get("stages") or []
    if stages:
        early = _names(stages[0])
        middle = _names(stages[len(stages) // 2])
        terminal = _names(stages[-1])
    else:
        early = set()
        middle = set()
        terminal = set(card.get("operators") or [])
    bonds = set(card.get("requiredBonds") or card.get("bonds") or [])
    return terminal, middle, early, bonds


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def lineup_similarity(left: dict, right: dict) -> float:
    """Terminal operators dominate; middle/early units capture transition style."""
    a, b = _features(left), _features(right)
    weights = (.52, .25, .13, .10)
    return sum(weight * _jaccard(x, y) for weight, x, y in zip(weights, a, b))


def _quality(card: dict) -> tuple:
    return (len(card.get("requiredBonds") or []),
            min(20, int(card.get("likes") or 0)) + min(10, int(card.get("comments") or 0)),
            len(card.get("stages") or []), card.get("updated") or "", card.get("title") or "")


def clustered_recommendations(cards: list[dict], limit: int = 5) -> list[dict]:
    """Return one representative of each similarity cluster, in useful order."""
    groups: list[list[dict]] = []
    for card in sorted(cards, key=_quality, reverse=True):
        group = next((group for group in groups
                      if lineup_similarity(card, group[0]) >= .62), None)
        if group is None:
            groups.append([card])
        else:
            group.append(card)
    groups.sort(key=lambda group: (len(group), _quality(group[0])), reverse=True)
    representatives = []
    for group in groups[:limit]:
        result = dict(group[0])
        terminal = set.intersection(*(_features(card)[0] for card in group))
        middle = set.intersection(*(_features(card)[1] for card in group))
        shared = len(group) > 1
        details = [f"相似阵容 {len(group)} 套" if shared else "独立阵容"]
        if terminal:
            details.append(("终盘共用 " if shared else "终盘 ") + "、".join(sorted(terminal)[:3]))
        if middle:
            details.append(("过渡共用 " if shared else "过渡 ") + "、".join(sorted(middle)[:2]))
        result["clusterLabel"] = " · ".join(details)
        representatives.append(result)
    return representatives
