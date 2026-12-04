#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 data/ 里的「运行时文件」同步到 app/data/ 和 app/assets/ref/。

app/ 是自包含的：运行和打包只依赖 app/data + app/assets，
外层 data/ 里还有 cache / preview 这些开发产物，不会进包。

只同步「场地1」的场地图截图（应用里已固定只使用场地1）。

用法（每次重跑 build_dataset / build_grids / build_equipment / fetch_refs 之后执行）：

    python tools/sync_app_data.py
"""
from __future__ import annotations

import os
import shutil
import sys

from logger import Logger

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "data")
DST = os.path.join(ROOT, "app", "data")
REF_SRC = os.path.join(SRC, "ref")
REF_DST = os.path.join(ROOT, "app", "assets", "ref")

FILES = ("operators.json", "bonds.json", "equipment.json", "analysis.json")
log = Logger("sync_app_data")


def main() -> int:
    log.step("同步运行时数据")
    os.makedirs(os.path.join(DST, "maps"), exist_ok=True)
    n = 0
    for f in FILES:
        s = os.path.join(SRC, f)
        if not os.path.exists(s):
            log.warning(f"跳过（不存在）：{f}")
            continue
        shutil.copy2(s, os.path.join(DST, f))
        n += 1
    maps_src = os.path.join(SRC, "maps")
    for f in sorted(os.listdir(maps_src)):
        if f.endswith(".json"):
            shutil.copy2(os.path.join(maps_src, f), os.path.join(DST, "maps", f))
            n += 1
    # 场地图截图：「查看游戏内地图」悬浮预览用，只带场地1
    if os.path.isdir(REF_SRC):
        os.makedirs(REF_DST, exist_ok=True)
        for f in sorted(os.listdir(REF_SRC)):
            if f.lower().endswith("_场地1.png"):
                shutil.copy2(os.path.join(REF_SRC, f), os.path.join(REF_DST, f))
                n += 1
    log.info(f"同步 {n} 个文件 -> {DST}")
    log.info(f"场地图截图（场地1）-> {REF_DST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
