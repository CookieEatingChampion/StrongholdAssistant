#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""交叉校验：把 data/operators.csv 和社区工具（bantool）的 CSV 对一遍。

依赖 raw/bantool/Arknights_weishu_bantool-main/卫戍协议_干员数据库.csv
（来自 https://github.com/cccgshovel/Arknights_weishu_bantool ，已放在 raw/ 下）。

    python check_reference.py

期望：两边都是 143 人且名字集合相同；只有极少数卡因「主盟约排序」不同被判为不一致。
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MINE = os.path.join(ROOT, "data", "operators.csv")
REF = os.path.join(ROOT, "raw", "bantool", "Arknights_weishu_bantool-main", "卫戍协议_干员数据库.csv")


def _locked(path: str) -> bool:
    try:
        open(path, "a").close()
        return False
    except OSError:
        return True


def main() -> int:
    mine = MINE
    if not os.path.exists(mine) or _locked(mine):
        alt = MINE.replace(".csv", ".new.csv")
        if os.path.exists(alt):
            print(f"→ {MINE} 被占用，改用 {alt}")
            mine = alt
    rows = list(csv.DictReader(open(mine, encoding="utf-8-sig")))
    ref = list(csv.DictReader(open(REF, encoding="utf-8-sig")))
    print(f"本项目 {len(rows)} 行 / 参照 {len(ref)} 行")
    print("缺技能:", [r["干员"] for r in rows if not r["携带技能"]])

    rmap = {r["干员"]: r for r in ref}
    mine = {r["干员"]: r for r in rows}
    print("只在参照里:", sorted(set(rmap) - set(mine)))
    print("只在本项目里:", sorted(set(mine) - set(rmap)))

    diff = []
    for n, r in rmap.items():
        m = mine.get(n)
        if not m:
            continue
        a = (r["阶数"], " / ".join(x.strip() for x in r["盟约"].split("/") if x.strip()))
        b = (m["阶数"], " / ".join([x for x in [m["主盟约"], m["副盟约"]] if x]))
        if a != b:
            diff.append((n, a, b))
    print(f"阶数/盟约不一致: {len(diff)} 条")
    for d in diff:
        print("  ", d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
