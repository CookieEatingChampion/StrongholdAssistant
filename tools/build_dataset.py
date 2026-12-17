#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""卫戍协议·规程 基础数据抓取（干员表 + 盟约表 + 地图）

数据源
------
1) PRTS 的解包镜像 torappu.prts.wiki（免登录，纯 JSON）
     excel/activity_table.json   -> activity.AUTOCHESS.act3autochess.V3_1
         bondInfoDict  charShopChessDatas  charChessDataDict  garrisonDataDict
         stageDatasDict  battleDataDict  modeDataDict  shopCharChessInfoData
     excel/character_table.json  干员名/职业/技能列表
     excel/skill_table.json      技能中文名与描述
     excel/stage_table.json      关卡元数据
2) PRTS Wiki API（api.php?action=parse&prop=wikitext）
     卫戍协议·规程/PRTS盟约记录   -> 盟约效果的「人话版」，数值已代入（用于悬停展示）
     卫戍协议·规程/战场一览       -> 每张地图的场地图、地图装置、出现模式说明

产物
----
  data/operators.csv          干员表格（含盟约效果列，可直接给前端做悬停）
  data/operators.json         同一张表的 JSON 版（含结构化的「盟约明细」）
  data/bonds.json             26 个盟约：类别 / 激活人数 / 数值效果 / 成员
  data/maps/index.json        地图清单
  data/maps/<stageId>.json    一张地图一个文件

注：charShopChessDatas 里 12 张 chessType=DIY 的「自选干员」卡（Ⅴ/Ⅵ 阶各 6 个）
    没有任何特质与盟约（bondIds 为空、garrisonIds 为 null），不进入干员表。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache")

GAMEDATA = "https://torappu.prts.wiki/gamedata/latest/excel/"
WIKI_API = "https://prts.wiki/api.php?"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Encoding": "gzip, deflate",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://prts.wiki/",
}

TROOP = {
    "WARRIOR": "近卫", "SNIPER": "狙击", "TANK": "重装", "MEDIC": "医疗",
    "SUPPORT": "辅助", "CASTER": "术师", "SPECIAL": "特种", "PIONEER": "先锋",
}
ROMAN = ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ"]


# ------------------------------------------------------------------------- 网络
def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=180) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
    return raw


def gamedata(name: str) -> dict:
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if os.path.exists(path) and os.path.getsize(path) > 1024:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    raw = _get(GAMEDATA + name)
    with open(path, "wb") as f:
        f.write(raw)
    return json.loads(raw.decode("utf-8"))


def wiki_wikitext(page: str) -> str:
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, "wiki_" + re.sub(r"[\\/:*?<>|]", "_", page) + ".txt")
    if os.path.exists(path) and os.path.getsize(path) > 100:
        return open(path, encoding="utf-8").read()
    url = WIKI_API + urllib.parse.urlencode({"action": "parse", "page": page,
                                             "prop": "wikitext", "format": "json"})
    data = json.loads(_get(url).decode("utf-8"))
    text = data["parse"]["wikitext"]["*"]
    open(path, "w", encoding="utf-8").write(text)
    return text


def write_text(path: str, text: str, bom: bool = False, newline: str = "") -> str:
    """写文件；如果目标被 Excel 之类占用，就写到 xxx.new 并提示。"""
    enc = "utf-8-sig" if bom else "utf-8"
    try:
        with open(path, "w", encoding=enc, newline=newline) as f:
            f.write(text)
        return path
    except PermissionError:
        alt = os.path.splitext(path)[0] + ".new" + os.path.splitext(path)[1]
        with open(alt, "w", encoding=enc, newline=newline) as f:
            f.write(text)
        print(f"⚠ {os.path.basename(path)} 被占用（Excel 开着？），已写到 {os.path.basename(alt)}")
        return alt


# --------------------------------------------------------------------- 文本处理
TEMPLATE = re.compile(r"\{\{([^{}]*)\}\}")


