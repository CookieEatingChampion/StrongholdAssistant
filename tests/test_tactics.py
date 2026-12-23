import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from weishu_app.application.scene_analysis import Scene, VisibleBond
from weishu_app.application.tactics import recommend_turn
from weishu_app.application.transfer_planner import arrange, check_inventory
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import RoundContext, turn_stack_upper_bound
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.alpha_ark import (
    build_catalog, placement_moves, query, resolve_piece, select_lineup, summon_markers, suggest,
)


class Tactics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()
        cls.ids = {o.name: o.charId for o in cls.game.operators.values()}

    def report(self, names, reserve=()):
        board = {(0, i): Placement(self.ids[n], 0, i) for i, n in enumerate(names)}
        bench = [Placement(self.ids[n], -1, i, bench=True, slot=i) for i, n in enumerate(reserve)]
        return turn_stack_upper_bound(self.game, board, bench)

    @patch.dict("os.environ", ALPHA_ARK_HOME="debug/test-no-local-alpha-ark")
    @patch("weishu_app.infrastructure.alpha_ark.query", return_value=([[1, "11,5", "DOWN"]], []))
    def test_bundled_placement_catalog(self, service):
        units = [Placement(self.ids["渡桥"], 2, 5, elite=True)]
        result = suggest(self.game, "act3autochess_m11", units, summons=True)
        self.assertEqual(result["summons"][0]["name"], "樱桃三号")
        service.assert_called_once()

    def test_confirmed_bonds_override_inference(self):
        scene = Scene("准备 · 商店待同步", 1)
        result = recommend_turn(self.game, scene, [], live_bonds=[
            {"name": "炎", "active": True}, {"name": "灵巧", "active": False}])
        self.assertIn("已激活盟约 · 炎", result)
        self.assertNotIn("灵巧", result)

    def test_alpha_round_context(self):
        units = [Placement(self.ids[n], 1, 3+i) for i, n in enumerate(["锡人", "山", "老鲤"])]
        ctx = RoundContext(12, 3, 6, 100, 320)
        def export(team):
            return suggest(self.game, "act3autochess_m11", team, export_state=True, context=ctx)
        state = export(units)
        self.assertEqual([state[k] for k in ("round","lp","lvl","actLayers")], [12,3,6,420])
        self.assertEqual(state["bonds"]["investShip"], [3,1,100])
        self.assertEqual(export(units[:1])["actLayers"], 320)
        self.assertNotIn("band", state)

    def test_support_and_highest(self):
        core = ["泡泡", "莎草", "卡涅利安"]
        for n, amount in [(1, 0), (2, 2), (3, 4)]:
            r = self.report(core + ["夏栎", "星源", "淬羽赫默"][:n])
            buffs = {d["bond"]: d["amount"] for d in r["details"] if d["source"] == "助力"}
            self.assertEqual(buffs, {"萨尔贡": amount, "助力": amount} if amount else {})
        self.assertEqual(r["pending"], ["夏栎激活当前最高层数+1", "星源激活当前最高层数+2"])
        r = self.report(core + ["星源", "淬羽赫默"], ["夏栎"])
        self.assertIn("夏栎（整备区）激活当前最高层数+1", r["pending"])
        self.assertEqual([d["amount"] for d in r["details"] if d["source"] == "助力"], [2, 2])

    def test_silence_counts_reserve_copies_only_while_fielded(self):
        core = ["泡泡", "莎草", "卡涅利安", "夏栎"]
        def silent_events(report):
            return [(d["bond"], d["amount"]) for d in report["details"]
                    if d["source"].startswith("淬羽赫默")]

        self.assertEqual(silent_events(self.report(core, ["淬羽赫默", "泡泡"])), [])
        field = core + ["淬羽赫默"]
        self.assertEqual(silent_events(self.report(field)), [])
        r = self.report(field, ["泡泡", "泡泡", "星源", "卡达"])
        self.assertEqual(silent_events(r), [("萨尔贡", 1), ("萨尔贡", 1), ("助力", 1)])
        self.assertFalse(any("赫默" in line for line in r["pending"]))

    def test_elite_silence_credits_each_active_bond(self):
        names = ["淬羽赫默", "泡泡", "莎草", "卡涅利安", "卡达", "佩佩", "艾丝黛尔"]
        board = {(0, i): Placement(self.ids[n], 0, i, elite=i == 0) for i, n in enumerate(names)}
        bench = [Placement(self.ids[n], -1, i, bench=True, slot=i) for i, n in enumerate(["佩佩", "艾丝黛尔"])]
        r = turn_stack_upper_bound(self.game, board, bench)
        self.assertIn("独行", r["active"])
        self.assertCountEqual([(d["bond"], d["amount"]) for d in r["details"]
                               if d["source"].startswith("淬羽赫默")],
                              [("萨尔贡", 2), ("灵巧", 2), ("萨尔贡", 2)])

    def test_activation_only(self):
        excluded = {"独行", "协防干员", "调和"}
        roster = [o.name for o in self.game.operators.values() if excluded.intersection(o.bonds)]
        r = self.report(roster + ["夏栎", "星源"])
        self.assertTrue(excluded.issubset(r["active"]))
        self.assertFalse(excluded.intersection(r["totals"]))
        for name in excluded:
            self.assertEqual(VisibleBond(name, True, None).label(), f"{name} · 已激活")

    def test_buy_and_pause(self):
        s = Scene("准备 · 商店展开", 5, gold=7, level=4, upgrade=5, remaining=1,
                  cards=((3, "干员", "夏栎", 2),))
        units = [dict(name="星源", row=0, col=2)]
        advice = recommend_turn(self.game, s, units)
        for part in ("第3格夏栎", "余5", "助力", "余0"):
            self.assertIn(part, advice)
        full = units + [dict(name="", row=-1, col=i) for i in range(10)]
        self.assertNotIn("买右起", recommend_turn(self.game, s, full[:2]))
        self.assertNotIn("买右起", recommend_turn(self.game, s, full))
        self.assertNotIn("买右起", recommend_turn(self.game, Scene("战斗", 5), units))

    def test_live_shop(self):
        scene = Scene("准备 · 商店同步", 5, gold=7, level=4, cards=((3, "干员", "夏栎", 2),))
        units = [dict(name="星源", row=0, col=2)]
        self.assertIn("第3格夏栎", recommend_turn(self.game, scene, units))
        self.assertNotIn("买右起", recommend_turn(self.game, replace(scene, gold=0), units))
        self.assertNotIn("刷1次", recommend_turn(self.game, scene, [], [self.ids["星源"]]))

    def test_support_does_not_activate_from_duplicate(self):
        self.assertNotIn("助力", self.report(["夏栎", "夏栎"], ["星源"])["active"])
        pair = self.report(["夏栎", "夏栎", "星源"])
        self.assertEqual([e["amount"] for e in pair["details"] if e["source"] == "助力"], [2])

    def test_refresh(self):
        s = Scene("准备 · 商店展开", 5, gold=6, level=3, refresh=1, frozen=False,
                  cards=((1, "干员", "泡泡", 2),))
        self.assertIn("留2找偏好干员夏栎", recommend_turn(self.game, s, [], [self.ids["夏栎"]]))
        s = replace(s, frozen=True)
        self.assertNotIn("刷1次", recommend_turn(self.game, s, [], [self.ids["夏栎"]]))

    def test_amiya_forms_and_equipment(self):
        amiya = self.game.operators["char_002_amiya"]
        self.assertEqual(amiya.form_id, "char_1037_amiya3")
        self.assertEqual((amiya.profession, amiya.skill_no, amiya.skill_name), ("医疗", 2, "慈悲愿景"))
        self.assertEqual(Path(amiya.avatar).name, "char_1037_amiya3.png")
        self.assertTrue(Path(amiya.avatar).is_file())
        self.assertEqual(set(amiya.range_cells), {(r, c) for r in (-1, 0, 1) for c in range(4)})
        rows = [dict(charId="char_1037_amiya3", name="阿米娅", tier=5,
                     chessId=key, isGolden=elite)
                for elite, key in [(False, "chess_char_5_26_a"), (True, "chess_char_5_26_b")]]
        gear = [dict(name="天马之耀", id="unique", isGolden=True),
                dict(name="坚守盾牌", id="base", isGolden=False),
                dict(name="坚守盾牌", id="upgraded", isGolden=True)]
        chess, items = build_catalog(rows, gear)
        self.assertEqual(items, {"天马之耀": "unique", "坚守盾牌": "base"})
        for row in rows:
            unit = Placement(self.ids["阿米娅"], 3, 6, elite=row["isGolden"], equips=["天马之耀"])
            self.assertIs(resolve_piece(self.game, chess, items, unit), row)
        with self.assertRaisesRegex(ValueError, "阿米娅.*未知装备"):
            resolve_piece(self.game, chess, items, replace(unit, equips=["未知装备"]))
        with self.assertRaisesRegex(ValueError, "阿米娅.*精锐"):
            resolve_piece(self.game, {}, items, unit)

    def test_lineup_limits_and_bench_copy(self):
        tiles = {f"12,{i}": "melee" for i in range(10)}
        roster = {i: Placement(self.ids["泡泡"], 1, i) for i in range(8)}
        roster[8] = Placement(self.ids["泡泡"], -1, -1, bench=True, slot=3, elite=True)
        for cap in (8, 9):
            positions, melee = select_lineup(self.game, roster, tiles, cap)
            self.assertEqual(len(set(positions.values())), cap)
            self.assertIn(8, positions)
            self.assertEqual(set(positions), melee)
        with self.assertRaisesRegex(ValueError, "备战席不足"):
            select_lineup(self.game, {i: roster[0] for i in range(19)}, tiles, 8)

    def test_summon_range_and_terrain(self):
        tables = {"chess": {"op": {"tokens": [["t", 2]], "ownerGrid": [[0, 1], [0, 2]]}},
                  "tokens": {"t": {"ownerRange": True, "place": "melee"}}}
        markers, count = summon_markers(
            [[1, "10,4", "UP"]], {1: {"chessId": "op", "name": "渡桥"}},
            tables, {"t": {"placeable": True, "name": "樱桃三号"}},
            {"10,4": "melee", "10,5": "melee", "11,4": "melee", "12,4": "ranged"})
        self.assertEqual(count, 2)
        self.assertEqual(markers, [dict(row=2, col=4, name="樱桃三号", owner="渡桥")])

    def test_transfer_inventory(self):
        board = {(1, 0): Placement(self.ids["霍尔海雅"], 1, 0),
                 (1, 1): Placement(self.ids["佩佩"], 1, 1)}
        score, proposed, pairs = arrange(self.game, board, [], {"聚合急救箱": 2})
        self.assertEqual(list(pairs.values()).count("聚合急救箱"), 2)
        self.assertEqual(score[0], turn_stack_upper_bound(self.game, proposed)["totals"]["聚合"])
        self.assertTrue(all(not p.equips for p in board.values()))
        _, proposed, pairs = arrange(self.game, board, [], {"精准狙击镜": 1})
        self.assertEqual(pairs, {(1, 0): None, (1, 1): "精准狙击镜"})
        self.assertEqual(proposed[1, 1].equips, ["变形同构体", "精准狙击镜"])
        board[1, 1].equips = ["坚守盾牌"]
        _, proposed, pairs = arrange(self.game, board, [], {"精准狙击镜": 1})
        self.assertFalse(any(pairs.values()))
        self.assertEqual(proposed[1, 1].equips, ["坚守盾牌"])
        for bad in ({"变形同构体": 1}, {"非法道具": 1}, {"精准狙击镜": -1}, {"精准狙击镜": 1.5}):
            with self.assertRaises(ValueError):
                check_inventory(self.game, bad)

    def test_plan(self):
        with patch("http.client.HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"plan":[[1,"12,3","UP"]]}'
            plan = query({})
            self.assertEqual(placement_moves(plan, {1: (4, 8)}, {"12,3": "melee"}, {1}),
                             [dict(fromRow=4, fromCol=8, row=1, col=3, direction="up")])
            for bad in ([], plan*2, [[2,"12,3","UP"]], [[1,"9,9","UP"]], [[1,"12,3","NO"]]):
                with self.assertRaises(ValueError):
                    placement_moves(bad, {1: (4, 8)}, {"12,3": "melee"}, {1})
            response.read.return_value = b'{"fallback":"error"}'
            with self.assertRaises(ValueError):
                query({})
