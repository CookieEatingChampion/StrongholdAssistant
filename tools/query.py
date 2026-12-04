#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""卫戍协议·规程 卡池查询（规则部分，给助手做后端用）

用法：
    python query.py                              # 全卡池，按阶数列出
    python query.py --ban-main 炎 维多利亚 --ban-sub 精准 迅捷
    python query.py --main 阿戈尔                # 只看某主盟约
    python query.py --name 银灰 --cov            # 查名字，并打印所属盟约效果（悬停用）
    python query.py --tier Ⅵ --json              # 输出 JSON
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data", "operators.json")
ORDER = ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ"]


def load() -> list[dict]:
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)["operators"]


def available(op: dict, ban_main: set[str], ban_sub: set[str]) -> bool:
    """主盟约只要有一个没被禁就能出；没有主盟约的才看副盟约。"""
    if op["主盟约"]:
        return any(m not in ban_main for m in op["主盟约"])
    return any(s not in ban_sub for s in op["副盟约"]) if op["副盟约"] else True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ban-main", nargs="*", default=[], help="本局禁用主盟约")
    ap.add_argument("--ban-sub", nargs="*", default=[], help="本局禁用副盟约")
    ap.add_argument("--main", help="只看某主盟约")
    ap.add_argument("--name", help="干员名模糊匹配")
    ap.add_argument("--tier", help="只看某阶（Ⅰ~Ⅵ）")
    ap.add_argument("--cov", action="store_true", help="同时打印所属盟约效果（悬停文案）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args()

    ops = load()
    ban_main, ban_sub = set(a.ban_main), set(a.ban_sub)
    pool = [o for o in ops if available(o, ban_main, ban_sub)]
    if a.main:
        pool = [o for o in pool if a.main in o["主盟约"]]
    if a.name:
        pool = [o for o in pool if a.name in o["干员"]]
    if a.tier:
        pool = [o for o in pool if o["阶数"] == a.tier]

    if a.json:
        print(json.dumps(pool, ensure_ascii=False, indent=1))
        return 0

    tail = ""
    if ban_main or ban_sub:
        tail = f"（禁主 {'/'.join(sorted(ban_main))}；禁副 {'/'.join(sorted(ban_sub))}）"
    print(f"可用 {len(pool)} 张{tail or '（全卡池）'}")

    for t in ORDER:
        group = [o for o in pool if o["阶数"] == t]
        if not group:
            continue
        print(f"\n== {t} ==")
        for o in group:
            bonds = "/".join(o["主盟约"] + o["副盟约"])
            print(f"  {o['干员']:6s} {o['职业']:3s} [{bonds}]".ljust(34)
                  + f" 技能{o['携带技能序号']}：{o['携带技能']}"
                  + ("  ★持续叠加" if o["特质类型"] == "持续叠加" else ""))
            if a.cov:
                print(f"     特质：{o['特质（基础）']}")
                for d in o["盟约明细"]:
                    print(f"     [{d['类别']}·{d['激活人数']}人] {d['盟约']}："
                          + d["效果"].replace("\n", " / "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
