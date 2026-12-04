#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把《卫戍协议·规程》每张地图的「场地」解成二维矩阵，写回 data/maps/*.json。

数据来源
--------
PRTS 的 AKAS 镜像按目录存了关卡 JSON：
    https://torappu.prts.wiki/gamedata/latest/levels/activities/act3autochess/
        level_act3autochess_m01/level_act3autochess_m01_sub_01.json   ← 场地1
        ..._sub_02.json  ← 场地2
        ..._sub_03.json  ← 场地3

关卡 JSON 里：
    mapData.map    二维数组，每格是一个下标
    mapData.tiles  下标对应的地块定义：tileKey / heightType / buildableType / passableMask / blackboard

我们把它翻译成「字符矩阵 + 图例」，并抽出红门、蓝门、特殊地块坐标。

    python build_grids.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
MAPS = os.path.join(DATA, "maps")
CACHE = os.path.join(DATA, "cache", "levels")
BASE = "https://torappu.prts.wiki/gamedata/latest/levels/activities/act3autochess/"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept-Encoding": "gzip, deflate",
}

# 特殊地块（按 tileKey 细分名字，颜色统一走「特殊」色）
SPECIAL_NAME = {
    "tile_mire": "泥沼",
    "tile_infection": "感染地块",
    "tile_speedup": "加速地块",
    "tile_duel_grassland": "草地",
    "tile_telin": "传送入口",
    "tile_telout": "传送出口",
    "tile_smog": "烟雾",
    "tile_deepsea": "深海（水坑）",
}
UI_NAME = {"tile_achand": "手牌区", "tile_acbag": "背包区"}

# 字符 -> (名称, 颜色, 类别, 是否可部署, 高度)
# 颜色按「能不能部署 + 高度」分色系：蓝=可部署地面，橙=可部署高台，浅灰=不可部署地面，黑=障碍
CHAR = {
    "R": ("红门（敌方出生点）", "#E04B3A", "门", "否", "—"),
    "B": ("蓝门（防守目标）", "#1F5FA8", "门", "否", "—"),
    ".": ("可部署地面", "#7FA8D9", "可部署", "是", "地面"),
    "^": ("可部署高台", "#F0A55A", "可部署", "是", "高台"),
    "f": ("围栏（可部署·地面）", "#4A7EBB", "可部署", "是", "地面"),
    "F": ("围栏（可部署·高台）", "#C9803A", "可部署", "是", "高台"),
    "*": ("特殊地块（可部署）", "#45B39D", "特殊", "是", "地面"),
    "i": ("传送入口", "#8E6FC7", "特殊", "否", "地面"),
    "u": ("传送出口", "#8E6FC7", "特殊", "否", "地面"),
    "o": ("地面（不可部署）", "#DFDFDF", "地面", "否", "地面"),
    "#": ("障碍（不可部署高台）", "#333333", "障碍", "否", "高台"),
    "h": ("手牌区", "#FFD98A", "UI", "否", "高台"),
    "g": ("背包区", "#FFB27A", "UI", "否", "高台"),
    " ": ("空", "#101010", "空白", "否", "—"),
}


def classify(t: dict) -> tuple[str, str]:
    """按 tileKey + 属性判定：返回 (字符, 名称)。

    判定优先级：门 > UI > 特殊 key > 按 buildableType/heightType 分四类。
    """
    key = t["tileKey"]
    high = t.get("heightType") == "HIGHLAND"
    buildable = t.get("buildableType", "NONE") != "NONE"

    if key == "tile_start":
        return "R", CHAR["R"][0]
    if key == "tile_end":
        return "B", CHAR["B"][0]
    if key == "tile_acempty":
        return " ", CHAR[" "][0]
    if key in UI_NAME:
        ch = "h" if key == "tile_achand" else "g"
        return ch, CHAR[ch][0]
    if key in ("tile_telin", "tile_telout"):
        ch = "i" if key == "tile_telin" else "u"
        return ch, CHAR[ch][0]
    if buildable:
        if key == "tile_fence_bound":
            return ("F" if high else "f"), f"围栏（可部署·{'高台' if high else '地面'}）"
        if key in SPECIAL_NAME:
            return "*", f"{SPECIAL_NAME[key]}（可部署·{'高台' if high else '地面'}）"
        if high:
            return "^", "可部署高台"
        return ".", "可部署地面"
    # 不可部署
    if high:
        return "#", "障碍（不可部署高台）"
    return "o", "地面（不可部署）"


