"""同构体补盟约与精锐叠层上限的关键规则。"""
from weishu_app.domain.models import Placement
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.domain.stacking import _modifiers, _relative, _sale_events, _trait_events, turn_stack_upper_bound


def main() -> None:
    game = Game()
    other = next(op for op in game.operators.values() if "坚守" not in op.bonds)
    own = next(op for op in game.operators.values() if "坚守" in op.bonds)
    p = Placement(other.charId, 0, 0, equips=["坚守盾牌"])
    assert "坚守" not in game.effective_bonds(p)
    p.equips.append("变形同构体")
    assert "坚守" in game.effective_bonds(p)
    assert game.bond_counts({(0, 0): p})["坚守"] == 1
    own_p = Placement(own.charId, 0, 1, equips=["坚守盾牌", "变形同构体"])
    assert game.effective_bonds(own_p).count("坚守") == 1

    sargon = [op for op in game.operators.values() if "萨尔贡" in op.bonds]
    assert len(sargon) >= 3
    chosen = next(op for op in sargon if op.name == "艾丝黛尔")
    roster = [chosen] + [op for op in sargon if op.charId != chosen.charId][:2]
    placements = {(0, i): Placement(op.charId, 0, i) for i, op in enumerate(roster)}
    base = turn_stack_upper_bound(game, placements)
    placements[(0, 0)].elite = True
    elite = turn_stack_upper_bound(game, placements)
    def own_effect(report):
        return next(d["amount"] for d in report["details"]
                    if d["source"].startswith("艾丝黛尔") and d["bond"] == "萨尔贡")
    assert own_effect(base) == 3
    assert own_effect(elite) == 6
    # 同名副本只占一个激活人数，但每个上场副本独立触发叠层特质。
    other_sargon = [op for op in sargon if op.charId != chosen.charId][:2]
    duplicate_board = {(0, 0): Placement(chosen.charId, 0, 0),
                       (0, 1): Placement(chosen.charId, 0, 1),
                       (0, 2): Placement(other_sargon[0].charId, 0, 2),
                       (0, 3): Placement(other_sargon[1].charId, 0, 3)}
    assert game.bond_counts(duplicate_board)["萨尔贡"] == 3
    duplicate_details = turn_stack_upper_bound(game, duplicate_board)["details"]
    assert [d["amount"] for d in duplicate_details
            if d["source"] == "艾丝黛尔" and d["bond"] == "萨尔贡"] == [3, 3]

    # 用户给出的两人案例：开始+结束均算本回合；精锐空弦按朝向作用到寒檀。
    names = {op.name: op.charId for op in game.operators.values()}
    # 调和只把场上已有主盟约各补一人；多名调和干员的唯一效果不重复。
    fire_pair = {(0, 1): Placement(names["仇白"], 0, 1),
                 (0, 2): Placement(names["余"], 0, 2)}
    assert game.bond_counts(fire_pair)["炎"] == 2
    harmony_board = dict(fire_pair)
    harmony_board[(0, 0)] = Placement(names["魔王"], 0, 0)
    assert game.bond_counts(harmony_board)["炎"] == 3
    assert game.bond_counts(harmony_board)["灵巧"] == 1
    assert game.bond_counts({(0, 0): harmony_board[(0, 0)]}).get("炎", 0) == 0
    assert any(d["source"] == "魔王" and d["bond"] == "炎" and d["amount"] == 10
               for d in turn_stack_upper_bound(game, harmony_board)["details"])
    harmony_board[(0, 3)] = Placement(names["盟约·辅助干员"], 0, 3)
    assert game.bond_counts(harmony_board)["炎"] == 3
    harmony_board[(0, 0)].elite = True
    assert any(d["source"] == "魔王（精锐）" and d["bond"] == "炎" and d["amount"] == 20
               for d in turn_stack_upper_bound(game, harmony_board)["details"])

    k = Placement(names["空弦"], 1, 5, dir="down", elite=True)
    h = Placement(names["寒檀"], 2, 5, dir="down",
                  equips=["变形同构体", "精准狙击镜"])
    board = {(1, 5): k, (2, 5): h}
    report = turn_stack_upper_bound(game, board)
    assert report["totals"] == {"精准": 12, "远见": 18}
    assert [d["amount"] for d in report["details"]
            if d["source"] == "寒檀" and d["bond"] == "远见"] == [3, 3]
    k.dir = "up"
    assert turn_stack_upper_bound(game, board)["totals"] == {"精准": 6, "远见": 12}

    # 所有朝向的身前/身后，以及青枳的身后目标。
    for direction, front, back in (("right", (2, 3), (2, 1)),
                                    ("down", (3, 2), (1, 2)),
                                    ("left", (2, 1), (2, 3)),
                                    ("up", (1, 2), (3, 2))):
        q = Placement(names["青枳"], 2, 2, dir=direction)
        assert _relative(q, "front") == front
        assert _relative(q, "back") == back
    q = Placement(names["青枳"], 2, 2, dir="down")
    back = Placement(names["空弦"], 1, 2)
    events = _trait_events(game, (2, 2), q, game.operators[q.charId].trait_base,
                           {(2, 2): q, (1, 2): back}, {"迅捷", "远见", "精准", "坚守"})
    assert any(e["bond"] == "远见" and e["base"] == 3 for e in events)
    pepe = Placement(names["佩佩"], 2, 2, dir="down")
    behind = Placement(names["空弦"], 1, 2)
    events = _trait_events(game, (2, 2), pepe,
                           game.operators[pepe.charId].trait_base,
                           {(2, 2): pepe, (1, 2): behind},
                           {"萨尔贡", "灵巧", "远见", "精准"})
    assert any(e["bond"] == "精准" and e["base"] == 9 and
               "身后一格" in e["source"] for e in events)

    # 华法琳新增的战斗特质、阿米娅上限外加算。
    est = Placement(names["艾丝黛尔"], 1, 0)
    warf = Placement(names["华法琳"], 0, 0, dir="down")
    amiya = Placement(names["阿米娅"], 1, -1, dir="right")
    support = [op for op in sargon if op.charId != est.charId][:2]
    board2 = {(1, 0): est, (0, 0): warf, (1, -1): amiya}
    board2.update({(4, i): Placement(op.charId, 4, i)
                   for i, op in enumerate(support)})
    details = turn_stack_upper_bound(game, board2)["details"]
    assert not any(d["source"].startswith("华法琳") for d in details)  # 艾丝黛尔没有强力击
    assert next(d["amount"] for d in details if d["source"] == "艾丝黛尔"
                and d["bond"] == "萨尔贡") == 4   # 3 基础 + 1 次额外

    # 同一目标的自带效果和赋予效果分别打满各自上限；休整期效果保持原层数。
    aimed = {
        (0, 1): Placement(names["华法琳"], 0, 1, dir="down"),
        (1, 0): Placement(names["阿米娅"], 1, 0, dir="right"),
        (3, 3): Placement(names["寒檀"], 3, 3),
        (3, 4): Placement(names["卡达"], 3, 4),
        (3, 5): Placement(names["截云"], 3, 5),
    }
    for name, bonds, own in (
        ("空弦", ("精准", "远见"), (1, 0, 3)),
        ("霍尔海雅", ("精准", "奥术"), (2, 1, 10)),
    ):
        aimed[(1, 1)] = Placement(names[name], 1, 1)
        details = turn_stack_upper_bound(game, aimed)["details"]
        for bond in bonds:
            relevant = [(d["trigger_count"], d["extra_per_trigger"], d["amount"])
                        for d in details if d["bond"] == bond and name in d["source"]]
            assert relevant == [own, (7, 1, 14)], (name, bond, relevant)
    aimed[(1, 0)].elite = True
    elite_details = turn_stack_upper_bound(game, aimed)["details"]
    assert [d["amount"] for d in elite_details
            if d["bond"] == "精准" and "霍尔海雅" in d["source"]] == [12, 21]
    aimed[(1, 0)].dir = "left"
    away_details = turn_stack_upper_bound(game, aimed)["details"]
    assert [d["amount"] for d in away_details
            if d["bond"] == "精准" and "霍尔海雅" in d["source"]] == [8, 7]

    # 薇薇安娜固定提供 +7/+14，受益者自己的百分比增益最后乘算。
    black = Placement(names["黑键"], 1, 1)
    vivi = Placement(names["薇薇安娜"], 0, 1)
    monster = Placement(names["Mon3tr"], 1, 2)
    leith = next(op for op in game.operators.values()
                 if "莱塔尼亚" in op.bonds and op.name not in ("黑键", "薇薇安娜"))
    board3 = {(1, 1): black, (0, 1): vivi, (1, 2): monster,
              (5, 5): Placement(leith.charId, 5, 5)}
    detail = next(d for d in turn_stack_upper_bound(game, board3)["details"]
                  if d["source"] == "黑键" and d["bond"] == "莱塔尼亚")
    assert (detail["base"], detail["flat"], detail["multiplier"], detail["amount"]) == (14, 7, 1.3, 27)

    def black_cap(board, target):
        result = turn_stack_upper_bound(game, board, squad_buff=(target, 10))
        return next(d["amount"] for d in result["details"]
                    if d["source"] == "黑键" and d["bond"] == "莱塔尼亚")

    assert black_cap(board3, (0, 1)) == 27  # 坚雷给薇薇安娜
    assert black_cap(board3, (1, 1)) == 40  # 坚雷给黑键
    elite_board = {**board3, (0, 1): Placement(vivi.charId, 0, 1, elite=True),
                   (1, 2): Placement(monster.charId, 1, 2, elite=True)}
    assert black_cap(elite_board, (0, 1)) == 44
    assert black_cap(elite_board, (1, 1)) == 60
    only_vivi = {k: v for k, v in board3.items() if k != (1, 2)}
    del only_vivi[(1, 1)]
    only_vivi[(2, 1)] = Placement(black.charId, 2, 1)
    only_vivi[(0, 2)] = Placement(monster.charId, 0, 2)
    assert black_cap(only_vivi, (0, 1)) == 21
    only_vivi[(0, 1)] = elite_board[(0, 1)]
    assert black_cap(only_vivi, (0, 1)) == 28
    silver = Placement(names["凛御银灰"], 0, 0, dir="down")
    snow = Placement(names["初雪"], 1, 0)
    assert _modifiers(game, (1, 0), {(0, 0): silver, (1, 0): snow})[1] == 0.75
    assert _modifiers(game, (0, 0), {(0, 0): silver, (1, 0): snow})[1] == 0.75
    # 棋盘键是位置的唯一依据；即使 Placement 留有旧坐标，前/后与八格也正确。
    stale_pepe = Placement(names["佩佩"], 0, 0, dir="right")
    stale_back = Placement(names["仇白"], 9, 9)
    stale_board = {(4, 6): stale_pepe, (4, 5): stale_back}
    stale_events = _trait_events(game, (4, 6), stale_pepe,
                                 game.operators[stale_pepe.charId].trait_base,
                                 stale_board, {"炎", "灵巧", "萨尔贡"})
    assert any(e["bond"] == "炎" and "仇白(4,5)" in e["source"]
               for e in stale_events)
    stale_silver = Placement(names["凛御银灰"], 0, 0, dir="right")
    stale_snow = Placement(names["初雪"], 9, 9)
    assert _modifiers(game, (4, 5), {(4, 4): stale_silver,
                                     (4, 5): stale_snow})[1] == 0.75
    stale_monster = Placement(names["Mon3tr"], 0, 0)
    assert _modifiers(game, (4, 5), {(3, 4): stale_monster,
                                     (4, 5): stale_snow})[1] == 0.30
    offsets = {"right": (0, -1), "left": (0, 1),
               "down": (-1, 0), "up": (1, 0)}
    for direction, (dr, dc) in offsets.items():
        source = Placement(names["佩佩"], 0, 0, dir=direction)
        back_coord = (4 + dr, 4 + dc)
        target = Placement(names["仇白"], 0, 0)
        events = _trait_events(game, (4, 4), source,
                               game.operators[source.charId].trait_base,
                               {(4, 4): source, back_coord: target},
                               {"萨尔贡", "灵巧", "炎"})
        assert any(e["bond"] == "炎" and
                   f"仇白({back_coord[0]},{back_coord[1]})" in e["source"]
                   for e in events)
        silver = Placement(names["凛御银灰"], 0, 0, dir=direction)
        front_coord = (4 - dr, 4 - dc)
        assert _modifiers(game, front_coord,
                          {(4, 4): silver, front_coord: stale_snow})[1] == 0.75
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == dc == 0:
                continue
            assert _modifiers(game, (4 + dr, 4 + dc),
                              {(4, 4): stale_monster,
                               (4 + dr, 4 + dc): stale_snow})[1] == 0.30
    assert _modifiers(game, (6, 4),
                      {(4, 4): stale_monster, (6, 4): stale_snow})[1] == 0
    bone = Placement(names["旅骨"], 0, 0, dir="down", sale_price=4, elite=True)
    ahead = Placement(names["空弦"], 1, 0, sale_price=3)
    sale = _sale_events(game, (0, 0), bone,
                        {(0, 0): bone, (1, 0): ahead}, {"精准"})
    assert [e["base"] for e in sale] == [8, 6]
    saria = Placement(names["塞雷娅"], 0, 0, dir="down")
    box = Placement(names["蛇屠箱"], 1, 0)
    copied = turn_stack_upper_bound(game, {(0, 0): saria, (1, 0): box})["details"]
    assert any(d["source"] == "塞雷娅·复制" and d["bond"] == "坚守"
               and d["amount"] == 4 for d in copied)

    # “每获得过”是结束阶段的计数条件，不等于以「获得时」开头的触发类型。
    five = {
        (4, 4): Placement(names["华法琳"], 4, 4, dir="right"),
        (4, 5): Placement(names["仇白"], 4, 5, dir="right"),
        (4, 6): Placement(names["余"], 4, 6, dir="right"),
        (3, 5): Placement(names["风絮"], 3, 5, dir="right"),
        (3, 6): Placement(names["塞雷娅"], 3, 6, dir="left"),
    }
    five_result = turn_stack_upper_bound(game, five)
    assert five_result["totals"] == {
        "炎": 47, "灵巧": 7, "聚合": 32}
    assert not any(d["source"] == "仇白" for d in five_result["details"])
    assert sum(d["amount"] for d in five_result["details"]
               if d["source"] == "塞雷娅·复制" and d["bond"] == "聚合") == 16
    # 华法琳赋予的同名特质按目标和效果数值去重，而非按施加者数量叠加。
    granted_board = {
        (4, 4): Placement(names["华法琳"], 4, 4, dir="right"),
        (3, 5): Placement(names["华法琳"], 3, 5, dir="down"),
        (4, 5): Placement(names["仇白"], 4, 5),
        (4, 6): Placement(names["余"], 4, 6),
        (2, 2): Placement(names["风絮"], 2, 2),
    }
    def granted_amounts(bond):
        return sorted(d["amount"] for d in turn_stack_upper_bound(
            game, granted_board)["details"]
            if d["source"].startswith("华法琳") and d["bond"] == bond)
    assert granted_amounts("炎") == [7]
    assert granted_amounts("灵巧") == [7]
    granted_board[(3, 5)].elite = True
    assert granted_amounts("炎") == [7, 14]
    assert granted_amounts("灵巧") == [7, 14]
    granted_board[(4, 4)].elite = True
    assert granted_amounts("炎") == [14]

    # 镜匠只提升数据中列出的已激活副盟约；精锐可在整备区触发。
    mirror = Placement(names["镜匠"], 0, 0)
    mirror_board = {
        (0, 1): Placement(names["华法琳"], 0, 1, dir="up"),
        (0, 2): Placement(names["仇白"], 0, 2),
        (0, 3): Placement(names["风絮"], 0, 3),
        (0, 4): Placement(names["魔王"], 0, 4),
    }
    assert not any("镜匠" in d["source"] for d in turn_stack_upper_bound(
        game, mirror_board, [mirror])["details"])
    elite_mirror = Placement(names["镜匠"], 0, 0, elite=True)
    for placements, bench in (({**mirror_board, (0, 0): mirror}, []), (mirror_board, [elite_mirror])):
        result = turn_stack_upper_bound(game, placements, bench)
        assert {d["bond"]: d["amount"] for d in result["details"] if "镜匠" in d["source"]} == {
            "灵巧": 1, "聚合": 1}

    # 不同盟约的独立层数与上限，及「获得时」后仍有可计入的战斗效果。
    for operator, expected, roster_size in (
        ("安洁莉娜", {"叙拉古": 8, "奇迹": 4}, 0),
        ("冻河", {"乌萨斯": 16, "迅捷": 8}, 0),
        ("焰尾", {"卡西米尔": 6, "迅捷": 3}, 3),
        ("锏", {"谢拉格": 24, "卡西米尔": 24}, 0),
    ):
        p = Placement(names[operator], 0, 0)
        trait = game.operators[p.charId].trait_base
        result = _trait_events(game, (0, 0), p, trait, {(0, 0): p}, set(expected),
                               bench_count=roster_size)
        assert {e["bond"]: e["base"] for e in result} == expected, operator

    # 棘刺使用全场登记的售出价，精锐倍率与上限来自赛季数据。
    thorns_board = {(0, i): Placement(names[name], 0, i, sale_price=4)
                    for i, name in enumerate(("棘刺", "旅骨", "温蒂", "卡达"))}
    assert {d["bond"]: d["amount"] for d in turn_stack_upper_bound(
        game, thorns_board)["details"] if d["source"] == "棘刺"} == {"伊比利亚": 16, "奥术": 16}
    thorns_board[(0, 0)].elite = True
    assert {d["bond"]: d["amount"] for d in turn_stack_upper_bound(
        game, thorns_board)["details"] if d["source"] == "棘刺（精锐）"} == {"伊比利亚": 32, "奥术": 32}
    single = {(0, i): Placement(names[name], 0, i)
              for i, name in enumerate(("泡泡", "莎草", "卡涅利安"))}
    base_report = turn_stack_upper_bound(game, single)
    assert base_report["active"] == ["萨尔贡"]
    for name, amount in (("夏栎", 1), ("星源", 2)):
        for elite in (False, True):
            bonus = amount * (2 if elite else 1)
            for reserve in (False, True):
                unit = Placement(names[name], -1 if reserve else 0, 3, elite=elite, bench=reserve)
                report = (turn_stack_upper_bound(game, single, [unit]) if reserve else
                          turn_stack_upper_bound(game, {**single, (0, 3): unit}))
                assert report["totals"]["萨尔贡"] == base_report["totals"]["萨尔贡"] + bonus
    pair = {(0, i): Placement(names[n], 0, i) for i, n in enumerate(("夏栎", "星源"))}
    ambiguous = turn_stack_upper_bound(game, {**single, (0, 3): pair[0, 0], (0, 4): pair[0, 1]})
    assert len(ambiguous["active"]) > 1
    assert not any(d["source"] in ("夏栎", "星源") for d in ambiguous["details"])
    print("同构体与单回合叠层测试通过")


if __name__ == "__main__":
    main()
