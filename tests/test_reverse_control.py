import unittest
from unittest.mock import Mock, call, patch

from weishu_app.infrastructure import reverse_control as control


class ReverseControlTests(unittest.TestCase):
    def setUp(self):
        self.reader = Mock()
        self.mouse = self.reader.input_controller
        self.request = dict(action="reverseLocate", id=15, hwnd=88, method="Seize",
                            pcMethod="FramePool", op="buy", slot=3)
        self.execute = dict(action="reverseExecute", ticket=15)
        self.gesture = dict(width=1600, height=900, start=(936, 770), end=None)
        self.connect = self.enterContext(patch.object(control, "_connect_pc", return_value=(Mock(), self.reader, 88)))
        self.enterContext(patch.object(control, "locate", return_value=self.gesture))
        self.check = self.enterContext(patch.object(control, "_check_window"))
        self.enterContext(patch.object(control, "_pending", None))
        self.enterContext(patch.object(control, "_connection", None))

    def test_auto_reuses_controller_but_recaptures_and_releases(self):
        request = dict(self.request, reuse=True, op="refresh")
        control.reverse_request(request)
        control.reverse_request(self.execute)
        control.reverse_request(request)
        self.connect.assert_called_once()
        self.reader.assert_called_once_with(True, False)
        control.reverse_request(dict(action="reverseRelease"))
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        control.reverse_request(request)
        self.assertEqual(self.connect.call_count, 2)
        control.reverse_request(dict(request, method="PostMessageWithCursorPos"))
        self.assertEqual(self.connect.call_count, 3)

    def test_recapture_failure_reconnects_without_input(self):
        request = dict(self.request, reuse=True, op="refresh")
        control.reverse_request(request)
        self.reader.side_effect = RuntimeError("frame pool unavailable")
        control.reverse_request(request)
        self.assertEqual(self.connect.call_count, 2)
        self.mouse.post_click.assert_not_called()

    @patch.object(control, "sleep")
    def test_shop_animation_only_recaptures(self, delay):
        control.locate.side_effect = [control.ShopNotReady("未定位展开的商店"), self.gesture]
        control.reverse_request(dict(self.request, op="refresh"))
        delay.assert_called_once_with(.1)
        self.reader.assert_called_once_with(True, False)
        self.mouse.post_click.assert_not_called()
        control.reverse_request(self.execute)
        self.mouse.post_click.assert_called_once()

    @patch.object(control, "sleep")
    def test_closed_shop_does_not_send_input(self, delay):
        control.locate.side_effect = control.ShopNotReady("closed")
        with self.assertRaises(control.ShopNotReady):
            control.reverse_request(self.request)
        self.assertEqual(delay.call_args_list, [call(.1)] * 3)
        self.mouse.post_click.assert_not_called()
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)

    @patch.object(control, "sleep")
    def test_reward_bench_settles_before_single_sale(self, delay):
        control.locate.side_effect = [control.BenchNotReady("transition")] * 4 + [self.gesture]
        control.reverse_request(dict(self.request, op="sell", slot=0))
        self.assertEqual(delay.call_args_list, [call(.1)] * 4)
        self.assertEqual(self.reader.call_count, 4)
        self.mouse.post_click.assert_not_called()
        with patch.object(control, "_afa_sell") as sell:
            control.reverse_request(dict(self.execute, keys=[88]))
            with self.assertRaises(RuntimeError):
                control.reverse_request(dict(self.execute, keys=[88]))
            sell.assert_called_once()

    @patch.object(control, "sleep")
    def test_unsettled_bench_never_sells(self, delay):
        control.locate.side_effect = control.BenchNotReady("ambiguous")
        with self.assertRaises(control.BenchNotReady):
            control.reverse_request(dict(self.request, op="sell", slot=0))
        self.assertEqual(delay.call_count, 6)
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        self.mouse.post_swipe.assert_not_called()

    @patch.object(control.reverse_native, "send")
    def test_direct_never_reads_images(self, send):
        request = dict(self.request, action="reverseDirect", gesture=self.gesture, op="refresh")
        control.reverse_request(request)
        control.reverse_request(dict(request, op="give", gesture=dict(self.gesture, end=(840,608))))
        self.connect.assert_not_called()
        self.reader.assert_not_called()
        control.locate.assert_not_called()
        self.assertEqual(send.call_count, 2)
        with self.assertRaises(ValueError):
            control.reverse_request(dict(request, op="sell"))
        with self.assertRaises(ValueError):
            control.reverse_request(dict(request, gesture=dict(self.gesture, start=(1600,0))))
        self.assertEqual(send.call_count, 2)

    @patch.object(control.reverse_native, "sleep")
    def test_direct_client_coordinates_and_cleanup(self, delay):
        native = control.reverse_native
        api = Mock()
        with patch.object(native.ctypes, "WinDLL", create=True, return_value=api):
            native.send(88, self.gesture, "PostMessageWithCursorPos", "buy", 1, self.check)
            clicks = [args.args[3] for args in api.PostMessageW.call_args_list if args.args[1] == 0x201]
            self.assertEqual(clicks, [(770 << 16) | 936] * 2)
            drag = dict(self.gesture, end=(840,608))
            native.send(88, drag, "PostMessageWithCursorPos", "give", 1, self.check)
            self.assertEqual(api.PostMessageW.call_args.args[1:], (0x202, 0, (608 << 16) | 840))
            self.check.side_effect = [None, None, RuntimeError("cancelled")]
            with self.assertRaises(RuntimeError):
                native.send(88, drag, "Seize", "give", 1, self.check)
            self.assertEqual(api.mouse_event.call_args_list, [call(2,0,0,0,0),call(4,0,0,0,0)])

    @patch.object(control.reverse_native, "sleep")
    def test_direct_single_recovery_and_normal_timing(self, delay):
        native = control.reverse_native
        api = Mock()
        with patch.object(native.ctypes, "WinDLL", create=True, return_value=api):
            for op in ("buy", "reward"):
                for single in (False, True):
                    api.reset_mock()
                    delay.reset_mock()
                    control.reverse_request(dict(self.request, action="reverseDirect", op=op,
                                                 method="PostMessageWithCursorPos", singleClick=single, gesture=self.gesture))
                    downs = [c.args[3] for c in api.PostMessageW.call_args_list if c.args[1] == 0x201]
                    self.assertEqual(downs, [(770 << 16) | 936] * (1 if single else 2))
                    self.assertEqual(delay.call_args_list, [call(.008), call(.020), call(.016)] if single else
                                     [call(.008), call(.020), call(.040), call(.020), call(.016)])
        control.locate.assert_not_called()

    @patch.object(control, "sleep")
    def test_maa_single_recovery_consumes_new_ticket(self, delay):
        for op in ("buy", "reward"):
            self.mouse.reset_mock()
            control.reverse_request(dict(self.request, op=op))
            control.reverse_request(dict(self.execute, singleClick=True))
            self.mouse.post_click.assert_called_once_with(936, 770)
            with self.assertRaises(RuntimeError):
                control.reverse_request(self.execute)
        delay.assert_not_called()

    def test_once(self):
        self.request.update(op="refresh", slot=0)
        self.assertEqual(control.reverse_request(self.request)["ticket"], 15)
        self.connect.assert_called_once_with(pc_hwnd=88, method_name="FramePool", mouse_method="Seize")
        self.mouse.post_click.assert_not_called()
        self.assertTrue(control.reverse_request(self.execute))
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        self.mouse.post_click.assert_called_once_with(936, 770)

    @patch.object(control, "sleep")
    def test_double_click(self, delay):
        control.reverse_request(self.request)
        self.assertTrue(control.reverse_request(self.execute))
        self.assertEqual(self.mouse.post_click.call_count, 2)
        for click in self.mouse.post_click.call_args_list:
            self.assertEqual(click.args, (936, 770))
        delay.assert_called_once_with(.04)

    @patch.object(control, "sleep")
    def test_lost_focus_between_clicks(self, delay):
        control.reverse_request(self.request)
        self.check.side_effect = [None, RuntimeError("lost foreground")]
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        self.mouse.post_click.assert_called_once_with(936, 770)

    def test_swipe(self):
        self.gesture["end"] = (200, 300)
        control.reverse_request(dict(self.request, method="PostMessageWithCursorPos", op="sell"))
        self.assertTrue(control.reverse_request(self.execute))
        self.mouse.post_swipe.assert_called_once_with(936, 770, 200, 300, 500)
        self.mouse.post_click.assert_not_called()

    @patch.object(control, "sleep")
    def test_coin_hold(self, delay):
        self.gesture.update(start=(995, 509), end=(1295, 760))
        control.reverse_request(dict(self.request, op="equip", slot=9))
        self.assertTrue(control.reverse_request(self.execute))
        self.mouse.post_touch_down.assert_called_once_with(995, 509)
        self.mouse.post_touch_move.assert_called_with(1295, 760)
        self.assertEqual(self.mouse.post_touch_move.call_count, 20)
        delay.assert_called_with(.20)
        self.mouse.post_touch_up.assert_called_once_with()

    @patch.object(control, "sleep")
    def test_failed_drag_releases(self, delay):
        self.gesture["end"] = (1295, 760)
        self.mouse.post_touch_move.return_value.wait.return_value.succeeded = False
        control.reverse_request(dict(self.request, op="equip", slot=9))
        with self.assertRaises(RuntimeError):
            control.reverse_request(self.execute)
        self.mouse.post_touch_up.assert_called_once_with()

    @patch.object(control, "_afa_sell")
    def test_afa_sell_and_discard(self, fast):
        self.gesture["end"] = (200, 300)
        for op in ("sell", "discard"):
            control.reverse_request(dict(self.request, op=op))
            control.reverse_request(dict(self.execute, keys=[88]))
            fast.assert_called_with(88, self.gesture, [88])
        self.mouse.post_swipe.assert_not_called()
        self.mouse.post_touch_down.assert_not_called()

    @patch.object(control, "sleep")
    def test_coin_speed(self, delay):
        self.gesture["end"] = (700, 500)
        control.reverse_request(dict(self.request, op="equip"))
        control.reverse_request(dict(self.execute, speed=2))
        delay.assert_called_with(.10)
        self.mouse.post_touch_move.assert_called_with(700, 500)
        self.mouse.post_touch_up.assert_called_once_with()

    @patch.object(control, "sleep")
    @patch.object(control, "replacement_point")
    @patch.object(control, "replacement_confirmation_point")
    def test_replacement_waits_for_confirmation(self, confirm, locate, delay):
        self.gesture["end"] = (700, 500)
        self.reader.return_value.width.return_value = 1600
        self.reader.return_value.height.return_value = 900
        locate.side_effect = [None, (800, 550)]
        confirm.side_effect = [None, None, (800, 550)]
        give = dict(self.request, op="give", worn=["灵巧涡轮手套", "维式重锤"])
        control.reverse_request(give)
        self.assertTrue(control.reverse_request(self.execute))
        self.assertEqual(self.mouse.post_click.call_args_list, [call(800, 550), call(800, 550)])
        self.assertEqual(self.reader.call_count, 4)
        self.mouse.post_touch_down.assert_called_once()
        with self.assertRaises(ValueError):
            control.reverse_request(dict(give,worn=["精准狙击镜","灵巧涡轮手套"]))

    @patch.object(control, "sleep")
    @patch.object(control, "replacement_point", return_value=(800, 550))
    def test_replacement_confirms_only_when_selected(self, locate, delay):
        self.gesture["end"] = (700, 500)
        self.reader.return_value.width.return_value = 1600
        self.reader.return_value.height.return_value = 900
        give = dict(self.request, op="give", worn=["灵巧涡轮手套", "维式重锤"])
        with patch.object(control, "replacement_confirmation_point", return_value=None):
            control.reverse_request(give)
            with self.assertRaisesRegex(RuntimeError, "确认销毁"):
                control.reverse_request(self.execute)
        self.mouse.post_click.assert_called_once_with(800, 550)
        self.mouse.reset_mock()
        with patch.object(control, "replacement_confirmation_point", return_value=(800, 550)):
            control.reverse_request(give)
            self.assertTrue(control.reverse_request(self.execute))
        self.mouse.post_click.assert_called_once_with(800, 550)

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
