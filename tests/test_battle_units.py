"""Unit matching and human review, without requiring private screenshots in CI."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtCore import Qt

from weishu_app.application.scene_advisor import advisor_text
from weishu_app.application.scene_analysis import Scene, _options, review_scene, scene_text
from weishu_app.infrastructure import battle_units as vision
from weishu_app.infrastructure.game_catalog import Game


ROOT = Path(__file__).resolve().parents[1]/'debug/screenshot/shop-themes'


class UnitTests(unittest.TestCase):
    def test_packaged_index(self):
        game = Game()
        self.assertEqual(vision.index_path().parent.parent, Path(vision.ASSETS) / 'scene')
        gallery = vision.Gallery(game, vision.index_path())
        self.assertEqual(set(game.operators) - set(gallery.ids), {'char_4169_caledo', 'char_4078_bdhkgt'})
        self.assertIsNotNone(gallery.bank(0))
        self.assertIsNotNone(gallery.bank(1))

    def test_bad_packaged_index_keeps_manual_review(self):
        game = Game()
        for error in (FileNotFoundError(), ValueError("bad archive")):
            with patch.object(np, 'load', side_effect=error), self.assertLogs('stronghold.capture'):
                self.assertIsNone(vision._available(game))

    def test_shifted_sample_and_conflicting_badge(self):
        game = Game()
        op = next(iter(game.operators.values()))
        body = np.random.default_rng(12).integers(256, size=(32, 22, 3), dtype=np.uint8)
        marker = np.zeros((20, 48, 3), dtype=np.uint8)
        shifted = np.roll(body, (2, -1), axis=(0, 1))
        self.assertLess(vision._similarity(shifted, body), .86)
        for tier in (op.tier, op.tier % 6 + 1):
            spot = vision.Spot(0, 1, 90, 100, tier, 72, 60, 10, .75)
            with (patch.object(vision, '_available', return_value=None),
                  patch.object(vision, 'classifier', return_value=None),
                  patch.object(vision, '_examples', return_value=[(op.name, body, marker, None)]),
                  patch.object(vision, 'locate_spots', return_value=[spot]),
                  patch.object(vision, '_load_rgb', return_value=np.zeros((160,180,3), dtype=np.uint8)),
                  patch.object(vision, '_descriptor', return_value=(shifted, marker))):
                units, _ = vision.read_units(game, None)
            self.assertEqual(units[0]['candidates'][0]['name'], op.name)
            self.assertEqual(units[0]['name'], op.name if tier == op.tier else '')

    def test_badge_symbols(self):
        for index, template in enumerate(vision._SYMBOLS):
            a = np.full((720,1280),25.,dtype='f')
            a[387:408,882:903] = np.where(template.reshape(21,21)>0,225,25)
            quality,tier,_,_ = vision._badge(a,892,397,5)
            self.assertGreater(quality,.90)
            self.assertEqual(tier,index+1)

    def test_elite_needs_contrast_and_both_classes(self):
        a = np.zeros((20,48,3), dtype='uint8')
        a[5:15,10:30] = 240
        b = np.flip(a,1)
        self.assertIsNone(vision._status(a,[]))
        self.assertIsNone(vision._status(a,[(True,a)]))
        self.assertIsNone(vision._status(a,[(True,a),(False,a)]))
        self.assertTrue(vision._status(a,[(True,a),(False,b)]))
        self.assertFalse(vision._status(b,[(True,a),(False,b)]))

    def test_advisor_uses_reviewed_fields_only(self):
        scene = Scene("准备 · 商店展开", 2, gold=4, upgrade=5, refresh=1,
                      cards=((1, "干员", "旅骨", 3),))
        request = dict(summary=scene.text(), units=[], shopNames=["旅骨"],
                       options=_options(scene), file="private.png", raw="private OCR")
        text = advisor_text(Game(), request)
        self.assertNotIn("private", text)
        self.assertNotIn("升本，花费", text)
        self.assertIn("刷新，花费 1，剩余 3", text)
        self.assertIn("购买右起第1格 旅骨，花费 3，剩余 1", text)
        self.assertIn("不能据此假设空场", text)
        self.assertIn("没有可匹配的本地阵容", text)

    def test_blank(self):
        self.assertEqual(list(vision.locate_spots(np.zeros((720,1280,3),'f'))),[])

    @unittest.skipUnless((ROOT/'closure/closure-shop-glow.png').exists() and vision.index_path().exists(),
                         "requires local replay assets")
    def test_tactical_glow_replay(self):
        with patch.object(vision, '_examples', return_value=[]):
            r = review_scene(Game(), QImage(str(ROOT/'closure/closure-shop-glow.png')), tactical=True)
        self.assertTrue(any("金币：11" in line for line in r["economy"]))
        by_cell = {(u["row"], u["col"]): u["name"] for u in r["units"]}
        self.assertEqual(by_cell[1, 6], "摆渡人")
        self.assertIn("待确认", r["advice"])

    @unittest.skipUnless((ROOT/'ursus/ursus-shop-glow.png').exists() and vision.index_path().exists(),
                         "requires local replay assets")
    def test_review(self):
        g = Game()
        with TemporaryDirectory() as temp, patch.object(vision,'config_dir',return_value=Path(temp)):
            for path in ('ursus/ursus-shop-normal.png','closure/closure-shop-freeze.png'):
                if (ROOT/path).exists():
                    self.assertFalse(review_scene(g,QImage(str(ROOT/path)))['units'])
            image = QImage(str(ROOT/'ursus/ursus-shop-glow.png'))
            result = review_scene(g,image)
            self.assertEqual([u['name'] for u in result['units']], ['烈夏','旅骨'])
            self.assertTrue(all(u['elite'] is None for u in result['units']))
            self.assertNotIn("png",scene_text(result))
            self.assertNotIn("candidates",scene_text(result))
            choice = dict(row=-1,col=9,name='旅骨',elite=False)
            self.assertEqual(vision.save_corrections(g,image,[choice]),1)
            with (patch.object(vision,'_available',return_value=None),
                  patch.object(vision,'classifier',return_value=None)):
                units,available = vision.read_units(g,image)
                self.assertFalse(available)
                self.assertEqual(units[-1]['name'],'旅骨')
                self.assertIsNone(units[-1]['elite'])
            with self.assertRaises(ValueError):
                vision.save_corrections(g,image,[dict(choice,col=100)])
            scaled = image.scaledToHeight(900,Qt.SmoothTransformation)
            self.assertIn("旅骨",scene_text(review_scene(g,scaled)))


if __name__ == '__main__':
    unittest.main()
