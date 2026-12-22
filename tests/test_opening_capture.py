"""Opening capture tests use synthetic HUD signatures and no game input."""
import unittest
from unittest.mock import Mock, patch

from PySide6.QtGui import QImage

from weishu_app.application import opening_capture as capture
from weishu_app.application import opening_marks as marks
from weishu_app.application.scene_capture import ShopState
from weishu_app.infrastructure import capture_devices as devices


def frame(*parts):
    image = QImage(336, 189, QImage.Format.Format_RGB32)
    image.fill(0xff202020)
    for x, y, rows in parts:
        for j, row in enumerate(rows):
            for i, value in enumerate(row):
                image.setPixel(x+i, y+j, 0xff000000 + int(value)*26*0x010101)
    return image


class OpeningCaptureTests(unittest.TestCase):
    def setUp(self):
        self.ready = frame((150, 2, marks.REST), (297, 27, marks.READY), (80, 4, marks.DETAILS))
        self.panel = frame((309, 5, marks.CLOSE), (5, 32, marks.CORE), (4, 88, marks.EXTRA))
        self.click = Mock()

    def test_pc_denied_then_read_only_at_1600x900(self):
        ready, panel = (image.scaled(1600, 900) for image in (self.ready, self.panel))
        session = devices.CaptureSession()
        session._reader = Mock(return_value=ready)
        window = Mock(hwnd=12, class_name="UnityWndClass", window_name="明日方舟")
        with (patch.object(session, "capture_with_source", return_value=(ready, 12, "FramePool")) as source,
              patch("maa.toolkit.Toolkit.find_desktop_windows", return_value=[window]),
              patch.object(devices, "client_size", return_value=(1600, 900)),
              patch.object(devices.ctypes, "WinDLL", create=True) as dll,
              patch.object(devices.ctypes, "get_last_error", return_value=5, create=True),
              patch.object(devices.ctypes, "WinError", return_value=PermissionError(), create=True),
              patch.object(QImage, "save", return_value=True) as save):
            post = dll.return_value.PostMessageW
            post.return_value = 0

            def probe(passive):
                return session.capture_scene(devices.CaptureDevice.PC, "output.png",
                                             opening=True, panel_only=passive)

            denied = probe(False)
            self.assertTrue(denied["panelOnly"])
            self.assertIn("WinError 5", denied["captureNote"])
            self.assertEqual(probe(True)["width"], 0)
            source.return_value = (panel, 12, "FramePool")
            self.assertEqual(probe(True)["width"], 0)
            save.assert_not_called()
            session._reader.return_value = panel
            result = probe(True)
            self.assertTrue(result["manualClose"])
            self.assertEqual(result["width"], 1600)
            post.assert_called_once()
            save.assert_called_once()

    def test_pc_capture_denied_stops_probe(self):
        session = devices.CaptureSession()
        error = PermissionError()
        error.winerror = 5
        with patch.object(session, "capture_with_source", side_effect=error):
            result = session.capture_scene(devices.CaptureDevice.PC, "test.png", opening=True)
            self.assertTrue(result["openingBlocked"])
            self.assertIn("读取游戏画面", result["captureNote"])
            with self.assertRaises(PermissionError):
                session.capture_scene(devices.CaptureDevice.MUMU, "test.png", opening=True)

    @patch.object(capture, "sleep")
    def test_denied_close_preserves_panel(self, _):
        frames = iter([self.ready, self.panel])
        self.click.side_effect = [None, capture.PcClickDenied()]
        with patch.object(QImage, "save", return_value=True) as save:
            result = capture.capture_opening(self.ready, lambda: next(frames), self.click, "output.png")
        self.assertTrue(result["manualClose"])
        self.assertEqual(result["width"], 336)
        save.assert_called_once()

    def test_wait(self):
        other = frame((80, 4, marks.DETAILS))
        board_only = frame((150, 2, marks.REST), (297, 27, marks.READY), (74, 50, marks.DETAILS))
        for initial in (other, board_only, self.panel, frame()):
            capture.capture_opening(initial, Mock(), self.click, None)
        capture.capture_opening(self.ready, lambda: other, self.click, None)
        capture.capture_opening(self.ready, lambda: self.ready, self.click, None, lambda: False)
        self.click.assert_not_called()

    @patch.object(capture, "sleep")
    def test_fixed_points_when_icons_change(self, _):
        ready = frame((150, 2, marks.REST), (297, 27, marks.READY))
        panel = frame((5, 32, marks.CORE), (4, 88, marks.EXTRA))
        for width in (336, 1280, 1920):
            first, second = (image.scaled(width, width*9//16) for image in (ready, panel))
            frames = iter([first, second])
            self.click.reset_mock()
            with patch.object(QImage, "save", return_value=True):
                result = capture.capture_opening(first, lambda: next(frames), self.click, "output.png")
            self.assertEqual(result["width"], width)
            entrance, close = (call.args for call in self.click.call_args_list)
            self.assertLessEqual(abs(entrance[0] - width * 89/336), 1)
            self.assertLessEqual(abs(close[0] - width * 315.5/336), 1)

    def test_shop_theme_fallback_rejects_battle(self):
        first = frame()
        with patch.object(capture, "shop_state") as shop, patch.object(capture, "is_battle_frame") as battle:
            for theme in ("original", "ursus", "closure"):
                shop.return_value = ShopState(theme, .9, True)
                battle.return_value = False
                self.assertEqual(capture._locate(first, False), (97, 8))
                battle.return_value = True
                self.assertIsNone(capture._locate(first, False))

    @patch.object(capture, "sleep")
    def test_close_before_encode(self, _):
        frames = iter([self.ready, frame(), self.panel])
        events = []
        with patch.object(QImage, "save", side_effect=lambda *_: events.append("save") or True):
            result = capture.capture_opening(self.ready, lambda: next(frames),
                                             lambda x,y: events.append((x,y)), "output.png")
        self.assertEqual(events, [(89,8), (316,12), "save"])
        self.assertEqual(result["width"], 336)

    @patch.object(capture, "sleep")
    def test_still_on_board(self, _):
        with patch.object(capture, "monotonic", side_effect=[0, 1, 4]):
            result = capture.capture_opening(self.ready, lambda: self.ready, self.click, None)
        self.assertTrue(result["openingBlocked"])
        self.assertIn("点击后仍在准备棋盘", result["captureNote"])
        self.assertIn("336×189", result["captureNote"])
        self.assertIn(str(self.click.call_args.args), result["captureNote"])
        self.click.assert_called_once()

    @patch.object(capture, "sleep")
    def test_unrelated_close_button(self, _):
        frames = iter([self.ready, frame((309, 5, marks.CLOSE))])
        with patch.object(capture, "monotonic", side_effect=[0, 1, 4]):
            result = capture.capture_opening(self.ready, lambda: next(frames), self.click, None)
        self.assertTrue(result["openingBlocked"])
        self.click.assert_called_once()
