#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成「开局分析」页要用的静态数据 -> data/analysis.json

内容：
- bosses：Boss 名称（来自 autoChessData.bossInfoDict + enemy_handbook_table.json）
- training_groups：战术特训敌人分组（解析 PRTS wiki 原文缓存）

    python tools/build_analysis_data.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

from logger import Logger

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(ROOT, "data", "cache")
DATA = os.path.join(ROOT, "data")
WIKI = os.path.join(CACHE, "wiki_卫戍协议·规程_PRTS盟约记录.txt")
HANDBOOK = os.path.join(CACHE, "enemy_handbook_table.json")
HANDBOOK_URL = "https://torappu.prts.wiki/gamedata/latest/excel/enemy_handbook_table.json"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Referer": "https://prts.wiki/",
}

log = Logger("build_analysis_data")


def ensure_handbook() -> None:
    """敌人中文名表不在 build_dataset 的产物里，缺了就补下。"""
    if os.path.exists(HANDBOOK):
        return
    log.info(f"缺少 {HANDBOOK}，下载中…")
    req = urllib.request.Request(HANDBOOK_URL, headers=HEADERS)
    raw = urllib.request.urlopen(req, timeout=180).read()
    os.makedirs(CACHE, exist_ok=True)
    with open(HANDBOOK, "wb") as f:
        f.write(raw)
    log.info(f"下载完成：{len(raw) / 1024 / 1024:.1f} MB")


def build_bosses() -> list[dict]:
    ensure_handbook()
    activity = json.load(open(os.path.join(CACHE, "activity_table.json"), encoding="utf-8"))
    handbook = json.load(open(HANDBOOK, encoding="utf-8"))["enemyData"]
    bosses = []
    for bid, b in activity["autoChessData"]["bossInfoDict"].items():
        enemy = b.get("enemyId") or b.get("handbookEnemyId") or ""
        name = (handbook.get(b.get("handbookEnemyId") or enemy, {}) or {}).get("name") \
            or (handbook.get(enemy, {}) or {}).get("name") or bid
        bosses.append({
            "id": bid,
            "name": name,
            "enemyId": enemy,
            "sortId": b.get("sortId", 0),
            "weight": b.get("weight", 0),
            "hidden": bool(b.get("isHidingBoss")),
        })
    bosses.sort(key=lambda x: (int(re.search(r"(\d+)", x["id"]).group(1)),
                               x.get("sortId", 0)))
    return bosses


def build_training_groups() -> list[dict]:
    text = open(WIKI, encoding="utf-8").read()
    start = text.find("=== 战术特训敌人 ===")
    if start < 0:
        raise SystemExit("wiki 里找不到「战术特训敌人」段落")
    end = text.find("\n|}", start)
    section = text[start:end if end > 0 else len(text)]

    groups: list[dict] = []
    lines = section.splitlines()
    for i, line in enumerate(lines):
        m = re.search(r"<br>([^<]+)$", line.strip())
        if not m:
            continue
        name = m.group(1).strip()
        if name == "特训敌人":
            continue
        dm = re.search(r"内容=([^}|]+)", line)
        desc = dm.group(1).strip() if dm else ""
        enemies = []
        if i + 1 < len(lines):
            enemies = re.findall(r"\{\{敌人头像\|([^|}]+)", lines[i + 1])
        groups.append({"name": name, "desc": desc, "enemies": enemies})

    if not groups:
        raise SystemExit("没有解析出特训分组")
    return groups


def main() -> int:
    log.step("生成开局分析数据")
    bosses = build_bosses()
    groups = build_training_groups()
    payload = {
        "bosses": bosses,
        "training_groups": groups,
    }
    os.makedirs(DATA, exist_ok=True)
    out = os.path.join(DATA, "analysis.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    log.info(f"Boss {len(bosses)} 个：{', '.join(b['name'] for b in bosses)}")
    log.info(f"特训分组 {len(groups)} 个：" +
             "、".join(f"{g['name']}({len(g['enemies'])})" for g in groups))
    log.info(f"写出 -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
