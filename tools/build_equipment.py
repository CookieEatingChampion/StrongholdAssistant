#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 garrison-tool 的装备数据（equipment-data.js）转成 data/equipment.json。

来源：https://wakingseasons.github.io/garrison-tool/equipment-data.js
字段：name / tier(装备等级) / price / effect / upgraded / grantAlliance(转职盟约)，
另有 recipes（两件合成）。

    python build_equipment.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache", "equipment-data.js")
URL = "https://wakingseasons.github.io/garrison-tool/equipment-data.js"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"}


def source() -> str:
    if os.path.exists(CACHE):
        return open(CACHE, encoding="utf-8").read()
    req = urllib.request.Request(URL, headers=HDR)
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read().decode("utf-8", "replace")
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    open(CACHE, "w", encoding="utf-8").write(text)
    return text


def grab(text: str, name: str) -> list:
    m = re.search(r"const " + name + r" = (\[.*?\n  \]);", text, re.S)
    if not m:
        m = re.search(r"const " + name + r" = (\[.*?\]);", text, re.S)
    if not m:
        raise SystemExit(f"找不到 {name}")
    return json.loads(m.group(1))


def main() -> int:
    text = source()
    items = grab(text, "items")
    recipes = grab(text, "recipes")
    for it in items:
        it.setdefault("grantAlliance", None)
    items.sort(key=lambda x: (x["tier"], x["name"]))
    out = {
        "source": URL,
        "tiers": sorted({i["tier"] for i in items}),
        "items": items,
        "recipes": recipes,
    }
    path = os.path.join(DATA, "equipment.json")
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    from collections import Counter
    print(f"装备 {len(items)} 件，等级分布 {dict(Counter(i['tier'] for i in items))}，合成 {len(recipes)} 条 -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
