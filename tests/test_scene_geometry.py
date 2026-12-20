"""Camera fit and occupancy checks with synthetic, non-private scenes."""
import unittest
from unittest.mock import patch

import numpy as np

from weishu_app.infrastructure import battle_units as vision
from weishu_app.infrastructure.scene_geometry import Badge, Fit, fit_board, scan
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.application import scene_analysis


def paint_badge(rgb, x, y, tier=3, radius=13, body=True):
    if body:
        rgb[y+18:y+90, x+12:x+52] = np.random.default_rng(x).integers(15, 225, (72, 40, 3))
    rgb[y-radius-1:y+radius+2, x-radius-1:x+radius+2] = 220
    rgb[y-radius+1:y+radius, x-radius+1:x+radius] = 22
    strokes = vision._SYMBOLS[tier-1].reshape(21, 21, 1) > 0
    rgb[y-10:y+11, x-10:x+11] = np.where(strokes, 205, 22)


class GeometryTests(unittest.TestCase):
    points = [(520, 166), (588, 166), (655, 166), (587, 222), (659, 222), (735, 283)]

    def setUp(self):
        self.rgb = np.full((720, 1280, 3), 145, dtype='f')

    def layout(self):
        with patch.object(vision, "_load_rgb", return_value=self.rgb):
            return vision.infer_layout(vision.QImage(1280, 720, vision.QImage.Format_RGB888))

    def test_shifted_board_and_missing_border(self):
        for x, y in self.points:
            paint_badge(self.rgb, x, y)
        badges = scan(self.rgb.mean(2), vision._SYMBOLS)
        self.assertEqual(len(badges), len(self.points))
        fit = fit_board(1280, badges, False)
        self.assertEqual((fit.dx, fit.dy, fit.support), (13, 10, 6))
        self.assertIs(self.layout(), False)
        # No outer border on the final badge. The corrected grid still finds III.
        self.rgb[269:298, 721:750] = 22
        self.rgb[273:294, 725:746] = np.where(vision._SYMBOLS[2].reshape(21, 21, 1)>0, 205, 22)
        spots = list(vision.locate_spots(self.rgb))
        self.assertEqual([(s.row, s.col) for s in spots],
                         [(1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 5)])
        self.assertTrue(all(s.tier == 3 for s in spots))

    def test_left_board_with_bench_and_outlier(self):
        for x, y in [(280, 233), (356, 233), (433, 233), (267, 300), (346, 300),
                     (427, 300), (252, 373), (336, 373), (420, 373), (112, 529),
                     (968, 529), (587, 439)]:
            paint_badge(self.rgb, x, y)
        self.assertIs(self.layout(), True)
        spots = list(vision.locate_spots(self.rgb, True))
        self.assertEqual([(s.row, s.col) for s in spots],
                         [(r, c) for r in (1, 2, 3) for c in (1, 2, 3)] + [(-1, 0), (-1, 9)])

    def test_sparse_badges_do_not_realign_camera(self):
        sparse = [Badge(500, 225, 1, .9, 13), Badge(574, 225, 1, .91, 13)]
        self.assertEqual(fit_board(1280, sparse, False), Fit(False))
        for x in (507, 575, 643, 711):
            paint_badge(self.rgb, x, 156)
        self.assertIsNone(self.layout())

    def test_decorations_alone_do_not_infer_preparation(self):
        for x, y in self.points:
            paint_badge(self.rgb, x, y, body=False)
        self.assertIsNone(self.layout())
        self.assertFalse(list(vision.locate_spots(self.rgb)))

    def test_battle_precedes_layout_fallback(self):
        frame = vision.QImage(1280, 720, vision.QImage.Format_RGB888)
        frame.fill(0)
        with (patch.object(scene_analysis, "read_round", return_value=1),
              patch.object(scene_analysis, "locate_shop", return_value=(frame, [], 1.)),
              patch.object(scene_analysis, "is_battle_frame", return_value=True),
              patch.object(scene_analysis, "_bonds", return_value=()),
              patch.object(vision, "infer_layout") as infer):
            self.assertEqual(scene_analysis.analyze_scene(Game(), frame).phase, "战斗")
            infer.assert_not_called()

    def test_occluded_badge_requires_identity_before_emission(self):
        x, y = 603, 363
        self.rgb[y-76:y, x-20:x+20] = np.random.default_rng(20).integers(10, 245, (76, 40, 3))
        spots = list(vision.locate_spots(self.rgb))
        self.assertEqual([(s.row, s.col, s.tier) for s in spots], [(3, 3, 0)])
        with (patch.object(vision, "_load_rgb", return_value=self.rgb),
              patch.object(vision, "classifier", return_value=None),
              patch.object(vision, "_examples", return_value=[]),
              patch.object(vision, "_available", return_value=None)):
            self.assertEqual(vision.read_units(Game(), None)[0], [])


if __name__ == "__main__":
    unittest.main()
