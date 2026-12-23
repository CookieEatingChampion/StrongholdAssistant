"""阵容筛选、替换与推荐排序。"""
from __future__ import annotations

from dataclasses import dataclass

from ..domain.ban_rules import is_operator_banned
from .lineup_roles import infer_lineup_roles, infer_support_roles
from ..domain.models import GameData
from ..infrastructure.lineup_store import load_candidates


@dataclass
class Recommendation:
    title: str
    video_url: str
    operators: list[str]
    replacements: list[str]
    target_bonds: list[str]
    equipment: list[str]
    notes: str
    score: float
    reasons: list[str]
    evidence: list[dict]
    source_author: str = ""
    source_followers: int = 0
    source_published: str = ""
    required_bonds: list[str] | None = None
    stacking_bonds: list[str] | None = None
    stackers: list[str] | None = None
    finishers: list[str] | None = None
    supporters: list[str] | None = None
    rating_count: int = 0
    rating_average: float = 0.0
    lineup_id: int = 0
    version_label: str = ""
    preview_jpeg: bytes | None = None
    source_notes: list[dict] | None = None
    core: list[str] | None = None
    opening_strategy: str = ""
    lineup_name: str = ""


def recommend(game: GameData, banned: set[str], path: str | None = None,
              limit: int = 5, *, excluded: set[str] | None = None) -> list[Recommendation]:
    """推荐通过结构与证据校验的阵容，并兼容以前审核过的阵容。"""
    rows = load_candidates(path)

    available = {cid for cid, op in game.operators.items()
                 if not is_operator_banned(op, banned, excluded)}
    known_bonds = {b.name: b for b in game.bonds}
    out: list[Recommendation] = []
    for row in rows:
        operator_ids = row["operator_ids"]
        core_ids = set(row["core_ids"])
        alternative_ids = row["alternative_ids"]
        target_bonds = row["target_bonds"]
        required_bonds = row["required_bonds"]
        stacking_bonds = row["stacking_bonds"]
        stacker_ids = row["stacker_ids"]
        finisher_ids = row["finisher_ids"]
        if (not operator_ids or any(cid not in game.operators for cid in operator_ids)
                or not core_ids.issubset(operator_ids) or not core_ids.issubset(available)
                or any(b in banned or b not in known_bonds
                       for b in set(target_bonds + required_bonds + stacking_bonds))
                or any(cid not in operator_ids
                       for cid in stacker_ids + finisher_ids)):
            continue

        selected = [cid for cid in operator_ids if cid in available]
        missing = [cid for cid in operator_ids if cid not in available]
        replacements: list[str] = []
        for lost in missing:
            original = game.operators[lost]
            candidate = next((cid for cid in alternative_ids
                              if cid in available and cid not in selected
                              and cid in game.operators
                              and (set(game.operators[cid].bonds) & set(original.bonds)
                                   or game.operators[cid].profession == original.profession)), None)
            if candidate is None:
                break
            selected.append(candidate)
            replacements.append(f"{original.name} → {game.operators[candidate].name}")
        else:
            # 禁用盟约不可计入目标激活；同名干员只计一次。
            counts: dict[str, int] = {}
            for cid in set(selected):
                for bond in set(game.operators[cid].bonds) - banned:
                    counts[bond] = counts.get(bond, 0) + 1
            if any(counts.get(b, 0) < known_bonds[b].need for b in target_bonds):
                continue
            inferred_stackers, inferred_finishers = infer_lineup_roles(selected, game)
            inferred_supporters = infer_support_roles(selected, game)
            # Keep explicitly verified source roles if still on the field.
            shown_stackers = list(dict.fromkeys(
                [cid for cid in stacker_ids if cid in selected] + inferred_stackers))
            shown_finishers = list(dict.fromkeys(
                [cid for cid in finisher_ids if cid in selected] + inferred_finishers))
            confidence = max(0.0, min(1.0, float(row["confidence"])))
            rating_count = int(row["rating_count"])
            rating_average = float(row["rating_average"])
            # 少量评分向 3 分先验收缩，避免单个满分压过充分验证的阵容。
            rating_bonus = 15 * (rating_count * (rating_average - 3) /
                                 (rating_count + 5)) if rating_count else 0
            score = 60 * confidence + 10 * len(target_bonds) - 12 * len(replacements) + rating_bonus
            reasons = ["核心干员可用", "目标盟约可激活"]
            if replacements:
                reasons.append("需替换：" + "；".join(replacements))
            out.append(Recommendation(
                title=row["title"], video_url=row["video_url"],
                operators=[game.operators[cid].name for cid in selected],
                replacements=replacements, target_bonds=target_bonds,
                equipment=row["equipment"], notes=row["notes"],
                score=score, reasons=reasons, evidence=row["evidence"],
                source_author=row["uploader"], source_followers=row["follower_count"],
                source_published=row["published_at"], required_bonds=required_bonds,
                stacking_bonds=stacking_bonds,
                stackers=[game.operators[cid].name for cid in shown_stackers],
                finishers=[game.operators[cid].name for cid in shown_finishers],
                supporters=[game.operators[cid].name for cid in inferred_supporters],
                rating_count=rating_count, rating_average=rating_average,
                lineup_id=row["id"], version_label=row["version_label"],
                preview_jpeg=row["display_jpeg"], source_notes=row["research_notes"],
                core=[game.operators[cid].name for cid in operator_ids if cid in core_ids],
                opening_strategy=row["opening_strategy"] or "",
                lineup_name=row["lineup_name"] or ""))
    out.sort(key=lambda r: (-r.score, r.title))
    return out[:limit]
