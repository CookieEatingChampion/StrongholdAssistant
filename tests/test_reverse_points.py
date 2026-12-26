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

    def test_reward_bench_waits_for_rightmost_badge(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720,1280,3), dtype="uint8")
        tiers = {9:5,8:2,7:5,6:2,5:2,3:5,2:3,0:6}
        partial = [Badge(x,404,tier,.85,11) for x,tier in [(693,5),(451,2),(531,2),(774,3)]]
        with self.assertRaises(points.BenchNotReady):
            points._bench(rgb, 0, tiers, partial)
        # Another tier VI at the opposite end must not hijack the pending sale.
        with self.assertRaises(points.BenchNotReady):
            points._bench(rgb, 0, tiers | {9:6}, partial+[Badge(209,404,6,.86,11)])
        settled = partial + [Badge(x,404,tier,.85,11) for x,tier in [(209,5),(289,2),(370,5),(935,6)]]
        self.assertEqual(points._bench(rgb, 0, tiers, settled), (9,(966,461)))

    def test_coin_grid_restart_and_removal(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720,1280,3), dtype="uint8")
        right = [Badge(767,333,1,.93,13), Badge(845,333,1,.88,13)]
        left = [Badge(535,333,1,.90,13), Badge(612,333,1,.88,13)]
        def coin_cell(rgb, markers, items):
            return points._equipment_cell(rgb, markers, items, "盟约之币")

        coins = [dict(col=i,name="盟约之币",tier=1) for i in [0,1]]
        with patch.object(points, "_item_template", side_effect=AssertionError("coin template")):
            for markers in [right, left, right]:
                expected = 872.5 if markers == right else 640
                self.assertEqual(coin_cell(rgb,markers,coins),(expected,401))
            self.assertEqual(coin_cell(rgb,right[:1],coins[1:]),(795,401))
            self.assertEqual(coin_cell(rgb,right[1:],coins[:1]),(872.5,401))
            with self.assertRaisesRegex(ValueError, "尚未同步槽位"):
                coin_cell(rgb,right,[])
        # Reproduce the previous obscured coin next to a visible ID badge.
        tag = dict(col=4,name="随身身份牌",tier=1)
        dy, dx, ref = points._item_template(tag["name"],54)
        rgb[407+dy,640+dx] = ref
        self.assertEqual(coin_cell(rgb,left,[dict(coins[0],col=5),tag]), (562.5,401))
        with self.assertRaisesRegex(ValueError, "尚未同步槽位"):
            coin_cell(rgb,left,[tag])

        mixed = [dict(coins[0],col=5),tag]
        self.assertEqual(points._equipment_cell(rgb,left,mixed,"随身身份牌"),(640,401))

    def test_mirrored_coin_glove_and_covered_card(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        items = [dict(col=0,name="盟约之币",tier=1),dict(col=2,name="灵巧涡轮手套",tier=2),
                 dict(col=4,name="随身身份牌",tier=1)]
        anchors = [Badge(x,333,t,.90,13) for x,t in [(535,1),(690,2),(845,1)]]
        dy, dx, ref = points._item_template("随身身份牌",46)
        top = dy <= -8
        for card, coin in [(872.5,562.5),(562.5,872.5)]:
            rgb = np.zeros((720,1280,3), dtype="uint8")
            rgb[407+dy[top],round(card)+dx[top]] = ref[top]
            for item, x in zip(items,(coin,717.5,card)):
                self.assertEqual(points._equipment_cell(rgb,anchors,items,item["name"],item["col"]),(x,401))

    def test_obscured_identity_badges_on_each_side_of_recipient(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        bench = [Badge(x,405,t,.9,13) for x,t in [(370,5),(289,2),(451,3),(532,2),(774,2),(854,2),(935,2)]]
        right = [Badge(767,333,1,.93,13),Badge(845,333,1,.88,13)]
        tiers = {9:4,8:2,7:5,6:3,5:2,2:2,1:2,0:2}
        tags = [dict(col=i,name="随身身份牌",give=i==0,tier=1) for i in [0,1]]
        with patch.object(points, "_item_template", side_effect=AssertionError("covered badge icon")):
            for markers, items, start in [(right,tags,(872,401)),(right[:1],tags[:1],(795,401)),
                                          (right[1:],tags[:1],(872,401))]:
                with patch.object(points,"scan",return_value=bench+markers):
                    gesture = points.locate(self.frame(),"give",1,tiers,[(-1,1,2)],items)
                    self.assertEqual(gesture["start"],start)
                    self.assertEqual(gesture["end"],(937,608))
                    self.assertEqual(gesture["benchColumn"],8)

    def test_dual_coin_swipe_uses_rightmost_bench_target(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        badges = [Badge(x,y,t,.9,13) for x,y,t in [(767,333,1),(845,333,1),(370,404,5),
                  (935,404,3),(289,405,2),(451,405,3),(532,405,2)]]
        coins = [dict(col=i,name="盟约之币",tier=1) for i in (0,1)]
        with patch.object(points,"scan",return_value=badges):
            gesture = points.locate(self.frame(),"equip",0,{9:4,8:2,7:5,6:3,5:2,0:3},[(-1,0,3)],coins)
            self.assertEqual(gesture["start"],(872,401))
            self.assertEqual(gesture["end"],(1036,608))

    def test_obscured_gear_uses_centres_without_templates(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720,1280,3), dtype="uint8")
        glove = dict(col=0,name="灵巧涡轮手套",tier=2,give=True)
        scope = dict(col=1,name="精准狙击镜",tier=3,give=True)
        hammer = dict(col=2,name="战栗维式重锤",tier=2,discard=True)
        anchors = [Badge(845,333,2,.88,13),Badge(767,333,3,.93,13)]
        with patch.object(points, "_item_template", side_effect=AssertionError("unexpected template")):
            for item, x in [(glove,872.5),(scope,795)]:
                self.assertEqual(points._equipment_cell(rgb,anchors,[item],item["name"],item["col"]),(x,401))
                self.assertEqual(points._equipment_cell(rgb,anchors,[glove,scope,hammer],item["name"],item["col"]),(x,401))
            # The hammer's own marker is hidden, the neighbours determine its slot.
            self.assertEqual(points._discard_cell(rgb,anchors,[glove,scope,hammer],2),(717.5,401))
            for item, x in [(glove,872),(scope,795)]:
                with patch.object(points,"scan",return_value=[*anchors,Badge(935,405,3,.9,13)]):
                    loose = [dict(glove,give=item == glove),dict(scope,give=item == scope)]
                    gesture = points.locate(self.frame(),"give",0,{0:3},[(-1,0,3)],loose)
                    self.assertEqual(gesture["start"],(x,401))
                    self.assertEqual(gesture["end"],(1036,608))

    def test_equipment_instance_safety(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720,1280,3), dtype="uint8")
        markers = [Badge(535,333,2,.9,13),Badge(612,333,2,.9,13)]
        old = dict(col=4,name="战栗维式重锤",tier=2,discard=False)
        new = dict(old,col=5,discard=True)
        with self.assertRaises(ValueError):
            points._discard_cell(rgb,markers,[old,new],5)
        with self.assertRaises(ValueError):
            points._discard_cell(rgb,markers,[old,new],4)
        with self.assertRaises(ValueError):
            points._discard_cell(rgb,markers,[dict(new,name="灵巧涡轮手套")],5)
        with self.assertRaises(ValueError):
            points._equipment_cell(rgb,markers,[old,new],"精准狙击镜",4)

    def test_reward_discard(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        import numpy as np
        rgb = np.zeros((720, 1280, 3), dtype="uint8")
        for name, tier in [("谢拉格不融冰", 4), ("战栗维式重锤", 2), ("坚固维式重锤", 3),
                           ("加速维式重锤", 3), ("灼燃维式重锤", 4), ("电流维式重锤", 5)]:
            rgb.fill(0)
            dy, dx, ref = points._item_template(name, 54)
            rgb[407+dy, 718+dx] = ref
            loose = [dict(col=0, name=name, tier=tier, discard=True)]
            badges = [Badge(690, 333, tier, .91, 11)]
            self.assertEqual(points._discard_cell(rgb, badges, loose, 0), (717.5, 401))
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

    def test_deploy_reserve_to_empty_field(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        badges = [Badge(612,164,2,.90,11), Badge(680,164,6,.83,11), Badge(208,405,5,.92,11)]
        field = {(1,3):2, (1,4):6}
        with patch.object(points, "scan", return_value=badges):
            gesture = points.locate(self.frame(), "deploy", 0, {0:5}, [(-1,0,5)], [], field, [2,4])
            self.assertEqual(gesture["start"], (239,462))
            self.assertEqual(gesture["end"], (726,341))
            for dest in ([1,3], [4,1], None):
                with self.assertRaises(ValueError):
                    points.locate(self.frame(), "deploy", 0, {0:5}, [(-1,0,5)], [], field, dest)
        with self.assertRaises(ValueError):
            points._deploy(1280, [1,2], [], field)

    def test_discard_new_greyy_gear(self):
        import numpy as np
        from weishu_app.infrastructure.scene_geometry import Badge
        for name, tier in [("灵巧涡轮手套",2),("精准狙击镜",3)]:
            gear = [dict(col=0, name=name, tier=tier, discard=True)]
            self.assertEqual(points._discard_cell(np.zeros((720,1280,3)), [Badge(845,333,tier,.9,11)], gear, 0), (872.5,401))

    def test_field_and_non_swire(self):
        from weishu_app.infrastructure.scene_geometry import Badge
        badges = [Badge(612,164,2,.90,11), Badge(680,164,6,.83,11)]
        with patch.object(points, "scan", return_value=badges), patch.object(points, "_equipment_cell", return_value=(718,376)):
            gesture = points.locate(self.frame(), "equip", 3, {}, [(1,3,2)], [], {(1,3):2, (1,4):6})
            self.assertEqual(gesture["end"], (640,280))
            with self.assertRaises(ValueError):
                points.locate(self.frame(), "equip", 3, {}, [], [])

    def test_coin_and_sale(self):
        frame = self.frame()
        with patch.object(points, "_bench", side_effect=lambda rgb, slot, tiers, badges, eligible: (slot, (460, 466))):
            with self.assertRaises(ValueError):
                points.locate(frame, "equip", 3)
            loose = [dict(col=3, name="盟约之币")]
            from weishu_app.infrastructure.scene_geometry import Badge
            with patch.object(points, "scan", return_value=[Badge(690,333,1,.91,13)]):
                drag = points.locate(frame, "equip", 3, loose=loose)
            self.assertEqual(drag["end"], (442, 608))
            self.assertEqual(drag["start"], (718, 401))
            wide = frame.scaled(1600, 900, points.Qt.IgnoreAspectRatio, points.Qt.SmoothTransformation)
            with patch.object(points, "scan", return_value=[Badge(690,333,1,.91,13)]):
                scaled = points.locate(wide, "equip", 9, loose=loose)
            self.assertEqual(scaled["start"], (897, 501))
            self.assertEqual(scaled["end"], (1295, 760))
            sale = points.locate(frame, "sell", 3)
            self.assertEqual(sale["start"], (460, 466))
            self.assertEqual(sale["end"], (1188, 609))
        with self.assertRaises(ValueError):
            points.locate(frame, "sell", 3)


if __name__ == "__main__":
    unittest.main()