def _split_template(inner: str) -> list[str]:
    """按顶层的 | 切分模板参数（不切坏 {{color|#fff|x}} 里的 |）。"""
    parts, buf, depth = [], [], 0
    for ch in inner:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "|" and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def render(text: str) -> str:
    """把 {{color|#0098DC|x}} / {{术语|id|名}} 之类渲染成纯文本。"""
    for _ in range(20):
        new = TEMPLATE.sub(lambda m: _split_template(m.group(1))[-1]
                           if "=" not in _split_template(m.group(1))[0] else "", text)
        if new == text:
            break
        text = new
    text = text.replace("<br>", "\n").replace("'''", "")
    text = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    return text.strip()


def strip_tags(s: str) -> str:
    """去掉 <@ba.vup>…</> 这类表现层标签，并把 <战斗中> 换成「战斗中」。"""
    out, depth, i = [], 0, 0
    while i < len(s):
        if s.startswith("<@", i):
            depth += 1
            i = s.find(">", i) + 1
            continue
        if s.startswith("</>", i) and depth:
            depth -= 1
            i += 3
            continue
        out.append(s[i])
        i += 1
    return re.sub(r"<([^<>\n]{1,12})>", r"「\1」", "".join(out))


def parse_covenant_effects(wt: str) -> dict[str, dict]:
    """从《PRTS盟约记录》里抠出每个盟约的激活人数与数值效果。"""
    wt = re.sub(r"<!--.*?-->", "", wt, flags=re.S)
    out = {}
    for m in re.finditer(r"\{\{卫戍协议/盟约", wt):
        start = m.start()
        depth, i = 0, start
        while i < len(wt):
            if wt.startswith("{{", i):
                depth += 1
                i += 2
                continue
            if wt.startswith("}}", i):
                depth -= 1
                i += 2
                if depth == 0:
                    break
                continue
            i += 1
        inner = wt[start + 2:i - 2]
        params = {}
        for p in _split_template(inner):
            if "=" in p:
                k, _, v = p.partition("=")
                params[k.strip()] = v
        name = params.get("盟约", "").strip()
        if not name:
            continue
        effect = render(params.get("效果", ""))
        effect = re.sub(r"<([^<>\n]{1,30})>", r"「\1」", effect)   # <在场6名…> -> 「在场6名…」
        out[name] = {
            "人数": int(params["人数"]) if params.get("人数", "").strip().isdigit() else None,
            "效果": effect,
        }
    return out


def trait_fields(records: list[dict], bonds: dict) -> tuple[str, dict]:
    """保留静态特质说明，以及无法仅凭描述确定的叠层参数。"""
    if not records:
        return "", {}
    effect = records[0]
    kind = effect.get("effectType")
    params = {item["key"]: item["valueStr"] if item.get("valueStr") is not None
              else item["value"] for item in effect.get("blackboard") or []}
    text = strip_tags(effect.get("garrisonDesc") or "")
    # 括号内的本局计数由游戏实时填写，导出静态文案时省略。
    text = re.sub(r"[（(]已[^()（）]*\{showtag_value_\d+\}[^()（）]*[）)]", "", text)
    if kind in ("SERVER_ADD_BOND_UPGRADE_LAYER", "SERVER_GAIN_FREE_REFRESH_UPGRADE_COUNT"):
        text = text.replace("{showtag_value_1}", str(int(params["count"])))
        text = text.replace("（", "（初始值；", 1)
    text = re.sub(r"\{showtag_value_\d+\}", "随本局变化", text)

    rules = {}
    if kind == "SERVER_ADD_BOND_BOARD_SELL_PRICE":
        rules["board_sale"] = {"multiplier": int(params["multi"]), "limit": int(params["max"])}
    if kind == "SERVER_ADD_BOND" and "已激活的附加盟约" in text:
        rules["sub_bonds"] = [bonds[key]["盟约"] for key in params["bond"].split(",") if key in bonds]
    return text, rules


