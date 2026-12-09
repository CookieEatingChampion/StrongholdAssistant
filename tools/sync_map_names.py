#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把地图名称从 index.json 同步到各个地图 JSON（以及另一份 index.json）。

场景：手动改了 assets/data/maps/index.json 里的「名称」，但界面读的是每张地图自己的
maps/<stageId>.json 的 名称 字段，所以需要同步一次。

    python tools/sync_map_names.py                 # 以 assets/data 的 index.json 为准，双向同步
    python tools/sync_map_names.py --from data     # 也可以指定以 data/ 那份为准

做的事：
1. 读来源 index.json 的 stageId → 名称
2. 写回 data/maps/*.json 与 assets/data/maps/*.json 的 名称 字段
3. 两份 index.json 的 名称 也一起对齐
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

DIRS = {
    "data": os.path.join(ROOT, "data", "maps"),
    "runtime": os.path.join(ROOT, "assets", "data", "maps"),
}


def load_names(src_dir: str) -> dict[str, str]:
    idx = json.load(open(os.path.join(src_dir, "index.json"), encoding="utf-8"))
    return {m["stageId"]: m["名称"] for m in idx["maps"]}


def apply(map_dir: str, names: dict[str, str]) -> list[tuple[str, str, str]]:
    changed = []
    for fn in sorted(os.listdir(map_dir)):
        if not fn.endswith(".json") or fn == "index.json":
            continue
        path = os.path.join(map_dir, fn)
        m = json.load(open(path, encoding="utf-8"))
        wanted = names.get(m.get("stageId"))
        if wanted and m.get("名称") != wanted:
            changed.append((m["stageId"], m.get("名称"), wanted))
            m["名称"] = wanted
            json.dump(m, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    idx_path = os.path.join(map_dir, "index.json")
    if os.path.exists(idx_path):
        idx = json.load(open(idx_path, encoding="utf-8"))
        touched = False
        for item in idx.get("maps", []):
            wanted = names.get(item["stageId"])
            if wanted and item.get("名称") != wanted:
                item["名称"] = wanted
                touched = True
        if touched:
            json.dump(idx, open(idx_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", default="runtime", choices=list(DIRS),
                    help="以哪一份 index.json 为准（默认 runtime）")
    a = ap.parse_args()

    names = load_names(DIRS[a.src])
    print(f"来源：{DIRS[a.src]}\\index.json（{len(names)} 张图）")
    for key, d in DIRS.items():
        changed = apply(d, names)
        print(f"{key:4s} 更新 {len(changed)} 个文件")
        for sid, old, new in changed:
            print(f"   {sid}: {old} -> {new}")
    print("完成。界面读取的是 maps/<stageId>.json 的 名称，已一并写入。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
