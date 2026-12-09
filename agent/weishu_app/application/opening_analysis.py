"""盟约、Boss / 特训 OCR 文本匹配与本局记录组装。"""
from __future__ import annotations

import os
import re
from datetime import datetime
from difflib import SequenceMatcher

from ..domain.models import Bond
from ..domain.text import normalize


def _fuzzy_contains(line: str, word: str, threshold: float = 0.82) -> bool:
    """在一行文字里找近似片段，容忍 OCR 的一两个字错。"""
    if not line or not word:
        return False
    if word in line:
        return True
    n = len(word)
    if n < 2 or len(line) < n:
        return False
    for i in range(len(line) - n + 1):
        if SequenceMatcher(None, word, line[i:i + n]).ratio() >= threshold:
            return True
    return False


def match_bonds(texts: list[str], bonds: list[Bond]) -> tuple[list[str], list[str]]:
    """从 OCR 文本里找盟约名，返回 (主盟约列表, 副盟约列表)。"""
    lines = [normalize(t) for t in texts if normalize(t)]
    joined = "".join(lines)                 # 名字被 OCR 拆成两行时也能拼回来
    main: list[str] = []
    sub: list[str] = []
    for b in bonds:
        word = normalize(b.name)
        if not word:
            continue
        hit = word in joined or any(_fuzzy_contains(line, word) for line in lines)
        if hit:
            (main if b.kind == "主盟约" else sub).append(b.name)
    return main, sub


def match_boss(texts: list[str], bosses: list[dict]) -> dict | None:
    lines = [normalize(t).removeprefix("敌方领袖").removeprefix("BOSS") for t in texts]
    candidates: dict[str, tuple[float, dict]] = {}
    for boss in bosses:
        word = normalize(boss.get("name", ""))
        if not word or word in candidates:
            continue
        best = 0.0
        for line in lines:
            if line == word:
                best = 1.0
                break
            # “假想敌·胄 / 铳 / 管”等只差最后一字，不能模糊猜。
            if len(word) >= 5 and not word.startswith("假想敌") and abs(len(line) - len(word)) <= 1:
                best = max(best, SequenceMatcher(None, word, line).ratio())
        if best >= .86:
            candidates[word] = (best, boss)
    ranked = sorted(candidates.values(), key=lambda item: item[0], reverse=True)
    if not ranked or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < .10):
        return None
    return ranked[0][1]


def match_training(texts: list[str], groups: list[dict]) -> dict[str, list[str]]:
    """返回 {分组名: [识别到的敌人名]}；只保留有命中的分组。"""
    lines = [normalize(t) for t in texts if normalize(t)]
    # 分组名在「特训敌人·持续」之类的标题中才是可靠信号。
    explicit = {g["name"] for g in groups
                if any(line == "特训敌人" + normalize(g["name"]) for line in lines)}
    enemy_groups: dict[str, set[str]] = {}
    for g in groups:
        for enemy in g.get("enemies", []):
            enemy_groups.setdefault(normalize(enemy), set()).add(g["name"])
    evidence = set()
    for text in texts:
        if normalize(text).startswith("特训敌人"):
            names = re.split(r"[:：]", text, maxsplit=1)
            if len(names) == 2:
                evidence.update(normalize(part) for part in re.split(r"[\s、，,]+", names[1]) if part)
        else:
            evidence.add(normalize(text))
    matched: dict[str, list[str]] = {}
    for g in groups:
        group = g["name"]
        hits = [enemy for enemy in g.get("enemies", []) if normalize(enemy) in evidence
                and (group in explicit or (not explicit and len(enemy_groups[normalize(enemy)]) == 1))]
        if group in explicit or hits:
            matched[group] = hits
    return matched


def match_boss_panel(lines: list[dict], bosses: list[dict],
                     groups: list[dict]) -> tuple[dict | None, dict[str, list[str]]]:
    """通过「敌方领袖」的文字框定位右栏，并允许 Boss 名在栏内换行。"""
    boxes = []
    for line in lines:
        text = line["text"].strip()
        box = line.get("box", [])
        if text and len(box) == 4 and line.get("score", 0) >= .60:
            boxes.append((text, *box))
    boxes.sort(key=lambda entry: (entry[2], entry[1]))
    anchor = next((entry for entry in boxes if normalize(entry[0]).startswith("敌方领袖")), None)
    if not anchor:
        return (match_boss([text for text, *_ in boxes if normalize(text).startswith("BOSS")], bosses),
                match_training([text for text, *_ in boxes if normalize(text).startswith("特训敌人")], groups))

    heading, x0, y0, width, height = anchor
    column = [entry for entry in boxes
              if x0 - max(width, height * 2) <= entry[1] <= x0 + 3 * width
              and entry[2] >= y0 + height / 2]
    names = [normalize(heading).removeprefix("敌方领袖")]
    for i, (text, x, y, _, h) in enumerate(column):
        if y > y0 + 5 * height or normalize(text).startswith("特训敌人"):
            break
        names.append(text)
        for other, nx, ny, _, _ in column[i+1:]:
            if ny > y + 1.8 * h or normalize(other).startswith("特训敌人"):
                break
            if ny > y + .45 * h and abs(nx - x) < 1.5 * h:
                names.append(text + other)
                break
    training_texts = [text for text, *_ in column]
    group_names = {normalize(g["name"]) for g in groups}
    for text, x, y, w, h in column:
        if normalize(text) != "特训敌人":
            continue
        for other, ox, oy, _, oh in column:
            if (normalize(other) in group_names and abs(oy - y) <= max(h, oh) / 2
                    and x + w - h / 2 <= ox <= x + w + 2 * h):
                training_texts.append(text + other)
    return match_boss(names, bosses), match_training(training_texts, groups)


def build_record(screenshot: str, banned_main: list[str], banned_sub: list[str],
                 result: dict, boss: dict | None,
                 groups: list[str], enemies: dict[str, list[str]]) -> dict:
    return {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "screenshot": os.path.basename(screenshot) if screenshot else "",
        "banned_main": list(banned_main),
        "banned_sub": list(banned_sub),
        "banned_operators": [op.name for op in result["banned"]],
        "usable_under_banned": {k: [op.name for op in v]
                                for k, v in result["by_bond"].items()},
        "boss": boss.get("name") if boss else "",
        "boss_id": boss.get("id") if boss else "",
        "training_groups": list(groups),
        "training_enemies": dict(enemies),
    }
