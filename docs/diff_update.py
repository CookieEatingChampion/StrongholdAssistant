# -*- coding: utf-8 -*-
"""对比 2026-11-18 快照 与 2026-12-02 更新后的数据，输出差异清单。"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SNAP = os.path.join(ROOT, "_snap_20261118")
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "docs", "更新对比_20261202.md")

lines: list[str] = []


def say(s=""):
    lines.append(s)
    print(s)


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    old_ops = load(os.path.join(SNAP, "operators.json"))
    new_ops = load(os.path.join(DATA, "operators.json"))
    say(f"## 赛季\n- 旧：{old_ops['season']}（{old_ops['count']} 名干员）")
    say(f"- 新：{new_ops['season']}（{new_ops['count']} 名干员）\n")

    om = {o["干员"]: o for o in old_ops["operators"]}
    nm = {o["干员"]: o for o in new_ops["operators"]}

    say("## 干员")
    added = [n for n in nm if n not in om]
    removed = [n for n in om if n not in nm]
    say(f"- 新增 {len(added)}：{'、'.join(added) if added else '无'}")
    say(f"- 移除 {len(removed)}：{'、'.join(removed) if removed else '无'}")

    fields = [("阶数", "阶数"), ("主盟约", "主盟约"), ("副盟约", "副盟约"),
              ("携带技能", "携带技能"), ("携带技能序号", "携带技能序号"),
              ("特质类型", "特质类型"), ("特质（基础）", "特质（基础）"),
              ("特质（精锐）", "特质（精锐）"), ("价格", "价格"), ("职业", "职业")]
    changes = []
    for n in nm:
        if n not in om:
            continue
        a, b = om[n], nm[n]
        diffs = []
        for label, key in fields:
            va, vb = a.get(key), b.get(key)
            if va != vb:
                diffs.append((label, va, vb))
        if diffs:
            changes.append((n, b["阶数"], diffs))
    say(f"- 属性变化 {len(changes)} 人：")
    for n, tier, diffs in changes:
        parts = []
        for label, va, vb in diffs:
            if label in ("特质（基础）", "特质（精锐）"):
                parts.append(f"{label}：「{str(va)[:26]}…」→「{str(vb)[:26]}…」")
            else:
                parts.append(f"{label}：{va} → {vb}")
        say(f"  - {n}（{tier}阶）：" + "；".join(parts))

    # ---- 盟约
    old_b = load(os.path.join(SNAP, "bonds.json"))
    new_b = load(os.path.join(DATA, "bonds.json"))
    say("\n## 盟约")
    say(f"- 数量：{len(old_b)} → {len(new_b)}")
    for k in new_b:
        if k not in old_b:
            say(f"  - 新增盟约：{new_b[k]['盟约']}")
    for k in old_b:
        if k not in new_b:
            say(f"  - 移除盟约：{old_b[k]['盟约']}")
    bchg = 0
    for k in new_b:
        if k not in old_b:
            continue
        a, b = old_b[k], new_b[k]
        if a.get("激活人数") != b.get("激活人数"):
            say(f"  - {b['盟约']} 激活人数：{a.get('激活人数')} → {b.get('激活人数')}")
            bchg += 1
        if (a.get("效果") or "") != (b.get("效果") or ""):
            say(f"  - {b['盟约']} 效果文本有变化")
            bchg += 1
        if a.get("干员数") != b.get("干员数"):
            say(f"  - {b['盟约']} 干员数：{a.get('干员数')} → {b.get('干员数')}")
            bchg += 1
    if not bchg:
        say("  - 其余盟约定义无变化")

    # ---- 地图
    say("\n## 地图 / 场地矩阵")
    for fn in sorted(os.listdir(os.path.join(DATA, "maps"))):
        if fn == "index.json":
            continue
        new_m = load(os.path.join(DATA, "maps", fn))
        op = os.path.join(SNAP, "maps", fn)
        if not os.path.exists(op):
            say(f"  - 新增地图 {new_m.get('名称')}（{fn}）")
            continue
        old_m = load(op)
        name = new_m.get("名称")
        fdiffs = []
        for b_new in new_m.get("场地", []):
            k = b_new["场地"]
            b_old = next((x for x in old_m.get("场地", []) if x["场地"] == k), None)
            if not b_old:
                fdiffs.append(f"场地{k} 新增")
                continue
            if b_old["矩阵"] != b_new["矩阵"]:
                cells = sum(1 for r1, r2 in zip(b_old["矩阵"], b_new["矩阵"])
                            for c1, c2 in zip(r1, r2) if c1 != c2)
                fdiffs.append(f"场地{k} 矩阵有变化（{cells} 格）")
            if len(b_old.get("红门", [])) != len(b_new.get("红门", [])) or \
               len(b_old.get("蓝门", [])) != len(b_new.get("蓝门", [])):
                fdiffs.append(f"场地{k} 门数 {len(b_old.get('红门', []))}/{len(b_old.get('蓝门', []))}"
                              f"→{len(b_new.get('红门', []))}/{len(b_new.get('蓝门', []))}")
        dev_old = [d.get("名称") for d in old_m.get("地图装置", [])]
        dev_new = [d.get("名称") for d in new_m.get("地图装置", [])]
        if dev_old != dev_new:
            fdiffs.append(f"地图装置 {dev_old} → {dev_new}")
        if fdiffs:
            say(f"  - {name}（{fn}）：" + "；".join(fdiffs))
    say("  - 其余地图的场地矩阵与装置无变化")

    # ---- 装备
    old_e = load(os.path.join(SNAP, "equipment.json"))
    new_e = load(os.path.join(DATA, "equipment.json"))
    say("\n## 装备")
    oe = {i["name"]: i for i in old_e["items"]}
    ne = {i["name"]: i for i in new_e["items"]}
    say(f"- 数量：{len(oe)} → {len(ne)}")
    added_e = [n for n in ne if n not in oe]
    removed_e = [n for n in oe if n not in ne]
    if added_e:
        say(f"  - 新增：{'、'.join(added_e)}")
    if removed_e:
        say(f"  - 移除：{'、'.join(removed_e)}")
    echg = []
    for n in ne:
        if n not in oe:
            continue
        a, b = oe[n], ne[n]
        d = []
        if a.get("tier") != b.get("tier"):
            d.append(f"等级 {a.get('tier')}→{b.get('tier')}")
        if a.get("effect") != b.get("effect"):
            d.append(f"效果「{a.get('effect')}」→「{b.get('effect')}」")
        if a.get("upgraded") != b.get("upgraded"):
            d.append("精锐效果变化")
        if a.get("price") != b.get("price"):
            d.append(f"价格 {a.get('price')}→{b.get('price')}")
        if d:
            echg.append((n, d))
    if echg:
        for n, d in echg:
            say(f"  - {n}：" + "；".join(d))
    else:
        say("  - 装备内容无变化")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# 卫戍协议数据更新对比（2026-11-18 → 2026-12-02）\n\n")
        f.write("\n".join(lines) + "\n")
    print("\nsaved", OUT)


if __name__ == "__main__":
    main()
