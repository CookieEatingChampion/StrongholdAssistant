import unittest
import json
from pathlib import Path
from unittest.mock import patch

from weishu_app.application.battle_rank import path_cells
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

    def test_routes(self):
        data = json.loads((Path(DATA) / "route_v311.json").read_text(encoding="utf8"))
        self.assertEqual((len(data["maps"]), len(data["waves"])), (10, 13))
        for paths in data["maps"].values():
            for wave in data["waves"].values():
                for spawn in wave:
                    cells = path_cells(spawn, paths)
                    self.assertEqual(cells[-1], (4, 2))
                    self.assertGreater(len(cells), 1)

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
