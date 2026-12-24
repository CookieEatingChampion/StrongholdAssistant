import unittest
from unittest.mock import Mock, patch

from weishu_app.infrastructure import reverse_control as control


class ReverseControlTests(unittest.TestCase):
    def setUp(self):
        self.reader = Mock()
        self.mouse = self.reader.input_controller
        self.request = dict(action="reverseLocate", id=15, hwnd=88, method="Seize",
                            pcMethod="FramePool", op="buy", slot=3)
        self.execute = dict(action="reverseExecute", ticket=15)
        self.gesture = dict(width=1600, height=900, start=(936, 770), end=None)
        self.connect = self.enterContext(patch.object(control, "_connect_pc", return_value=(None, self.reader, 88)))
        self.enterContext(patch.object(control, "locate", return_value=self.gesture))
        self.check = self.enterContext(patch.object(control, "_check_window"))
        self.enterContext(patch.object(control, "_pending", None))

    def test_once(self):
        self.assertEqual(control.reverse_request(self.request)["ticket"], 15)
        self.connect.assert_called_once_with(pc_hwnd=88, method_name="FramePool", mouse_method="Seize")
        self.mouse.post_click.assert_not_called()
        self.assertTrue(control.reverse_request(self.execute))
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        self.mouse.post_click.assert_called_once_with(936, 770)

    def test_swipe(self):
        self.gesture["end"] = (200, 300)
        control.reverse_request(dict(self.request, method="PostMessageWithCursorPos", op="equip"))
        self.assertTrue(control.reverse_request(self.execute))
        self.mouse.post_swipe.assert_called_once_with(936, 770, 200, 300, 500)
        self.mouse.post_click.assert_not_called()

    def test_stale(self):
        with patch.object(control, "monotonic", side_effect=[10, 12]):
            control.reverse_request(self.request)
            with self.assertRaises(RuntimeError):
                control.reverse_request(self.execute)
        control.reverse_request(self.request)
        self.check.side_effect = RuntimeError("lost foreground")
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        self.mouse.post_click.assert_not_called()