# ------------------------------------------------------------------------- 构建
def build_covenants(season: dict, wiki_effects: dict) -> tuple[dict, set]:
    bonds = season["bondInfoDict"]
    core = {bid for bid, b in bonds.items() if 1 <= b.get("identifier", 99) <= 10}
    out = {}
    for bid, b in bonds.items():
        name = b["name"]
        w = wiki_effects.get(name, {})
        members = [c for c in b.get("chessIdList", []) if c.endswith("_a")]
        out[bid] = {
            "盟约": name,
            "类别": "主盟约" if bid in core else "副盟约",
            "激活人数": b.get("activeCount"),
            "效果": w.get("效果") or strip_tags(b.get("desc") or ""),
            "说明": bool(w.get("效果")),
            "干员数": len(members),
            "干员": [season["charShopChessDatas"][c]["charId"] for c in members
                     if season["charShopChessDatas"].get(c, {}).get("charId")],
        }
    return out, core


def build_operators(season, chars, skills, bonds, core) -> list[dict]:
    rows = []
    for chess_id, entry in sorted(season["charShopChessDatas"].items()):
        if entry.get("chessType") == "DIY":      # 自选干员卡：无特质、无盟约，直接舍去
            continue
        info = season["charChessDataDict"].get(chess_id) or {}
        char = chars.get(entry.get("charId"))
        if not char:
            continue

        # 保留商店 charId 作为阵容和偏好的稳定键。医疗阿米娅不在常规干员表中。
        form = {}
        if entry["charId"] == "char_002_amiya" and entry.get("defaultUniEquipId") == "uniequip_002_amiya3":
            form = {"formId": "char_1037_amiya3"}
            char = {**char, "profession": "MEDIC",
                    "skills": [{"skillId": "skchr_amiya3_1"}, {"skillId": "skchr_amiya3_2"}]}

        bond_ids = info.get("bondIds") or []
        detail = [{
            "盟约": bonds[b]["盟约"],
            "类别": bonds[b]["类别"],
            "激活人数": bonds[b]["激活人数"],
            "效果": bonds[b]["效果"],
        } for b in bond_ids]

        idx = entry.get("defaultSkillIndex") or 0
        sk_id = sk_name = sk_desc = None
        if 0 <= idx < len(char.get("skills") or []):
            sk_id = char["skills"][idx]["skillId"]
            lv = (skills.get(sk_id) or {}).get("levels") or [{}]
            sk_name = lv[0].get("name")
            sk_desc = strip_tags(lv[0].get("description") or "")

        g = season["garrisonDataDict"]
        base_g = (info.get("garrisonIds") or [None])[0]
        gold = season["charChessDataDict"].get(entry.get("goldenChessId") or "") or {}
        base_trait, base_rules = trait_fields([g[k] for k in info.get("garrisonIds") or [] if k in g], bonds)
        elite_trait, elite_rules = trait_fields([g[k] for k in gold.get("garrisonIds") or [] if k in g], bonds)
        st = info.get("status") or {}
        gst = gold.get("status") or {}

        rows.append({
            "chessId": chess_id,
            "charId": entry["charId"],
            **form,
            "干员": char["name"],
            "英文名": char.get("appellation"),
            "职业": TROOP.get(char.get("profession"), char.get("profession")),
            "星级": int(str(char.get("rarity", "TIER_1")).replace("TIER_", "")),
            "阶数": ROMAN[entry["chessLevel"] - 1],
            "阶": entry["chessLevel"],
            "主盟约": [bonds[b]["盟约"] for b in bond_ids if b in core],
            "副盟约": [bonds[b]["盟约"] for b in bond_ids if b not in core],
            "盟约明细": detail,
            "携带技能序号": idx + 1,
            "携带技能": sk_name,
            "技能ID": sk_id,
            "技能描述": sk_desc,
            "技能数": len(char.get("skills") or []),
            "特质类型": (g.get(base_g) or {}).get("eventTypeDesc"),
            "特质（基础）": base_trait,
            "特质（精锐）": elite_trait,
            **({"特质规则（基础）": base_rules} if base_rules else {}),
            **({"特质规则（精锐）": elite_rules} if elite_rules else {}),
            "模组": entry.get("defaultUniEquipId"),
            "价格": ((season["shopCharChessInfoData"].get(str(entry["chessLevel"])) or [{}])[0]
                     or {}).get("purchasePrice"),
            "基础_等级": st.get("charLevel"),
            "基础_技能等级": st.get("skillLevel"),
            "基础_模组等级": st.get("equipLevel"),
            "精锐_等级": gst.get("charLevel"),
            "精锐_技能等级": gst.get("skillLevel"),
            "精锐_模组等级": gst.get("equipLevel"),
            "隐藏": entry.get("isHidden", False),
        })
    return rows


