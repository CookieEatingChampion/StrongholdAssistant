"""Offline checks for PC actions. No game connection or mouse input."""
import unittest
from unittest.mock import patch

from PySide6.QtGui import QImage, QPainter

from weishu_app.infrastructure import reverse_points as points
from weishu_app.infrastructure.shop_themes import RESOURCE


class ReversePointTests(unittest.TestCase):
    def frame(self):
        image = QImage(1280, 720, QImage.Format_RGB32)
        image.fill(0xff303030)
        painter = QPainter(image)
        icon = QImage(str(RESOURCE / "image/scene/OriginalNormal.png"))
        painter.drawImage(982, 436, icon)
        painter.end()
        return image

    def test_right_anchored(self):
        frame = self.frame()
        self.assertEqual(points.locate(frame, "refresh", 0)["start"], (1198, 460))
        self.assertEqual(points.locate(frame, "buy", 1)["start"], (1014, 604))
        self.assertEqual(points.locate(frame, "buy", 6)["start"], (204, 604))
        with self.assertRaises(ValueError):
            points.locate(frame, "buy", 7)
        frame.fill(0xff303030)
        with self.assertRaises(ValueError):
            points.locate(frame, "refresh", 0)

    def test_coin_and_sale(self):
        frame = self.frame()
        with patch.object(points, "_bench", return_value=(460, 466)):
            with self.assertRaises(ValueError):
                points.locate(frame, "equip", 3)
            painter = QPainter(frame)
            coin = QImage(str(points.Path(points.ASSETS) / "equip/盟约之币.png"))
            painter.drawImage(700, 390, coin.scaledToHeight(42, points.Qt.SmoothTransformation))
            painter.end()
            drag = points.locate(frame, "equip", 3)
            self.assertEqual(drag["end"], (460, 466))
            self.assertLessEqual(abs(drag["start"][0]-721), 2)
            self.assertLessEqual(abs(drag["start"][1]-415), 2)
            sale = points.locate(frame, "sell", 3)
            self.assertEqual(sale["start"], drag["end"])
            self.assertEqual(sale["end"], (1188, 609))
        with self.assertRaises(ValueError):
            points.locate(frame, "sell", 3)


if __name__ == "__main__":
    unittest.main()
