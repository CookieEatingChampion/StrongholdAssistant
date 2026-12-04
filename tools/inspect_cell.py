#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""查某一格到底是什么：把 tileKey、属性、判定结果一次打印出来。

    python inspect_cell.py m03 1 2 5     # 战场03 场地1 第2行 第5列
    python inspect_cell.py m03 1          # 整张场地1 的 tileKey 表

用来核对「这格到底是围栏还是障碍」这种争议格。
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(ROOT, "data", "cache", "levels")


def load(stage: str, field: int) -> dict:
    m = stage.replace("act3autochess_", "")
    path = os.path.join(CACHE, f"level_act3autochess_{m}__level_act3autochess_{m}_sub_{field:02d}.json")
    return json.load(open(path, encoding="utf-8"))


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    stage, field = sys.argv[1], int(sys.argv[2])
    j = load(stage, field)
    md = j["mapData"]
    grid, tiles = md["map"], md["tiles"]

    if len(sys.argv) >= 5:
        r, c = int(sys.argv[3]), int(sys.argv[4])
        t = tiles[grid[r][c]]
        print(f"{stage} 场地{field} ({r},{c})")
        print(json.dumps(t, ensure_ascii=False, indent=1))
        return 0

    print(f"{stage} 场地{field}  {len(grid)}×{len(grid[0])}")
    for r, row in enumerate(grid):
        cells = []
        for c in row:
            t = tiles[c]
            cells.append(f'{t["tileKey"].replace("tile_", ""):9s}')
        print(f"r{r}: " + " ".join(cells))
    return 0


if __name__ == "__main__":
    sys.exit(main())