def build_maps(season, stages, wiki_wt) -> dict[str, dict]:
    """一张地图一个 JSON：可用模式、场地图、地图装置、说明。

    说明：地图的格子/敌人波次在关卡资源（level_act3autochess_*）里，不在 activity_table；
    这里给的是解包元数据 + PRTS 战场一览的可读信息（场地图、装置、出现模式）。
    """
    modes = {k: v.get("name") for k, v in season["modeDataDict"].items()}

    # 解析战场一览：按 ==#NN== 分节
    sections: dict[str, str] = {}
    parts = re.split(r"^==(?!=)([^=].*?)==$", wiki_wt, flags=re.M)
    for i in range(1, len(parts), 2):
        sections[parts[i].strip()] = parts[i + 1]

    maps = {}
    for stage_id, sd in season["stageDatasDict"].items():
        num = re.search(r"_m(\d+)$", stage_id).group(1)
        body = sections.get("#" + num, "")

        notes = [render(x) for x in re.findall(r"^\* (.*)$", body, re.M)]
        notes = [n for n in notes if n and not n.startswith("地图装置")]

        devices = []
        for tmpl in re.findall(r"\{\{关卡装置(.*?)\}\}", body, re.S):
            kv = {}
            for p in _split_template("x" + tmpl)[1:]:
                if "=" in p:
                    k, _, v = p.partition("=")
                    kv[k.strip()] = render(v)
            devices.append({
                "名称": kv.get("装置名称"),
                "等级": kv.get("装置等级"),
                "技能": kv.get("装置技能"),
                "技能等级": kv.get("技能等级"),
                "备注": kv.get("备注"),
            })
        for name in re.findall(r"地图装置：\[\[([^\]|]+)", body):
            if all(d["名称"] != name for d in devices):
                devices.append({"名称": name, "等级": None, "技能": None,
                                "技能等级": None, "备注": None})

        files = re.findall(r"文件:([^|\]]*?地图\.png)", body)
        images = ["https://prts.wiki/w/Special:FilePath/" + urllib.parse.quote(f)
                  for f in dict.fromkeys(files)]

        maps[stage_id] = {
            "stageId": stage_id,
            "编号": num,
            "名称": f"战场{num}",
            "关卡": (stages.get(stage_id) or {}).get("levelId"),
            "权重": sd.get("weight"),
            "可用模式": [modes.get(m, m) for m in sd.get("mode", [])],
            "可用模式ID": sd.get("mode", []),
            "场地数": len(images),
            "场地图片": images,
            "地图装置": devices,
            "说明": notes,
        }
    return maps


