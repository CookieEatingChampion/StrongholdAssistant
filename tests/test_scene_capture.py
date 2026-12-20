"""Deterministic replay. No live window, emulator, external app or network."""
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from PySide6.QtGui import QImage
from weishu_app.application import scene_analysis as review
from weishu_app.application import scene_capture as capture
from weishu_app.infrastructure import liuxing_scene as engine
from weishu_app.infrastructure.scene_geometry import Badge, Fit


class SceneCaptureTests(unittest.TestCase):
    def setUp(self):
        self.first = Mock(spec=QImage)
        self.first.isNull.return_value = False
        self.first.height.return_value = 720
        self.first.width.return_value = 1280
        self.first.size.return_value = (1280, 720)
        self.second = Mock(spec=QImage)
        self.second.size.return_value = (1280, 720)
        self.open = capture.ShopState("closure", .9, True)
        self.closed = capture.ShopState("closure", .9, False)
        self.read = Mock(return_value=self.first)
        self.click = Mock()
        for name, value in (("sleep", None), ("is_battle_frame", False), ("_board_sample", 1.)):
            p = patch.object(capture, name, return_value=value)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def replay(self, states, ticks=()):
        with patch.object(capture, "shop_state", side_effect=states), patch.object(
                capture, "monotonic", side_effect=ticks):
            return capture.capture_board(self.first, self.read, self.click, "board.png", "shop.png")

    def test_passive_states(self):
        for state in (self.closed, None, self.open):
            self.is_battle_frame.return_value = state == self.open
            self.assertFalse(self.replay([state])["paired"])
        self.click.assert_not_called()
        self.read.assert_not_called()

    def test_compact_save_before_click_stale_then_moving_then_stable(self):
        def check(x, y):
            self.first.save.assert_called_once_with("shop.png", "PNG")
            self.assertEqual((x, y), (1192, 675))
        self.click.side_effect = check
        self.read.side_effect = [self.first, self.first, self.second, self.second, self.second]
        self._board_sample.side_effect = [1., 30., 31.]
        result = self.replay([self.open]*3+[self.closed]*3, [0., .1, .2, .4, .6, .7, .9])
        self.assertTrue(result["paired"])
        self.click.assert_called_once()
        self.second.save.assert_called_once_with("board.png", "PNG")

    def test_change_before_click_and_save_failure(self):
        self.assertFalse(self.replay([self.open, self.closed])["paired"])
        self.first.save.return_value = False
        with self.assertRaisesRegex(RuntimeError, "无法记录商店"):
            self.replay([self.open])
        self.click.assert_not_called()

    def test_no_blind_second_toggle_on_timeout(self):
        self.assertFalse(self.replay([self.open]*3, [0., .1, 4.1])["paired"])
        self.click.assert_called_once()
        self.first.save.assert_called_with("board.png", "PNG")

    def test_lost_device(self):
        self.click.side_effect = RuntimeError("设备切换")
        result = self.replay([self.open]*2)
        self.assertFalse(result["paired"])
        self.assertIn("设备切换", result["captureNote"])
        self.click.assert_called_once()

    def test_pair_turn_and_economy(self):
        image = QImage(1280, 720, QImage.Format_RGB32)
        image.fill(0)
        board = review.Scene("准备 · 商店收起", 4, "closure")
        for turn in (4, 5):
            shop = review.Scene("准备 · 商店展开", turn, "closure", 7, 3, 4, 1, 2, False,
                                ((1, "干员", "测试", 2),))
            with patch.object(review, "analyze_scene", side_effect=[board, shop]), patch.object(
                    review, "_field_units", return_value=([], "场上")), patch(
                    "weishu_app.application.tactics.recommend_turn", return_value="ok") as advise:
                result = review.review_scene(None, image, shop_image=image, tactical=True)
            self.assertTrue(result["collapsed"])
            self.assertEqual(result["ready"], True)
            self.assertEqual(advise.call_args.args[1].gold, 7 if turn == 4 else None)
            if turn == 4:
                self.assertEqual(result["shop"]["cards"], shop.cards)
                self.assertIn("测试", result["economy"][-1])
            else:
                self.assertNotIn("shop", result)
                self.assertIn("未合并", result["note"])


