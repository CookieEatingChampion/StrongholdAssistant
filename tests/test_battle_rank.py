import unittest
import json
from pathlib import Path
from unittest.mock import patch

from weishu_app.application.battle_rank import footprint, path_cells
from weishu_app.application.stack_solver import solve
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import turn_stack_upper_bound, warfarin_facing
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.paths import DATA


class BattleTests(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        ids = {o.name: o.charId for o in self.game.operators.values()}
        self.units = [Placement(ids[n], 1, i+3, elite=True)
                      for i, n in enumerate(["空弦", "华法琳", "渡桥"])]

    def run_plan(self, compare=False):
        return solve(self.game, "act3autochess_m11", self.units,
                     seconds=1, locked=True, compare_model=compare)

    def test_live_wave(self):
        from weishu_app.application.battle_rank import resolve_preview
        data = json.loads((Path(DATA)/"route_v311.json").read_text(encoding="utf8"))
        self.assertEqual(resolve_preview(data, 8, [])[0], "h01")
        self.assertEqual(resolve_preview(data, 13, [])[0], "h06")
        self.assertIsNone(resolve_preview(data, 14, [])[0])
        entry = dict(index=0, count=2, id="enemy_1422_lrsldr")
        for bad in ([entry, entry], [dict(entry,index=30)], [dict(entry,id="unknown")],
                    [dict(entry,id="enemy_1005_yokai")]):
            self.assertIsNone(resolve_preview(data, 5, bad)[0])
        key, note = resolve_preview(data, 5, [entry])
        self.assertEqual(len(data["waves"][key]), 1)
        self.assertEqual(data["waves"][key][0]["interval"], 7.5)
        self.assertIn("地面 2 / 飞行 0", note)
        def plan(flexible):
            return solve(self.game, "act3autochess_m11", self.units, seconds=1,
                         live_wave=[entry], flexible=flexible, priority="远见")
        strict, balanced = plan(False), plan(True)
        self.assertEqual(strict["priorityScore"], balanced["priorityScore"])
        self.assertGreaterEqual(balanced["score"], .95 * strict["score"])
        board = {(m["row"], m["col"]): Placement(self.units[m["fromCol"]-3].charId,
                 m["row"], m["col"], elite=True, dir=m["direction"]) for m in balanced["moves"]}
        self.assertEqual(turn_stack_upper_bound(self.game, board)["total"], balanced["score"])

    def test_routes(self):
        data = json.loads((Path(DATA) / "route_v311.json").read_text(encoding="utf8"))
        self.assertEqual((len(data["maps"]), len(data["waves"])), (10, 13))
        for paths in data["maps"].values():
            for wave in data["waves"].values():
                for spawn in wave:
                    cells = path_cells(spawn, paths)
                    self.assertEqual(cells[-1], (4, 2))
                    self.assertGreater(len(cells), 1)

    def test_contrail_uses_skill_range_on_single_lane(self):
        cid = "char_4165_ctrail"
        stage = "act3autochess_m03"
        cell = (3, 6)
        for elite in (False, True):
            with self.subTest(elite=elite):
                unit = Placement(cid, *cell, elite=elite)
                result = solve(self.game, stage, [unit], seconds=1, locked=True,
                               pin={"row": cell[0], "col": cell[1]}, wave="05")
                self.assertEqual(result["moves"][0]["direction"], "right")
        # Confirm the reference grid actually reaches the route below her when facing right.
        op = self.game.operators[cid]
        self.assertNotIn((4, 8), footprint(op, *cell, "right"))
        self.assertIn((4, 8), footprint(op, *cell, "right", op.battle_skill_range["base"]["cells"]))

    def test_vertical_approach_and_support(self):
        ops = {o.name: o for o in self.game.operators.values()}
        names = "薇薇安娜 薇薇安娜 佩佩 纯烬艾雅法拉 空弦 华法琳 霍尔海雅 华法琳 艾雅法拉".split()
        units = [Placement(ops[n].charId, 4, i+2, elite=i not in (5,8), bench=i == 8)
                 for i,n in enumerate(names)]
        plan = solve(self.game, "act3autochess_m05", units, inventory={"莱塔尼亚小鼓": 1})
        self.assertEqual(plan["score"], 638)
        moves = {names[m["fromCol"]-2]: m for m in plan["moves"]}
        self.assertEqual(moves["佩佩"]["direction"], "down")

        def reach(name):
            m = moves[name]
            return footprint(ops[name], m["row"], m["col"], m["direction"])

        for name in ("纯烬艾雅法拉", "空弦"):
            self.assertTrue(reach(name) & reach("佩佩"), name)

    def test_pepe_at_merge_or_lower_lane(self):
        ids = {o.name: o.charId for o in self.game.operators.values()}
        names = "薇薇安娜 薇薇安娜 佩佩 纯烬艾雅法拉 空弦 华法琳 霍尔海雅 华法琳 艾雅法拉".split()
        units = [Placement(ids[n], 4, i+2, elite=i not in (5, 8), bench=i == 8)
                 for i,n in enumerate(names)]
        for stage, label, row in [("m06", "单路汇流", 4), ("m11", "双路分防", 3)]:
            with self.subTest(stage=stage):
                plan = solve(self.game, "act3autochess_" + stage, units, inventory={"莱塔尼亚小鼓": 1})
                self.assertEqual(plan["score"], 638)
                self.assertIn(label, plan["battleHint"])
                by_source = {m["fromCol"]: m for m in plan["moves"]}
                self.assertEqual((by_source[4]["row"], by_source[4]["col"]), (row, 7))
                self.assertEqual(by_source[4]["transfer"], "莱塔尼亚小鼓")
                if stage == "m11":
                    self.assertIn("下路 3 / 上路 1", plan["battleHint"])
                self.assertNotEqual(by_source[8]["direction"], "left")

    @patch("weishu_app.application.battle_rank.model_score", side_effect=range(5))
    def test_equal_stack(self, model):
        local = self.run_plan()
        model.assert_not_called()
        result = self.run_plan(True)
        self.assertEqual(result["moves"], local["moves"])
        self.assertNotEqual(result["moves"], result["alternative"]["moves"])
        for plan in [result, result["alternative"]]:
            board = {(m["row"], m["col"]): Placement(self.units[m["fromCol"]-3].charId,
                      m["row"], m["col"], elite=True, dir=m["direction"]) for m in plan["moves"]}
            self.assertFalse(warfarin_facing(self.game, board))
            self.assertEqual(turn_stack_upper_bound(self.game, board, [], None)["total"], local["score"])
            self.assertLessEqual(plan["estimate"], local["score"])
            self.assertGreater(plan["fight"], 0)

    @patch("weishu_app.application.battle_rank.model_score", side_effect=TimeoutError())
    def test_offline(self, model):
        plan = self.run_plan(True)
        self.assertIn("保留本地方案", plan["battleNote"])
        self.assertNotIn("alternative", plan)
        self.assertEqual(plan["moves"], self.run_plan()["moves"])
