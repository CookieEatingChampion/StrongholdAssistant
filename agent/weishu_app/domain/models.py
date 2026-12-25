"""棋盘、干员、盟约、装备与赛季数据。"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Operator:
    charId: str
    name: str
    tier: int
    profession: str
    star: int
    cost: int
    skill_no: int
    skill_name: str
    skill_desc: str
    trait_type: str
    trait_base: str
    trait_elite: str
    main: list[str]
    sub: list[str]
    bond_detail: list[dict]           # [{盟约,类别,激活人数,效果}]
    range_cells: list[tuple[int, int]] = field(default_factory=list)
    avatar: str = ""
    trait_rules: dict = field(default_factory=dict)
    elite_trait_rules: dict = field(default_factory=dict)
    form_id: str | None = None
    attack_skills: dict = field(default_factory=dict)
    battle_skill_range: dict = field(default_factory=dict)

    def power_strike(self, elite: bool) -> int | None:
        """站位推荐按可选的强力击技能计算，返回实际需要携带的技能序号。"""
        for number, recovery, cost, duration in self.attack_skills.get("elite" if elite else "base", []):
            # 霍尔海雅一技能按指定例外处理，赛季表中的回复类型为自动回复。
            exception = self.charId == "char_4027_heyak" and number == 1
            if (recovery == "INCREASE_WHEN_ATTACK" or exception) and 0 < cost < 10 and duration <= 0:
                return number
        return None

    @property
    def bonds(self) -> list[str]:
        return self.main + self.sub

    @property
    def is_melee(self) -> bool:
        """近战位职业：不能站高台。"""
        return self.profession in ("先锋", "近卫", "重装", "特种")


@dataclass
class Bond:
    bid: str
    name: str
    kind: str          # 主盟约 / 副盟约
    need: int          # 激活人数
    effect: str
    members: int


@dataclass
class Field:
    stage_id: str
    stage_name: str
    index: int
    rows: int
    cols: int
    matrix: list[str]
    legend: dict
    red: list
    blue: list
    devices: list
    modes: list
    row0: int = 0                 # 视窗在整张场地里的左上角偏移
    col0: int = 0
    view: list[str] = field(default_factory=list)   # 裁掉外围后的矩阵

    @property
    def vrows(self) -> int:
        return len(self.view) or self.rows

    @property
    def vcols(self) -> int:
        return len(self.view[0]) if self.view else self.cols


@dataclass
class Equip:
    name: str
    tier: int
    price: str
    effect: str
    upgraded: str
    grant: str | None
    icon: str = ""


@dataclass
class Placement:
    charId: str
    row: int
    col: int
    equips: list[str] = field(default_factory=list)
    dir: str = "right"          # right / down / left / up
    bench: bool = False         # True = 在备战区
    slot: int = 0               # 备战区槽位
    elite: bool = False          # 当前上场副本是否精锐
    sale_price: int | None = None  # 旅骨特质所需的预计售出价；未知时不估算


BENCH_SIZE = 10
# 这三条盟约在整备区（备战区）也算激活
BENCH_BONDS = ("奇迹", "远见", "投资人")


# 参与裁剪的字符：可部署格、门、特殊地块
DEPLOY = set(".^fF*")


def crop_field(f: Field) -> None:
    """把场地裁到「可部署区 + 门」的范围。

    右边如果还有成排的红门，只保留离战场最近的那一列（更远的整列裁掉）。
    """
    deploy = {(r, c) for r, row in enumerate(f.matrix)
              for c, ch in enumerate(row) if ch in DEPLOY}
    reds = {(r, c) for r, row in enumerate(f.matrix)
            for c, ch in enumerate(row) if ch == "R"}
    blues = {(r, c) for r, row in enumerate(f.matrix)
             for c, ch in enumerate(row) if ch == "B"}

    if not deploy and not reds and not blues:
        f.row0 = f.col0 = 0
        f.view = list(f.matrix)
        return

    core = deploy | blues
    if not core:
        core = reds
    cols = {c for _, c in core}
    right = max(cs) if (cs := cols) else 0
    far = sorted({c for _, c in reds if c > right})
    if far:
        right = far[0]                     # 只吃到最近的一列红门

    rows_all = [r for r, _ in core | reds]
    r0 = max(0, min(rows_all))
    r1 = min(f.rows - 1, max(rows_all))
    c0 = max(0, min([c for _, c in core | reds]))
    c1 = min(f.cols - 1, right)

    f.row0, f.col0 = r0, c0
    f.view = [row[c0:c1 + 1] for row in f.matrix[r0:r1 + 1]]


@dataclass
class GameData:
    """规则与界面共用的赛季数据，独立于文件来源。"""

    operators: dict[str, Operator]
    bonds: list[Bond]
    fields: dict[tuple[str, int], Field]
    stage_order: list[tuple[str, str]]
    equips: list[Equip]
    analysis: dict
    equip_by_name: dict[str, Equip] = field(init=False)

    def __post_init__(self) -> None:
        self.equip_by_name = {equip.name: equip for equip in self.equips}

    def ops_by_tier(self, tier: int | None) -> list[Operator]:
        items = sorted(self.operators.values(), key=lambda o: (o.tier, o.name))
        return [o for o in items if tier is None or o.tier == tier]

    def bond_counts(self, placements: dict, bench: list | None = None) -> dict[str, int]:
        """同名干员只计一次；调和在场时让已有的主盟约人数各加一。"""
        cnt: dict[str, int] = {}
        counted: set[tuple[str, str]] = set()
        for p in placements.values():
            op = self.operators.get(p.charId)
            if not op:
                continue
            for b in self.effective_bonds(p):
                if (p.charId, b) in counted:
                    continue
                counted.add((p.charId, b))
                cnt[b] = cnt.get(b, 0) + 1
        for p in (bench or []):
            op = self.operators.get(p.charId)
            if not op:
                continue
            for b in self.effective_bonds(p):
                if b in BENCH_BONDS:
                    if (p.charId, b) in counted:
                        continue
                    counted.add((p.charId, b))
                    cnt[b] = cnt.get(b, 0) + 1
        # 调和是唯一效果：多名调和干员在场也只提供一次人数加成。
        # 只作用于场上已有的主盟约，不显示原本不存在的盟约。
        if cnt.get("调和", 0):
            for bond in self.bonds:
                if bond.kind == "主盟约" and cnt.get(bond.name, 0):
                    cnt[bond.name] += 1
        return cnt

    def effective_bonds(self, placement: Placement) -> list[str]:
        """同构体与有 grantAlliance 标记的另一件装备搭配时才补盟约。"""
        op = self.operators.get(placement.charId)
        if not op:
            return []
        bonds = set(op.bonds)
        if "变形同构体" in placement.equips:
            for name in placement.equips:
                equip = self.equip_by_name.get(name)
                if equip and equip.grant and equip.grant not in op.bonds:
                    bonds.add(equip.grant)
        return sorted(bonds)

    def equips_of_tier(self, tier: int) -> list[Equip]:
        return [e for e in self.equips if e.tier == tier]
