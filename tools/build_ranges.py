#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""给 operators.json 补上「攻击范围」。

数据来源优先级：
1. character_table[charId].phases[-1].rangeId —— 干员的基础攻击范围（最准）
2. skill_table[携带技能].levels[0].rangeId —— 技能覆盖范围（有些技能会改范围）
3. 按职业给个近似（万一都缺）

输出：给每个干员加 "攻击范围": [[dr, dc], ...]（相对自身格，基准朝向=右）与 "范围ID"。
另为已核实的变更射程技能输出战斗范围和估算占空比，供站位复核使用。

    python tools/build_ranges.py
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache")

FALLBACK = {
    "狙击": [[0, 1], [0, 2], [0, 3], [-1, 2], [1, 2]],
    "术师": [[0, 1], [0, 2], [0, 3], [-1, 1], [1, 1]],
    "医疗": [[0, 1], [0, 2], [-1, 1], [1, 1]],
    "辅助": [[0, 1], [0, 2], [-1, 1], [1, 1]],
}


def load(name: str) -> dict:
    with open(os.path.join(CACHE, name), encoding="utf-8") as f:
        return json.load(f)


# Only opt in skills whose rangeId describes the operator's own attack range.
BATTLE_RANGE_SKILLS = {"skchr_ctrail_2"}


def battle_skill_range(op, skills, ranges):
    skill_id = op.get("技能ID")
    if skill_id not in BATTLE_RANGE_SKILLS:
        return {}
    levels = skills[skill_id]["levels"]
    result = {}
    for mode, field in (("base", "基础_技能等级"), ("elite", "精锐_技能等级")):
        skill = levels[op[field] - 1]
        sp = skill["spData"]
        duration = skill["duration"]
        if sp["spType"] != "INCREASE_WITH_TIME" or duration <= 0 or not skill.get("rangeId"):
            continue
        result[mode] = {
            "cells": [[g["row"], g["col"]] for g in ranges[skill["rangeId"]]["grids"]],
            "uptime": duration / (duration + sp["spCost"] / sp["increment"]),
        }
    return result


def main() -> int:
    ops_path = os.path.join(DATA, "operators.json")
    doc = json.load(open(ops_path, encoding="utf-8"))
    chars = load("character_table.json")
    skills = load("skill_table.json")
    ranges = load("range_table.json")

    stat = {"phase": 0, "skill": 0, "fallback": 0}
    for op in doc["operators"]:
        char = chars.get(op.get("formId", op["charId"])) or {}
        rid = "3-3" if op.get("formId") == "char_1037_amiya3" else None
        src = "phase"
        phases = char.get("phases") or []
        if phases and phases[-1].get("rangeId"):
            rid = phases[-1]["rangeId"]
        elif not rid:
            lv = (skills.get(op.get("技能ID")) or {}).get("levels") or []
            if lv and lv[0].get("rangeId"):
                rid = lv[0]["rangeId"]
                src = "skill"
        rng = ranges.get(rid) if rid else None
        if skill_range := battle_skill_range(op, skills, ranges):
            op["战斗技能范围"] = skill_range
        else:
            op.pop("战斗技能范围", None)
        if rng:
            op["攻击范围"] = [[g["row"], g["col"]] for g in rng["grids"]]
            op["范围ID"] = rid
            stat[src] += 1
        else:
            op["攻击范围"] = FALLBACK.get(op.get("职业"), [[0, 1]])
            op["范围ID"] = "fallback"
            stat["fallback"] += 1

    json.dump(doc, open(ops_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    app_ops = os.path.join(ROOT, "assets", "data", "operators.json")
    if os.path.exists(app_ops):
        json.dump(doc, open(app_ops, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print("范围来源:", stat)
    for n in ("阿米娅", "玛恩纳", "黍", "凛御银灰"):
        o = next((x for x in doc["operators"] if x["干员"] == n), None)
        if o:
            print(f"  {n}: {o['范围ID']} {len(o['攻击范围'])} 格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
