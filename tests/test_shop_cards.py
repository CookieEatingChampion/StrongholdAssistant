"""商店卡片、徽标分类和非居中窗口的回归测试。"""
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from weishu_app.infrastructure.shop_cards import RoundTracker, equipment_sources, ShopSlotTracker, _match_name, detect_shop_cards, is_battle_frame
from weishu_app.presentation.widgets.game_window import locate_frame


def sample_shop(*, frozen: bool = False) -> QImage:
    frame = QImage(1280, 720, QImage.Format_RGB888)
    frame.fill("#253045")
    painter = QPainter(frame)
    for x, y, width, height, color in (
        (104, 79, 210, 200, "#705538"), (330, 110, 420, 170, "#a4adba"),
        (600, 230, 270, 212, "#4f87a2"), (900, 150, 320, 260, "#243939"),
    ):
        painter.fillRect(QRect(x, y, width, height), color)
    for i in range(54):
        x = 70 + (i * 213) % 1110
        y = 92 + (i * 137) % 370
        color = QColor.fromHsv(i * 71 % 360, 70 + i * 27 % 150, 120 + i * 19 % 130)
        painter.fillRect(QRect(x, y, 28 + i % 7, 15 + i % 17), color)

    for slot, kind in ((288, "equipment"), (612, "operator"), (774, "operator"), (936, "operator")):
        tag, badge, rail = {
            774: ("#a94932", "#b45236", "#bb5538"),
            936: ("#33a6c2", "#ac245f", "#45464a"),
        }.get(slot, ("#282d74", "#222573", "#282d74"))
        painter.fillRect(QRect(slot, 510, 62, 24), tag)
        painter.fillRect(QRect(slot, 660, 150, 29), "#d6d6d6" if frozen else "#84858a")
        painter.fillRect(QRect(slot, 694, 156, 19), rail)
        if slot == 936:
            painter.fillRect(QRect(slot + 10, 694, 24, 19), tag)
        painter.fillRect(QRect(slot + 7, 664, 26, 25), badge)
        painter.setPen(Qt.NoPen)
        painter.setBrush("#fafafa" if frozen else "#96999d")
        if kind == "equipment":
            for x, y, diameter in ((12.5, 8.3, 10.8), (7, 18, 9.2), (18, 18, 9.2)):
                painter.drawEllipse(QRectF(slot + 7 + x - diameter / 2,
                                           664 + y - diameter / 2, diameter, diameter))
        else:
            # 对称的重装徽标不能被当成装备。
            painter.drawEllipse(QRect(slot + 12, 668, 15, 16))
        if frozen:
            for y in range(660, 713):
                opacity = min(220, 80 + 5 * (y - 660))
                painter.fillRect(QRect(slot, y, 156, 1), QColor(89, 187, 230, opacity))
    painter.end()
    return frame