def main() -> int:
    os.makedirs(DATA, exist_ok=True)
    chars = gamedata("character_table.json")
    skills = gamedata("skill_table.json")
    act = gamedata("activity_table.json")
    stages = gamedata("stage_table.json")["stages"]

    ac = act["activity"]["AUTOCHESS"]
    season_key = sorted(ac)[-1]
    version = sorted(ac[season_key])[-1]
    season = ac[season_key][version]

    wiki_effects = parse_covenant_effects(wiki_wikitext("卫戍协议·规程/PRTS盟约记录/盟约报告"))
    map_wt = wiki_wikitext("卫戍协议·规程/战场一览")

    bonds, core = build_covenants(season, wiki_effects)
    rows = build_operators(season, chars, skills, bonds, core)
    maps = build_maps(season, stages, map_wt)

    # 保留手动改过的地图名（以 data/maps/index.json 为准）
    idx_path = os.path.join(DATA, "maps", "index.json")
    if os.path.exists(idx_path):
        try:
            for item in json.load(open(idx_path, encoding="utf-8")).get("maps", []):
                if item.get("stageId") in maps and item.get("名称"):
                    maps[item["stageId"]]["名称"] = item["名称"]
        except Exception:
            pass

    # ---- 盟约表
    write_text(os.path.join(DATA, "bonds.json"),
               json.dumps(bonds, ensure_ascii=False, indent=1))

    # ---- 干员表（JSON：含结构化盟约明细，供悬停）
    write_text(os.path.join(DATA, "operators.json"),
               json.dumps({"season": f"{season_key}.{version}", "count": len(rows),
                           "operators": rows}, ensure_ascii=False, indent=1))

    # ---- 干员表（CSV：一行一人；盟约效果压成 JSON 字符串，前端可直接 JSON.parse）
    cols = ["干员", "阶数", "主盟约", "副盟约", "携带技能", "携带技能序号", "职业", "星级",
            "特质类型", "特质（基础）", "特质（精锐）", "盟约效果", "价格",
            "基础_等级", "基础_技能等级", "基础_模组等级",
            "精锐_等级", "精锐_技能等级", "精锐_模组等级",
            "charId", "chessId", "技能ID", "技能数", "模组", "隐藏"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    for r in rows:
        w.writerow({
            "干员": r["干员"], "阶数": r["阶数"],
            "主盟约": " / ".join(r["主盟约"]),
            "副盟约": " / ".join(r["副盟约"]),
            "携带技能": r["携带技能"], "携带技能序号": r["携带技能序号"],
            "职业": r["职业"], "星级": r["星级"], "特质类型": r["特质类型"],
            "特质（基础）": r["特质（基础）"], "特质（精锐）": r["特质（精锐）"],
            "盟约效果": json.dumps(
                [{"盟约": d["盟约"], "类别": d["类别"], "人数": d["激活人数"],
                  "效果": d["效果"]} for d in r["盟约明细"]], ensure_ascii=False),
            "价格": r["价格"],
            "基础_等级": r["基础_等级"], "基础_技能等级": r["基础_技能等级"],
            "基础_模组等级": r["基础_模组等级"], "精锐_等级": r["精锐_等级"],
            "精锐_技能等级": r["精锐_技能等级"], "精锐_模组等级": r["精锐_模组等级"],
            "charId": r["charId"], "chessId": r["chessId"], "技能ID": r["技能ID"],
            "技能数": r["技能数"], "模组": r["模组"], "隐藏": r["隐藏"],
        })
    write_text(os.path.join(DATA, "operators.csv"), buf.getvalue(), bom=True, newline="")

    # ---- 地图：一图一文件
    map_dir = os.path.join(DATA, "maps")
    os.makedirs(map_dir, exist_ok=True)
    index = []
    for sid, m in sorted(maps.items()):
        # 保留 build_grids.py 已经算好的二维矩阵
        old = os.path.join(map_dir, sid + ".json")
        if os.path.exists(old):
            try:
                prev = json.load(open(old, encoding="utf-8"))
                if prev.get("场地"):
                    m["场地"] = prev["场地"]
            except Exception:
                pass
        with open(os.path.join(map_dir, sid + ".json"), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
        index.append({k: m[k] for k in ("stageId", "编号", "名称", "场地数", "可用模式", "权重")}
                     | {"装置": [d["名称"] for d in m["地图装置"]]})
    with open(os.path.join(map_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"season": f"{season_key}.{version}", "count": len(index),
                   "maps": index}, f, ensure_ascii=False, indent=1)

    # ---- 自检
    from collections import Counter
    print(f"赛季 {season_key}.{version}")
    print(f"干员 {len(rows)} 名；主盟约 {len(core)} 个 / 全部盟约 {len(bonds)} 个；地图 {len(maps)} 张")
    print("阶数分布:", dict(Counter(r["阶数"] for r in rows)))
    print("技能序号:", dict(Counter(r["携带技能序号"] for r in rows)))
    print("盟约效果缺失:", [b["盟约"] for b in bonds.values() if not b["效果"]])
    print("无盟约的干员:", [r["干员"] for r in rows if not r["盟约明细"]])
    print("地图:", [(m["名称"], m["场地数"], len(m["地图装置"])) for m in maps.values()])
    return 0


if __name__ == "__main__":
    sys.exit(main())
