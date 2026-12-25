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
        self.assertEqual(points.locate(frame, "reward", 3)["start"], (690, 604))
        with self.assertRaises(ValueError):
            points.locate(frame, "reward", 4)
        self.assertEqual(points.locate(frame, "buy", 6)["start"], (204, 604))
        with self.assertRaises(ValueError):
            points.locate(frame, "buy", 7)
        frame.fill(0xff303030)
        with self.assertRaises(ValueError):
            points.locate(frame, "refresh", 0)

    @patch.object(points, "scan")
    def test_mirrored_bench(self, scan):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720, 1280, 3), dtype="uint8")
        scan.return_value = [Badge(x, 405, tier, .92, 11) for x, tier in
                             [(208,5),(289,2),(370,5),(451,3),(531,2),(935,3)]]
        tiers = {0:3, 5:2, 6:3, 7:5, 8:2, 9:5}
        self.assertEqual(points._bench(rgb, 0, tiers), (9, (966, 462)))
        self.assertEqual(points._bench(rgb, 9, {9-k:v for k,v in tiers.items()})[0], 9)
        scan.return_value = [Badge(208,405,3,.94,11), Badge(935,405,3,.92,11)]
        with self.assertRaises(ValueError):
            points._bench(rgb, 0, {0:3, 9:3})

    def test_obscured_coin(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720, 1280, 3), dtype="uint8")
        badges = [Badge(690,333,1,.91,11), Badge(767,333,2,.86,11)]
        self.assertEqual(points._coin_cell(rgb, badges, [
            dict(col=3, name="盟约之币"), dict(col=2, name="装备")]), (718, 376))
        dy, dx, ref = points._coin_template(42)
        mask = dy <= 0
        rgb[407+dy[mask],718+dx[mask]] = ref[mask]
        self.assertEqual(points._coin_cell(rgb, badges, []), (718, 376))

    def test_single_visible_coin_and_reward_discard(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720, 1280, 3), dtype="uint8")
        coin = [Badge(690, 333, 1, .91, 11)]
        self.assertEqual(points._coin_cell(rgb, coin, [dict(col=0, name="盟约之币", tier=1)]), (718, 376))
        for name, tier in [("谢拉格不融冰", 4), ("战栗维式重锤", 2), ("坚固维式重锤", 3),
                           ("加速维式重锤", 3), ("灼燃维式重锤", 4), ("电流维式重锤", 5)]:
            rgb.fill(0)
            dy, dx, ref = points._item_template(name, 54)
            rgb[407+dy, 718+dx] = ref
            loose = [dict(col=0, name=name, tier=tier, discard=True)]
            badges = [Badge(690, 333, tier, .91, 11)]
            self.assertEqual(points._discard_cell(rgb, badges, loose, 0), (718, 376))
            with self.assertRaises(ValueError):
                points._discard_cell(rgb, badges, loose*2, 0)
            with self.assertRaises(ValueError):
                points._discard_cell(rgb, badges, [dict(loose[0], discard=False)], 0)

    def test_replace_only_non_protected_icon(self):
        def panel(names):
            im = QImage(1280,720,QImage.Format_RGB32)
            im.fill(0xff303030)
            painter = QPainter(im)
            for x, name in zip((901,1141), names):
                painter.fillRect(x-100,543,200,56,points.Qt.red)
                icon = QImage(str(points.Path(points.ASSETS) / "equip" / (name+".png")))
                painter.drawImage(x-62-27,331-27,icon.scaledToHeight(54,points.Qt.SmoothTransformation))
            painter.end()
            return im
        keep, old = "精准狙击镜", "战栗维式重锤"
        for names, x in [([keep,old],1141),([old,keep],901)]:
            self.assertEqual(points.replacement_point(panel(names),[keep,old]),(x,571))
        self.assertIsNone(points.replacement_point(panel([keep,old]),[keep,"变形同构体"]))
        self.assertIsNone(points.replacement_point(panel([keep,"灵巧涡轮手套"]),[keep,"灵巧涡轮手套"]))
        self.assertIsNone(points.replacement_point(self.frame(),[keep,old]))

    def test_replacement_selected_column_only(self):
        frame = self.frame()
        left, right = (901,571), (1141,571)
        self.assertIsNone(points.replacement_confirmation_point(frame, left))
        painter = QPainter(frame)
        painter.fillRect(800,286,201,3,points.Qt.red)
        painter.fillRect(840,555,32,32,points.Qt.white)
        painter.fillRect(844,559,24,24,points.Qt.red)
        painter.end()
        self.assertIsNone(points.replacement_confirmation_point(frame, left))
        painter = QPainter(frame)
        painter.fillRect(850,569,12,5,points.Qt.white)
        painter.end()
        self.assertEqual(points.replacement_confirmation_point(frame, left), left)
        self.assertIsNone(points.replacement_confirmation_point(frame, right))
        self.assertEqual(points.replacement_confirmation_point(frame.scaled(1600,900), (1126,714)), (1126,714))

    def test_field_and_non_swire(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        badges = [Badge(612,164,2,.90,11), Badge(680,164,6,.83,11)]
        with patch.object(points, "scan", return_value=badges), patch.object(points, "_coin_cell", return_value=(718,376)):
            gesture = points.locate(self.frame(), "equip", 3, {}, [(1,3,2)], [], {(1,3):2, (1,4):6})
            self.assertEqual(gesture["end"], (640,280))
            with self.assertRaises(ValueError):
                points.locate(self.frame(), "equip", 3, {}, [], [])

    def test_coin_and_sale(self):
        frame = self.frame()
        with patch.object(points, "_bench", side_effect=lambda rgb, slot, tiers, badges, eligible: (slot, (460, 466))):
            with self.assertRaises(ValueError):
                points.locate(frame, "equip", 3)
            painter = QPainter(frame)
            coin = QImage(str(points.Path(points.ASSETS) / "equip/盟约之币.png"))
            painter.drawImage(700, 390, coin.scaledToHeight(42, points.Qt.SmoothTransformation))
            painter.end()
            drag = points.locate(frame, "equip", 3)
            self.assertEqual(drag["end"], (442, 608))
            self.assertLessEqual(abs(drag["start"][0]-721), 2)
            self.assertLessEqual(abs(drag["start"][1]-415), 2)
            wide = frame.scaled(1600, 900, points.Qt.IgnoreAspectRatio, points.Qt.SmoothTransformation)
            self.assertEqual(points.locate(wide, "equip", 9)["end"], (1295, 760))
            sale = points.locate(frame, "sell", 3)
            self.assertEqual(sale["start"], (460, 466))
            self.assertEqual(sale["end"], (1188, 609))
        with self.assertRaises(ValueError):
            points.locate(frame, "sell", 3)


if __name__ == "__main__":
    unittest.main()
