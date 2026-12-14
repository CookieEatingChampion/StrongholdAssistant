"""使用发布包里的 Maa 特征构造商店，不依赖本机 debug 原图。"""
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from weishu_app.infrastructure.shop_cards import detect_shop_cards, locate_shop, is_battle_frame
from weishu_app.infrastructure.shop_themes import RESOURCE, _nodes, round_theme


def sample(theme, *, battle=False):
    image = QImage(1280, 720, QImage.Format_RGB888)
    image.fill(Qt.black)
    painter = QPainter(image)

    def place(key, shift=0):
        node = _nodes()[theme + key]
        x, y, w, h = node["roi"]
        feature = QImage(str(RESOURCE / "image" / node["template"][0]))
        painter.drawImage(x + (w - feature.width()) // 2 + shift,
                          y + (h - feature.height()) // 2, feature)

    try:
        place("Round")
        if battle:
            place("Battle")
        else:
            place("Refresh")
            for shift in (0, 324):
                place("Price", shift)
                if theme == "ursus":
                    place("Tier", shift)
            place("Equipment")
    finally:
        painter.end()
    return image


class ShopThemes(unittest.TestCase):
    def test_assets(self):
        for node in _nodes().values():
            x, y, w, h = node["roi"]
            self.assertTrue(0 <= x < x + w <= 1280 and 0 <= y < y + h <= 720)
            for path in node.get("template", []):
                image = QImage(str(RESOURCE / "image" / path))
                self.assertFalse(image.isNull(), path)
                self.assertTrue(image.width() <= w and image.height() <= h)

    def test_switch(self):
        for theme in ("original", "ursus", "original"):
            frame = sample(theme)
            self.assertEqual(round_theme(frame), theme)
            for height in (720, 900, 1080):
                cards = detect_shop_cards(frame.scaledToHeight(height, Qt.SmoothTransformation))
                self.assertEqual([(c.theme, c.kind, round(c.box.x() * 1280)) for c in cards],
                                 [(theme, "equipment", 450), (theme, "operator", 774)])
            compact = QImage(1280, 720, QImage.Format_RGB888)
            compact.fill(Qt.black)
            painter = QPainter(compact)
            painter.drawImage(128, 72, frame.scaledToHeight(648, Qt.SmoothTransformation))
            painter.end()
            _, cards, scale = locate_shop(compact, pc=True)
            self.assertEqual(scale, .9)
            self.assertEqual([c.kind for c in cards], ["equipment", "operator"])
            battle = sample(theme, battle=True)
            self.assertTrue(is_battle_frame(battle))
            self.assertEqual(detect_shop_cards(battle), [])


if __name__ == "__main__":
    unittest.main()