def test_slot_tracking() -> None:
    def paint_names(names: dict[int, int], *, frozen: bool = False) -> QImage:
        frame = sample_shop(frozen=frozen)
        painter = QPainter(frame)
        for left, shape in names.items():
            pattern = (
                [(0, 0, 13, 3), (4, 5, 3, 13), (8, 10, 9, 3)] if shape == 0 else
                [(0, 1, 3, 15), (7, 4, 12, 3), (10, 9, 3, 9)] if shape == 1 else
                [(0, 0, 16, 3), (0, 14, 16, 3), (12, 4, 3, 10)]
            )
            for x, y, w, h in pattern:
                painter.fillRect(left + 41 + x, 666 + y, w, h, "#42687b" if frozen else "#353537")
        painter.end()
        return frame

    def left(card):
        return round(card.box.x() * 1280)

    tracker = ShopSlotTracker()
    first = paint_names({612: 0, 774: 1, 936: 2})
    cards = detect_shop_cards(first)
    changed = tracker.observe(first, cards)
    assert [left(card) for card in changed] == [612, 774, 936]
    tracker.complete(changed, [(card, str(left(card))) for card in changed])
    assert tracker.observe(first, cards) == [] and not tracker.waiting

    frozen = paint_names({612: 0, 774: 1, 936: 2}, frozen=True)
    assert tracker.observe(frozen, detect_shop_cards(frozen)) == []
    assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]

    purchased = [card for card in cards if left(card) != 774]
    assert tracker.observe(first, purchased) == []
    # 漏掉徽标但名称仍在，不能当成购买。
    assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]
    empty = first.copy()
    painter = QPainter(empty)
    painter.fillRect(774, 505, 156, 210, "#201f20")
    painter.end()
    assert tracker.observe(empty, purchased, purchases=(774,)) == []
    assert [operator for _, operator in tracker.recognized] == ["612", "936"]
    tracker = ShopSlotTracker()
    tracker.observe(first, cards)
    tracker.complete(cards, [(card, str(left(card))) for card in cards])

    refreshed = paint_names({612: 1, 774: 2, 936: 2})
    cards = detect_shop_cards(refreshed)
    changed = tracker.observe(refreshed, cards)
    assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]
    assert changed == []
    changed = tracker.observe(refreshed, cards)
    assert [left(card) for card in changed] == [612, 774]
    tracker.complete(changed, [(changed[0], "new")])
    from unittest.mock import patch
    from time import monotonic
    now = monotonic()
    with patch("weishu_app.infrastructure.shop_cards.monotonic", return_value=now + .15):
        retry = tracker.observe(refreshed, cards)
        assert [left(card) for card in retry] == [774]
        tracker.complete(retry, [])
        assert tracker.fingerprint is not None and tracker.fingerprint[1][1] is None
        assert tracker.pending_cards == []
    with patch("weishu_app.infrastructure.shop_cards.monotonic", return_value=now + .5):
        assert tracker.next_read() is retry[0]
        tracker.complete(retry, [(retry[0], "recovered")])
        assert tracker.fingerprint[1][1] == "recovered"
    with patch("weishu_app.infrastructure.shop_cards.monotonic", return_value=now + 2):
        assert tracker.next_read() is None
        # 刷新但内容相同（例如余额不足）时，复核期间保留已确认身份。
        before = tracker.fingerprint
        updated = tracker.observe(refreshed, detect_shop_cards(refreshed), refresh=True)
        assert len(updated) == len(tracker.recognized) == 3
        tracker.complete(updated, [(card, key) for card, (_, key) in zip(updated, before)])
        assert tracker.fingerprint == before

    assert tracker.observe(refreshed, []) == [] and not tracker.recognized
    assert tracker.observe(refreshed, cards) and tracker.waiting

    # 名称栏持续受到流光影响，若 OCR 仍是同一干员，就保留旧名称外观。
    tracker = ShopSlotTracker()
    changed = tracker.observe(first, detect_shop_cards(first))
    tracker.complete(changed, [(card, str(left(card))) for card in changed])
    shine = first.copy()
    painter = QPainter(shine)
    painter.fillRect(650, 663, 12, 23, "#d5eaff")
    painter.end()
    original = tracker.fingerprint
    assert tracker.observe(shine, detect_shop_cards(shine)) == []
    assert tracker.fingerprint is None and len(tracker.recognized) == 3
    changed = tracker.observe(shine, detect_shop_cards(shine))
    assert [left(card) for card in changed] == [612] and len(tracker.recognized) == 3
    tracker.complete(changed, [(card, str(left(card))) for card in changed])
    assert tracker.observe(first, detect_shop_cards(first)) == []
    assert tracker.fingerprint == original
    for _ in range(12):
        tracker.observe(first, purchased)
        assert tracker.fingerprint == original and len(tracker.recognized) == 3
    assert tracker.observe(first, detect_shop_cards(first)) == []
    assert tracker.fingerprint == original
    assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]


    # ADB 刷新后可能先返回若干旧画面。即使只看出一个槽位变化，也不能拼接两轮名单。
    from types import SimpleNamespace
    import logging
    from weishu_app.presentation.shop_highlight import ShopHighlight
    state = SimpleNamespace(_slots=tracker, _refresh_deadline=12., _refresh_changes=set(),
                            _log=logging.getLogger("test"), _purchases=set(), _verify_at=0.)
    accept = ShopHighlight._accept_shop_frame
    for stamp in (10.3, 10.6, 11.0):
        assert not accept(state, first, detect_shop_cards(first), stamp)
    partial = paint_names({612: 1, 774: 1, 936: 2})
    assert not accept(state, partial, detect_shop_cards(partial), 11.2)
    assert accept(state, partial, detect_shop_cards(partial), 11.4)
    reread = state._slots.observe(partial, detect_shop_cards(partial))
    assert len(reread) == 3 and not state._slots.recognized
    state._slots.complete(cards, [(card, "stale") for card in cards])
    assert not state._slots.recognized
    state._slots.complete(reread, list(zip(reread, ["慕斯", "褐果", "镜匠"])))
    assert [key for _, key in state._slots.recognized] == ["慕斯", "褐果", "镜匠"]
    state._refresh_deadline = 14.
    assert accept(state, partial, detect_shop_cards(partial), 14.1)
    assert len(state._slots.observe(partial, detect_shop_cards(partial))) == 3

    # 真正的整排刷新立即撤掉不同名的旧框，保留同名，旧任务不能覆盖新结果。
    fresh_cards = detect_shop_cards(refreshed)
    ready = tracker.observe(refreshed, fresh_cards, refresh=True)
    assert [left(card) for card in ready] == [612, 774, 936]
    assert [key for _, key in tracker.recognized] == ["936"]
    tracker.complete(ready, [(card, "new" + str(left(card))) for card in ready])
    assert [key for _, key in tracker.recognized] == ["new612", "new774", "new936"]

    # 上轮异步结果迟到，不能写入已经刷新的同一槽位。
    tracker = ShopSlotTracker()
    old = tracker.observe(first, detect_shop_cards(first))
    tracker.observe(refreshed, cards)
    tracker.observe(refreshed, cards)
    tracker.complete(old, [(card, "old") for card in old])
    assert [left(card) for card, _ in tracker.recognized] == [936]
    assert [left(card) for card in tracker.pending_cards] == [612, 774]


