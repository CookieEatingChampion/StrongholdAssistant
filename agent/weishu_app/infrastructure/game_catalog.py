"""从运行时 JSON 加载赛季数据和地图资源。"""
from __future__ import annotations

import json
import os

from ..domain.models import Bond, Equip, Field, GameData, Operator, crop_field
from .paths import ASSETS, DATA


# 场地 1 的启用工事占用底层可部署格。使用原始矩阵零基行列，不含隐藏装置。
_BLOCKING_CRATES = {
    "act3autochess_m01": ((2, 5), (3, 5), (3, 6)),
    "act3autochess_m04": ((1, 3), (1, 4), (1, 8)),
}

# 单路图场地 1 的实测地块，使用原始矩阵的零基行列坐标。
_SINGLE_LANE_TILES = {
    (2, 5): "o", (2, 7): "^", (2, 8): "^", (3, 3): "^", (3, 4): "^", (4, 3): ".",
}


def _load(name: str) -> dict:
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


class Game(GameData):
    def __init__(self) -> None:
        ops = _load("operators.json")["operators"]
        attack_skills = _load("attack_skills.json")
        operators: dict[str, Operator] = {}
        for o in ops:
            operators[o["charId"]] = Operator(
                charId=o["charId"], name=o["干员"], tier=o["阶"],
                profession=o["职业"], star=o["星级"], cost=o["价格"],
                skill_no=o["携带技能序号"], skill_name=o["携带技能"],
                skill_desc=o.get("技能描述") or "", trait_type=o["特质类型"],
                trait_base=o["特质（基础）"], trait_elite=o["特质（精锐）"],
                main=o["主盟约"], sub=o["副盟约"],
                bond_detail=o.get("盟约明细") or [],
                range_cells=[tuple(x) for x in (o.get("攻击范围") or [[0, 1]])],
                form_id=o.get("formId"),
                attack_skills=attack_skills.get(o.get("formId") or o["charId"], {}),
                battle_skill_range=o.get("战斗技能范围") or {},
                avatar=os.path.join(ASSETS, "avatar", o.get("formId", o["charId"]) + ".png"),
                trait_rules=o.get("特质规则（基础）") or {},
                elite_trait_rules=o.get("特质规则（精锐）") or {},
            )

        bonds_by_id = _load("bonds.json")
        bonds: list[Bond] = []
        for bid, b in bonds_by_id.items():
            bonds.append(Bond(bid=bid, name=b["盟约"], kind=b["类别"],
                                   need=b.get("激活人数") or 1,
                                   effect=b.get("效果") or "", members=b.get("干员数") or 0))
        bonds.sort(key=lambda x: (0 if x.kind == "主盟约" else 1, -x.need, x.name))

        fields: dict[tuple[str, int], Field] = {}
        stage_order: list[tuple[str, str]] = []
        equips: list[Equip] = []
        analysis: dict = {"bosses": [], "training_groups": []}
        if os.path.exists(os.path.join(DATA, "analysis.json")):
            analysis = _load("analysis.json")
        md = os.path.join(DATA, "maps")
        for fn in sorted(os.listdir(md)):
            if not fn.endswith(".json") or fn == "index.json":
                continue
            with open(os.path.join(md, fn), encoding="utf-8") as stream:
                m = json.load(stream)
            stage_order.append((m["stageId"], m["名称"]))
            for b in m.get("场地", []):
                if b["场地"] != 1:          # 只保留场地1
                    continue
                f = Field(
                    stage_id=m["stageId"], stage_name=m["名称"], index=b["场地"],
                    rows=b["行"], cols=b["列"], matrix=b["矩阵"], legend=b["图例"],
                    red=b["红门"], blue=b["蓝门"], devices=b.get("地图装置") or [],
                    modes=m.get("可用模式") or [],
                )
                if (f.stage_id, f.index) == ("act3autochess_m03", 1):
                    f.legend["^"] = {"名称": "可部署高台", "颜色": "#F0A55A",
                                     "类别": "可部署", "可部署": "是", "高度": "高台"}
                    for (row, col), tile in _SINGLE_LANE_TILES.items():
                        line = f.matrix[row]
                        f.matrix[row] = line[:col] + tile + line[col + 1:]
                for row, col in _BLOCKING_CRATES.get(f.stage_id, ()):
                    line = f.matrix[row]
                    f.matrix[row] = line[:col] + "o" + line[col + 1:]
                crop_field(f)
                fields[(m["stageId"], b["场地"])] = f

        if os.path.exists(os.path.join(DATA, "equipment.json")):
            for i in _load("equipment.json")["items"]:
                icon = os.path.join(ASSETS, "equip", i["name"] + ".png")
                equips.append(Equip(name=i["name"], tier=i["tier"], price=i["price"],
                                         effect=i["effect"], upgraded=i.get("upgraded") or "",
                                         grant=i.get("grantAlliance"),
                                         icon=icon if os.path.exists(icon) else ""))
            equips.sort(key=lambda e: (e.tier, e.name))
        super().__init__(operators, bonds, fields, stage_order, equips, analysis)

    def field_shot(self, f: Field | None) -> str:
        """当前场地的官方游戏内截图；没有就返回空串。"""
        if not f:
            return ""
        path = os.path.join(ASSETS, "ref", f"{f.stage_id}_场地{f.index}.png")
        return path if os.path.exists(path) else ""