def level(name: str) -> dict:
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name.replace("/", "__"))
    if os.path.exists(path) and os.path.getsize(path) > 100:
        return json.load(open(path, encoding="utf-8"))
    req = urllib.request.Request(BASE + name, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
    open(path, "wb").write(raw)
    return json.loads(raw.decode("utf-8"))


SPECIAL_KEYS = set(SPECIAL_NAME)


def build_board(j: dict) -> dict:
    md = j["mapData"]
    grid, tiles = md["map"], md["tiles"]
    rows, cols = len(grid), len(grid[0])

    matrix, gates_r, gates_b, specials = [], [], [], []
    stat: dict[str, int] = {}
    for r in range(rows):
        line = []
        for c in range(cols):
            t = tiles[grid[r][c]]
            key = t["tileKey"]
            ch, name = classify(t)
            line.append(ch)
            stat[name] = stat.get(name, 0) + 1
            if key == "tile_start":
                gates_r.append([r, c])
            elif key == "tile_end":
                gates_b.append([r, c])
            bb = [b for b in (t.get("blackboard") or []) if b.get("key") != "previewNotAlloed"]
            if bb or key in SPECIAL_KEYS:
                specials.append({"行": r, "列": c, "地块": name, "tileKey": key,
                                 "参数": bb or None})
        matrix.append("".join(line))

    deployable = sum(n for name, n in stat.items() if name.startswith(("可部署", "围栏", "泥沼",
                                                                         "感染", "加速", "草地")))
    used = sorted({ch for row in matrix for ch in row})
    return {
        "行": rows,
        "列": cols,
        "矩阵": matrix,
        "图例": {ch: {"名称": CHAR[ch][0], "颜色": CHAR[ch][1], "类别": CHAR[ch][2],
                      "可部署": CHAR[ch][3], "高度": CHAR[ch][4]} for ch in used if ch in CHAR},
        "图例键": used,
        "统计": dict(sorted(stat.items(), key=lambda kv: -kv[1])),
        "红门": gates_r,
        "蓝门": gates_b,
        "可部署格数": deployable,
        "特殊地块": specials,
        "地图装置": None,          # 由地图级信息补
    }


def main() -> int:
    if not os.path.isdir(MAPS):
        print("先跑 build_dataset.py 生成 data/maps/", file=sys.stderr)
        return 1

    for fn in sorted(os.listdir(MAPS)):
        if not fn.endswith(".json") or fn == "index.json":
            continue
        path = os.path.join(MAPS, fn)
        m = json.load(open(path, encoding="utf-8"))
        stage = m["stageId"]                       # act3autochess_m01
        boards = []
        for k in (1, 2, 3):
            sub = f"level_act3autochess_{stage.split('_')[-1]}/" \
                  f"level_act3autochess_{stage.split('_')[-1]}_sub_{k:02d}.json"
            try:
                j = level(sub)
            except Exception as e:
                print(f"{stage} 场地{k} 取不到：{e}")
                continue
            b = build_board(j)
            b["场地"] = k
            b["地图装置"] = m.get("地图装置")
            boards.append(b)
        m["场地"] = boards
        json.dump(m, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{stage}: {len(boards)} 个场地 " +
              " ".join(f"{b['行']}x{b['列']}(红{len(b['红门'])}/蓝{len(b['蓝门'])})" for b in boards))

    # 顺手把场地摘要写进地图清单
    idx_path = os.path.join(MAPS, "index.json")
    if os.path.exists(idx_path):
        idx = json.load(open(idx_path, encoding="utf-8"))
        for item in idx["maps"]:
            mp = json.load(open(os.path.join(MAPS, item["stageId"] + ".json"), encoding="utf-8"))
            item["场地摘要"] = [{"场地": b["场地"], "行": b["行"], "列": b["列"],
                                 "红门": len(b["红门"]), "蓝门": len(b["蓝门"])}
                                for b in mp.get("场地", [])]
        json.dump(idx, open(idx_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
