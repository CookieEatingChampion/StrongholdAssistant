#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""解析「资源包里已下发但尚未启用」的两张地图：m07 / m08。

当前版本（V3_1_1）的 stageDatasDict 里只有 m01-m06、m09-m12，
但关卡资源里已经有 m07、m08，且各带 3 个场地：

    m07  tile_smog      → 卡西米尔图（雾）
    m08  tile_deepsea   → 水图（水坑）

本脚本把它们按现有 maps/*.json 的结构写出来，并标记 "启用": false，
同时在 index.json 里补两条（不改变原有条目）。

    python tools/build_extra_maps.py

注意：build_dataset.py 会重写 index.json，重跑数据后需要再跑一次本脚本。
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import build_grids as bg  # noqa: E402

DATA = os.path.join(ROOT, "data")
MAPS = os.path.join(DATA, "maps")

EXTRA = {
    "m07": {"编号": "07", "名称": "卡西米尔图", "地貌": "雾（tile_smog）"},
    "m08": {"编号": "08", "名称": "水图", "地貌": "水坑（tile_deepsea）"},
}


def build(stage: str, meta: dict) -> dict:
    fields = []
    for sub in ("01", "02", "03"):
        level = f"level_act3autochess_{stage}/level_act3autochess_{stage}_sub_{sub}.json"
        j = bg.level(level)
        board = bg.build_board(j)
        board["场地"] = int(sub)
        fields.append(board)

    return {
        "stageId": f"act3autochess_{stage}",
        "编号": meta["编号"],
        "名称": meta["名称"],
        "启用": False,
        "关卡": f"Activities/ACT3AUTOCHESS/level_act3autochess_{stage}",
        "权重": None,
        "可用模式": [],
        "可用模式ID": [],
        "场地数": len(fields),
        "场地图片": [],
        "地图装置": [],
        "说明": [
            f"资源包内已有这张图（{meta['地貌']}），但当前版本的 stageDatasDict / stage_table 都没有登记它，",
            "所以属于「已下发、未启用」；等官方上线后把 启用 改成 true 即可。",
        ],
        "场地": fields,
    }


def main() -> int:
    os.makedirs(MAPS, exist_ok=True)
    idx_path = os.path.join(MAPS, "index.json")
    idx = json.load(open(idx_path, encoding="utf-8")) if os.path.exists(idx_path) else {"maps": []}
    by_id = {m["stageId"]: m for m in idx["maps"]}

    for stage, meta in EXTRA.items():
        data = build(stage, meta)
        out = os.path.join(MAPS, f"act3autochess_{stage}.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print(f"写入 {out}")
        for b in data["场地"]:
            print(f"   场地{b['场地']}: {b['行']}x{b['列']} 红门{len(b['红门'])} 蓝门{len(b['蓝门'])}")

        by_id[data["stageId"]] = {
            "stageId": data["stageId"],
            "编号": data["编号"],
            "名称": data["名称"],
            "启用": False,
            "场地数": data["场地数"],
            "可用模式": [],
            "权重": None,
            "装置": [],
            "场地摘要": [{"场地": b["场地"], "行": b["行"], "列": b["列"],
                          "红门": len(b["红门"]), "蓝门": len(b["蓝门"])} for b in data["场地"]],
        }

    # 原有条目补上 启用: true，并按编号排序
    for sid, item in by_id.items():
        item.setdefault("启用", True)
    idx["maps"] = sorted(by_id.values(), key=lambda x: x["编号"])
    idx["count"] = len(idx["maps"])
    with open(idx_path, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)
    print(f"index.json 现在 {idx['count']} 张（其中 2 张未启用）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