class FieldTests(unittest.TestCase):
    def test_mask_preserves_last_row_and_coordinates(self):
        image = QImage(1280, 720, QImage.Format_RGB32)
        image.fill(0xffffffff)
        with patch.object(engine, "scan", return_value=[
                Badge(600, 354, 3, .9, 12), Badge(700, 435, 6, .9, 12)]):
            field, _, _ = engine.crop_field(image, image, 1.)
        self.assertEqual(field.size(), image.size())
        self.assertEqual(field.pixelColor(600, 435).red(), 255)
        for x, y in ((700, 435), (620, 530), (830, 681)):
            self.assertEqual(field.pixelColor(x, y).red(), 32)
            self.assertEqual(image.pixelColor(x, y).red(), 255)

    def test_keep_pending_unfilled_and_drop_equipment(self):
        game = SimpleNamespace(operators={str(i): SimpleNamespace(name=n)
                                          for i, n in enumerate(("甲", "乙", "丙"))})
        def match(x, y):
            return dict(anchor=dict(centerX=x*1.5, centerY=y*1.5, colorTier=4), operator="id",
                        score=.62, identityTop3=[dict(name="甲", score=.92, presetOperatorId="id")])
        matches = [match(x, 148) for x in (400, 480, 560)] + [match(640, 435)]
        data = dict(matches=matches, cards=[dict(operatorId="id", text=["", "", "甲", "状态待确认"])],
                    accepted=[dict(id="id", score=62)],
                    identities=[dict(anchor=matches[0]["anchor"], name="乙", status="pending", form="elite"),
                                dict(anchor=matches[1]["anchor"], name="丙", status="accepted", fusedScore=.51, form="normal")])
        grid = [(0, i+1, 0, 0, 400+i*80, 148) for i in range(4)]
        units = engine.map_units(game, data, 1280, grid, Fit(True), 1.)
        self.assertEqual([u["name"] for u in units], ["", "丙", "甲"])
        self.assertEqual([u["elite"] for u in units], [True, False, None])
        self.assertEqual(units[0]["kind"], "unknown")
        self.assertTrue(all(u["row"] == 0 for u in units))

    def test_bench_keeps_empty_slots_and_duplicate_operators(self):
        image = QImage(1280, 720, QImage.Format_RGB32)
        image.fill(0xffffffff)
        bench = engine.crop_bench(image)
        for y, value in [(90, 255), (213, 32), (430, 32), (523, 255)]:
            self.assertEqual(bench.pixelColor(500, y).red(), value)
        game = SimpleNamespace(operators={"a": SimpleNamespace(name="甲")})
        anchors = [dict(centerX=x*1.5, centerY=y*1.5) for x, y in
                   [(610, 213), (895, 430), (808, 523), (1008, 523)]]
        data = dict(matches=[dict(anchor=a, operator=None, score=.5, identityTop3=[]) for a in anchors],
                    cards=[], accepted=[], identities=[dict(anchor=a, name="甲", status="accepted",
                    fusedScore=.55, form="normal") for a in anchors])
        units = engine.map_units(game, data, 1280, [], Fit(True), 1., bench=True)
        self.assertEqual([(u["row"], u["col"], u["name"]) for u in units],
                         [(-1, 7, "甲"), (-1, 9, "甲")])

    def test_unknown_name_still_has_form(self):
        game = SimpleNamespace(operators={})
        match = dict(anchor=dict(centerX=900, centerY=222), operator=None,
                     score=.5, form="elite", identityTop3=[])
        data = dict(matches=[match], cards=[], accepted=[], identities=[])
        unit, = engine.map_units(game, data, 1280, [(0, 1, 0, 0, 600, 148)], Fit(True), 1.)
        self.assertTrue(unit["elite"])
        self.assertEqual(unit["name"], "")
        self.assertNotIn("externalName", unit)

    def test_final_confirmed_card_overrides_initial_form(self):
        game = SimpleNamespace(operators={"a": SimpleNamespace(name="甲")})
        match = dict(anchor=dict(centerX=900, centerY=222), operator="a", score=.52,
                     form="normal", identityTop3=[])
        card = dict(operatorId="a", text=["", "", "甲", "已识别", "", "", "精锐"])
        data = dict(matches=[match], cards=[card], accepted=[dict(id="a", score=52)], identities=[])
        unit, = engine.map_units(game, data, 1280, [(0, 1, 0, 0, 600, 148)], Fit(True), 1.)
        self.assertTrue(unit["elite"])
