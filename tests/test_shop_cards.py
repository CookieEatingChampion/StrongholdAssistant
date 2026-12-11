"""商店卡片、徽标分类和非居中窗口的回归测试。"""
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from weishu_app.infrastructure.shop_cards import ShopSlotTracker, _match_name, detect_shop_cards, is_battle_frame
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
    assert tracker.observe(first, cards) == [] and tracker.waiting
    changed = tracker.observe(first, cards)
    assert [left(card) for card in changed] == [612, 774, 936]
    tracker.complete(changed, [(card, str(left(card))) for card in changed])
    assert tracker.observe(first, cards) == [] and not tracker.waiting

    frozen = paint_names({612: 0, 774: 1, 936: 2}, frozen=True)
    assert tracker.observe(frozen, detect_shop_cards(frozen)) == []
    assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]

    purchased = [card for card in cards if left(card) != 774]
    assert tracker.observe(first, purchased) == []
    assert [operator for _, operator in tracker.recognized] == ["612", "936"]

    refreshed = paint_names({612: 1, 774: 2, 936: 2})
    cards = detect_shop_cards(refreshed)
    assert tracker.observe(refreshed, cards) == []
    assert [operator for _, operator in tracker.recognized] == ["612", "936"]
    changed = tracker.observe(refreshed, cards)
    assert [left(card) for card in changed] == [774]
    tracker.complete(changed, [])
    changed = tracker.observe(refreshed, cards)
    assert [left(card) for card in changed] == [612, 774]
    tracker.complete(changed, [(changed[0], "new")])
    retry = tracker.observe(refreshed, cards)
    assert retry == []
    assert tracker.observe(refreshed, cards) == [] and not tracker.waiting

    assert tracker.observe(refreshed, []) == [] and not tracker.recognized
    assert tracker.observe(refreshed, cards) == [] and tracker.waiting

    # 名称栏持续受到流光影响，若 OCR 仍是同一干员，就保留旧名称外观。
    tracker = ShopSlotTracker()
    assert tracker.observe(first, detect_shop_cards(first)) == []
    changed = tracker.observe(first, detect_shop_cards(first))
    tracker.complete(changed, [(card, str(left(card))) for card in changed])
    shine = first.copy()
    painter = QPainter(shine)
    painter.fillRect(650, 663, 12, 23, "#d5eaff")
    painter.end()
    for _ in range(2):
        assert tracker.observe(shine, detect_shop_cards(shine)) == []
        assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]
    changed = tracker.observe(shine, detect_shop_cards(shine))
    assert [left(card) for card in changed] == [612]
    tracker.complete(changed, [(card, str(left(card))) for card in changed])
    assert tracker.observe(first, detect_shop_cards(first)) == []
    assert [operator for _, operator in tracker.recognized] == ["612", "774", "936"]


def main() -> None:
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
    print("商店灰卡、高阶卡、冻结卡、购买空槽、职业分类及窗口坐标测试通过")


if __name__ == "__main__":
    main()
