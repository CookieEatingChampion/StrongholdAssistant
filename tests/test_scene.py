"""场面识别回归。可选离线回放仅使用本地已有样本。"""
import json
from pathlib import Path
import unittest

from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtCore import Qt

from weishu_app.application.scene_analysis import Scene, analyze_scene, _roman_level
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.shop_themes import _nodes

ROOT = Path(__file__).resolve().parents[1] / "debug/screenshot/shop-themes"


class SceneTests(unittest.TestCase):
    def test_levels(self):
        for theme in ("original", "closure", "ursus"):
            for level in (1, 2, 3, 4, 5, 6):
                f = QImage(1280, 720, QImage.Format_RGB888)
                f.fill(Qt.white if theme == "closure" else Qt.black)
                painter = QPainter(f)
                color = QColor("black" if theme == "closure" else "white")
                x, y, _, h = _nodes()["Scene" + theme.title() + "Numeral"]["roi"]
                for dy in range(h):
                    d = round(10 * dy / h)
                    bars = {1:[30], 2:[23,37], 3:[16,30,44], 4:[10,26+d,50-d],
                            5:[18+d,42-d], 6:[10+d,34-d,50]}[level]
                    for b in bars:
                        painter.fillRect(x+b-3,y+dy,6,1,color)
                painter.end()
                self.assertEqual(_roman_level(f,theme,225),level,(theme,level))

    def test_bond_color(self):
        import numpy as np
        from weishu_app.application.scene_analysis import _activation
        icon = np.zeros((17,22,3), dtype=np.uint8)
        self.assertIsNone(_activation(icon))
        icon[:8] = 120
        self.assertFalse(_activation(icon))
        icon[:8] = (210, 165, 55)
        self.assertTrue(_activation(icon))

    @unittest.skipUnless((ROOT/"closure/closure-shop-glow.png").exists(), "无流光样本")
    def test_bond_layers_and_activation(self):
        from weishu_app.application.scene_analysis import review_scene
        result = review_scene(Game(), QImage(str(ROOT/"closure/closure-shop-glow.png")))
        bonds = {b["name"]: (b["active"], b["stacks"]) for b in result["bonds"]}
        self.assertEqual(bonds["灵巧"], (True, 10))
        self.assertEqual(bonds["不屈"], (True, 2))
        self.assertEqual(bonds["坚守"], (False, 2))
        self.assertEqual(bonds["迅捷"], (False, 0))
        self.assertNotIn("价格", result["summary"])

    def test_unknown(self):
        self.assertIn("待确认", Scene("未知", None).text())
        frame = QImage(1280,720,QImage.Format_RGB888)
        frame.fill(Qt.black)
        result = analyze_scene(Game(),frame)
        self.assertIsNone(result.gold)
        self.assertFalse(result.cards)
        self.assertIsNone(result.theme)

    @unittest.skipUnless((ROOT/"samples.json").is_file(), "无本机调试截图")
    def test_local_replay(self):
        game = Game()
        rois = {s["file"]:s["roi"] for s in json.loads((ROOT/"samples.json").read_text(encoding="utf-8"))}
        for filename, expected in {
            "closure-shop-compact":(6,4,7,False,5),
            "closure-shop-freeze":(4,3,5,True,4),
            "original-shop-normal":(7,3,4,False,5),
            "original-shop-freeze":(0,6,None,True,4),
            "ursus-shop-normal":(6,1,1,False,4),
            "ursus-shop-freeze":(0,3,5,True,5),
        }.items():
            theme = filename.split("-")[0]
            path = ROOT/theme/(filename+".png")
            if not path.exists():
                continue
            image = QImage(str(path))
            if path.name in rois and "compact" not in path.name:
                image = image.copy(*rois[path.name])
            scene = analyze_scene(game,image)
            self.assertEqual(scene.theme,theme)
            self.assertEqual((scene.gold,scene.level,scene.upgrade,scene.frozen,len(scene.cards)),expected,filename)
            self.assertTrue(all(price is not None for _,_,_,price in scene.cards))
            self.assertEqual(scene.refresh,1)
            self.assertNotIn("debug",scene.text())


if __name__ == "__main__":
    unittest.main()
