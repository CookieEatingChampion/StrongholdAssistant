"""Scene classifier policy and recovery. No user images or external weights required."""
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np

from weishu_app.application.scene_analysis import _unit_text
from weishu_app.application.tactics import recommend_turn
from weishu_app.application.scene_analysis import Scene
from weishu_app.infrastructure import battle_units as vision, scene_classifier as model
from weishu_app.infrastructure.game_catalog import Game


class SceneClassifierTests(unittest.TestCase):
    spot = vision.Spot(-1, 9, 100, 160, 3, 82, 67, 62, .92)
    tiers = {"甲": 3, "乙": 3, "丙": 2}
    strong = [("甲", .72), ("乙", .48)]
    weak = [("甲", .52), ("乙", .48)]

    def decide(self, ranked, prediction, *, compact=False, stacked=False, sample=False, conflict=False):
        return vision._decide(self.spot, ranked, conflict, prediction, self.tiers,
                              compact, stacked, sample)

    def test_model_recovers_weak_template_and_respects_conflicts(self):
        pred = model.Prediction("乙", .92, .87, 4)
        kind, name, candidates = self.decide(self.weak, pred)
        self.assertEqual((kind, name, candidates[0][0]), ("operator", "乙", "乙"))
        self.assertEqual(self.decide(self.strong, pred)[1], "")
        self.assertEqual(self.decide(self.strong, pred, sample=True)[1], "甲")
        self.assertEqual(self.decide(self.weak, pred, conflict=True)[1], "")
        self.assertEqual(self.decide(self.weak, model.Prediction("丙", .99, .98, 4))[1], "")
        self.assertEqual(self.decide(self.weak, model.Prediction("乙", .55, .33, 2))[1], "")
        self.assertEqual(self.decide(self.weak, model.Prediction("其他赛季", .99, .98, 4)),
                         ("unknown", "", []))
        self.assertEqual(self.decide(self.strong, None)[1], "甲")

    def test_non_operator_is_not_an_operator_even_when_classifier_picks_a_name(self):
        uncertain = model.Prediction("甲", .22, .03, 2)
        for prediction in (None, uncertain):
            self.assertEqual(self.decide(self.weak, prediction, compact=True, stacked=True),
                             ("nonOperator", "", []))
            self.assertEqual(self.decide(self.weak, prediction, compact=True), ("unknown", "", []))
        self.assertEqual(self.decide(self.strong, uncertain, stacked=True, compact=True),
                         ("unknown", "", []))
        self.assertEqual(self.decide(self.strong, model.Prediction("甲", .99, .98, 4), compact=True)[1], "甲")

    def test_quantity_and_small_body_are_separate_signals(self):
        tile = np.full((112, 96, 3), 190, dtype=np.uint8)
        tile[72:104:2, 32:66] = 30
        self.assertEqual(vision._object_shape(tile), (True, False))
        tile[:16, 34:76] = 35
        for i in range(9):
            k = round(abs(i - 4) * .75)
            for x in (51 - k, 51 + k):
                tile[3+i, x:x+2] = 235
        tile[3:12, 59:62] = 235
        self.assertEqual(vision._object_shape(tile), (True, True))
        tile[32:62:2, 32:66] = 30
        self.assertEqual(vision._object_shape(tile), (False, True))

    def test_model_failure_does_not_break_review(self):
        game = Game()
        rgb = np.full((220, 220, 3), 140, dtype=np.uint8)
        with (patch.object(vision, 'classifier') as load,
              patch.object(vision, '_available') as gallery,
              patch.object(vision, '_examples', return_value=[]),
              patch.object(vision, 'locate_spots', return_value=[self.spot]),
              patch.object(vision, '_load_rgb', return_value=rgb),
              self.assertLogs("stronghold.capture")):
            load.return_value.predict.side_effect = RuntimeError("provider unavailable")
            gallery.return_value.rank.return_value = [("罗比菈塔", .86)]
            units, _ = vision.read_units(game, None)
            self.assertEqual(units[0]["name"], "罗比菈塔")

    def test_missing_or_invalid_export(self):
        with patch.object(model, "_folders", return_value=[Path("missing-model-fixture")]):
            self.assertIsNone(model.classifier())
        with (patch.object(model, "Classifier", side_effect=ValueError("bad pair")),
              self.assertLogs("stronghold.capture")):
            self.assertIsNone(model._load(Path("invalid"), (0, 0)))

    def test_advisor_and_text_ignore_items_but_keep_unknowns(self):
        unit = dict(row=-1, col=9, kind="nonOperator", name="", elite=None)
        game = Game()
        scene = Scene("准备 · 商店展开", 2, gold=4, upgrade=5, refresh=1)
        self.assertIn("疑似召唤物或道具", _unit_text([unit])[0])
        self.assertNotIn("有干员待确认", recommend_turn(game, scene, [unit]))
        unit["kind"] = "unknown"
        self.assertIn("类型待确认", _unit_text([unit])[0])
        self.assertIn("有干员待确认", recommend_turn(game, scene, [unit]))

    def test_local_onnx_cpu(self):
        engine = model.classifier()
        if engine is None:
            self.skipTest("optional local model unavailable")
        pred = engine.predict(np.zeros((112, 96, 3), np.uint8))
        self.assertIn(pred.name, set(engine.names) | {"“暴躁铁皮”"})
        self.assertTrue(0 <= pred.score <= 1)


if __name__ == "__main__":
    unittest.main()