def test_round_and_equipment():
    from weishu_app.infrastructure.game_catalog import Game

    tracker = RoundTracker()
    samples = [4, 4, 4, None, 4, 5, 4, 5, 5, 5, 4, 4, 1, 1, 1, 2, 2]
    assert [n for sample in samples if (n := tracker.observe(sample))] == [4, 5, 1, 2]
    from unittest.mock import patch
    from weishu_app.infrastructure.shop_cards import _round_number
    late = RoundTracker()
    for turn in range(9, 16):
        assert late.observe(turn) is None
        assert late.observe(turn) == turn
        assert not any(late.observe(1) for _ in range(15))
        assert late.current == turn
    for _ in range(12):
        late.observe(None)
    assert [late.observe(1) for _ in range(3)] == [None, None, 1]
    with patch("weishu_app.infrastructure.shop_cards.RegionOcr") as ocr:
        for text, expected in [("？？", 15), ("? ?", 15), ("？", None), ("1 3", 13), ("19", None)]:
            ocr.return_value.read.return_value = [{"score": .98, "text": text}]
            assert _round_number(QImage(32, 25, QImage.Format_RGB888)) == expected
    game = Game()
    providers = equipment_sources(game)
    names = {op.charId: op.name for op in game.operators.values()}
    for item, expected in [("谢拉格不融冰", "耶拉"), ("精准狙击镜", "承曦格雷伊"),
                           ("灵巧涡轮手套", "承曦格雷伊"), ("随身身份牌", "承曦格雷伊")]:
        assert expected in {names[key] for key in providers["equip:" + item]}
    frame = sample_shop()
    slots = ShopSlotTracker(include_equipment=True)
    slots.observe(frame, detect_shop_cards(frame))
    slots.observe(frame, detect_shop_cards(frame))
    assert any(card.kind == "equipment" for card in slots.pending_cards)


def test_shop_events():
    from weishu_app.presentation.shop_highlight import shop_action

    positions = [450, 612, 774, 936]
    assert shop_action(1190, 460, 1280, positions) == ("刷新", 0)
    assert shop_action(1180, 670, 1280, positions) == ("展开/收起", 0)
    assert shop_action(388, 660, 1280, positions) == ("升级", 0)
    assert shop_action(221, 612, 1280, [288, *positions]) == ("升级", 0)
    assert shop_action(482, 568, 1280, positions) == ("购买", 450)
    assert shop_action(800, 580, 1280, positions) == ("购买", 774)
    assert shop_action(1048, 460, 1280, positions) is None
    assert shop_action(970, 400, 1280, positions) is None
    frame = sample_shop()
    painter = QPainter(frame)
    painter.fillRect(774, 694, 156, 19, "#777777")
    painter.end()
    assert len(detect_shop_cards(frame)) == 4


def test_pc_layout():
    from weishu_app.infrastructure.shop_cards import locate_shop

    normal = sample_shop()
    compact = QImage(1280, 720, QImage.Format_RGB888)
    compact.fill("#131313")
    painter = QPainter(compact)
    painter.drawImage(128, 72, normal.scaled(1152, 648, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    painter.end()
    for height in (720, 900, 1080):
        for scene, expected in ((normal, 1.), (compact, .9)):
            image = scene.scaledToHeight(height, Qt.SmoothTransformation)
            shop, cards, scale = locate_shop(image, pc=True)
            assert scale == expected
            assert [round(c.box.x() * shop.width()) for c in cards] == [288, 612, 774, 936]
            assert [c.kind for c in cards] == ["equipment", "operator", "operator", "operator"]
    # 阶数条被 PC 光标遮住时，保留同排、徽标和底边均匹配的商品。
    painter = QPainter(normal)
    painter.fillRect(612, 508, 64, 27, "#777777")
    painter.end()
    assert len(locate_shop(normal, pc=True)[1]) == 4


def test_pc_highlight() -> None:
    import os
    from unittest.mock import Mock, patch
    from PySide6.QtWidgets import QApplication, QWidget
    from weishu_app.infrastructure.capture_devices import CaptureDevice
    from weishu_app.presentation.shop_highlight import ShopHighlight

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    fang = "char_1036_fang2"
    highlight = ShopHighlight(owner, lambda: CaptureDevice.PC, lambda: frozenset({fang}),
                              {fang: "历阵锐枪芬"})
    native = highlight._native = Mock()
    native.foreground.return_value = 7
    native.client.return_value = QRect(-1620, 38, 1600, 900)
    scene = sample_shop()
    cards = detect_shop_cards(scene)
    card = next(c for c in cards if round(c.box.x() * 1280) == 936)
    highlight._slots.observe(scene, cards)
    highlight._slots.complete([card], [(card, fang)])
    frame = scene.scaledToHeight(900)
    highlight._result = (CaptureDevice.PC, frame, 7)
    highlight.overlay.resize(frame.size())
    # 桌面二次截图不可用时，PC 同一窗口仍可直接画框，并随客户区移动。
    with patch("weishu_app.presentation.shop_highlight.QGuiApplication.primaryScreen", return_value=None):
        highlight._follow_window()
        assert highlight.overlay.isVisible() and highlight.overlay.cards == [card]
        assert native.position_overlay.call_args.args[1] == native.client.return_value
        drawn = highlight.overlay.grab().toImage()
        x = round(card.box.left() * drawn.width() + 2 * drawn.devicePixelRatio())
        y = round(card.box.center().y() * drawn.height())
        assert drawn.pixelColor(x, y).name() == "#ffdf40"
        assert drawn.pixelColor(round(card.box.center().x() * drawn.width()), y).alpha() == 0
        native.client.return_value = QRect(80, 120, 1600, 900)
        highlight._follow_window()
        assert native.position_overlay.call_args.args[1] == native.client.return_value
        native.foreground.return_value = 8
        highlight._follow_window()
        assert not highlight.overlay.isVisible() and highlight._target is None
        assert highlight._attach(7, frame, None) is None  # 模拟器仍需画面校验
        native.client.return_value = QRect(80, 120, 1280, 720)
        assert highlight._attach(7, frame, 7)[3] == QRect(0, 0, 1280, 720)
        native.client.return_value = QRect(80, 120, 1280, 800)
        assert highlight._attach(7, frame, 7) is None
    # PC 窗口被其他程序遮挡仍应产生回合识别帧和商店识别请求，但不能在其他程序上画框。
    native.foreground.return_value = None
    highlight.running = True
    frames = []
    highlight.frame_ready.connect(frames.append)
    highlight._pool = Mock()
    highlight._pool.start.side_effect = lambda task: task()
    highlight._ocr_pool = Mock()
    with patch("weishu_app.presentation.shop_highlight.capture_devices.CAPTURE_SESSION.capture_with_window",
               return_value=(frame, 7)) as capture, patch(
            "weishu_app.presentation.shop_highlight.locate_shop", return_value=(scene, cards, 1)):
        assert highlight.can_read_game()
        highlight._capture()
        app.processEvents()
        capture.assert_called_once()
        assert frames and not highlight.overlay.isVisible()
        assert highlight._result is not None and highlight._result[2] == 7
        assert highlight._ocr_pool.start.called
    highlight.set_fast(True)
    assert highlight._refresh.interval() <= 100
    native.foreground.return_value = 7
    native.client.return_value = QRect(80, 120, 1280, 720)
    offers = [{"slot": i, "name": "历阵锐枪芬"} for i in (5, 1, 3)]
    with (patch.object(highlight, "_capture") as check,
          patch.object(highlight, "_read") as ocr,
          patch.object(highlight, "_attach") as align):
        highlight.set_running(True, offers)
        highlight._tick()
        assert highlight.direct and not highlight._refresh.isActive()
        assert highlight._follow.interval() == 100
        assert sorted(round(c.box.x()*1280) for c in highlight.overlay.cards) == [288, 612, 936]
        assert all(round(c.box.y()*720) == 510 for c in highlight.overlay.cards)
        highlight.sync_offers(offers[:1])
        assert round(highlight.overlay.cards[0].box.x()*1280) == 288
        highlight.geometry = (.9, 3, -4)
        native.client.return_value = QRect(10, 20, 1600, 900)
        highlight.sync_offers(offers[1:2])
        box = highlight.overlay.cards[0].box
        assert abs(box.x()*1600 - (1280 - 344*.9 + 3)*1.25) < .01
        assert abs(box.y()*900 - (720 - 210*.9 - 4)*1.25) < .01
        native.foreground.return_value = None
        highlight._tick()
        assert not highlight.overlay.isVisible()
        native.foreground.return_value = 7
        highlight.sync_offers([])
        assert not highlight.overlay.cards and not highlight.overlay.isVisible()
        native.foreground.return_value = None
        native.calibration_window.return_value = 7
        native.matches.return_value = True
        highlight.preview = True
        highlight.set_running(True, [])
        highlight._tick()
        assert highlight.overlay.isVisible() and highlight.overlay.numbered
        assert len(highlight.overlay.cards) == 6
        assert highlight.overlay.cards[0].box.x() > highlight.overlay.cards[-1].box.x()
        highlight.overlay.grab()
        native.matches.return_value = False
        native.calibration_window.return_value = None
        highlight._tick()
        assert not highlight.overlay.isVisible()
        highlight.preview = False
        check.assert_not_called()
        ocr.assert_not_called()
        align.assert_not_called()
        highlight.sync_offers(None)
        check.assert_called_once()
        assert not highlight.direct
    highlight.set_running(False)
    highlight.overlay.close()
    app.processEvents()


def main() -> None:
    test_pc_layout()
    test_pc_highlight()
    test_shop_events()
    test_round_and_equipment()
    test_slot_tracking()
    catalog = {"杰克": "jack", "青枳": "qing", "炎": "other"}
    assert _match_name([{"text": "傑克", "score": .9}], catalog) == "jack"
    assert _match_name([{"text": "青积", "score": .92}], catalog) == "qing"
    assert _match_name([{"text": "青子", "score": .99}], catalog) is None
    assert _match_name([{"text": "杰克", "score": .35}], catalog) is None
    assert _match_name([{"text": "杰克", "score": .92}, {"text": "炎", "score": .88}], catalog) is None

    frame = sample_shop()
    assert not is_battle_frame(frame)
    expected_slots = [288, 612, 774, 936]
    for scene in (frame, sample_shop(frozen=True)):
        for height in (540, 720, 1080):
            cards = detect_shop_cards(scene.scaledToHeight(height, Qt.SmoothTransformation))
            assert [card.kind for card in cards] == ["equipment", "operator", "operator", "operator"], cards
            assert len({card.box.y() for card in cards}) == 1
            assert all(abs(card.box.x() * 1280 - x) <= 2 for x, card in zip(expected_slots, cards))

    window = QImage(1312, 790, QImage.Format_RGB888)
    window.fill(Qt.black)
    geometry = QRect(20, 58, 1240, 698)
    painter = QPainter(window)
    painter.drawImage(geometry, frame)
    painter.end()
    assert all(abs(actual - expected) <= 3
               for actual, expected in zip(locate_frame(frame, window).getRect(), geometry.getRect()))
    print("商店灰卡、高阶卡、冻结卡、购买空槽、职业分类、PC 高亮及窗口坐标测试通过")


if __name__ == "__main__":
    main()
