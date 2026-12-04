"""商店卡片、徽标分类和非居中窗口的回归测试。"""
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from weishu_app.infrastructure.shop_cards import _match_name, detect_shop_cards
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


def main() -> None:
    catalog = {"杰克": "jack", "青枳": "qing", "炎": "other"}
    assert _match_name([{"text": "傑克", "score": .9}], catalog) == "jack"
    assert _match_name([{"text": "青积", "score": .92}], catalog) == "qing"
    assert _match_name([{"text": "青子", "score": .99}], catalog) is None
    assert _match_name([{"text": "杰克", "score": .35}], catalog) is None
    assert _match_name([{"text": "杰克", "score": .92}, {"text": "炎", "score": .88}], catalog) is None

    frame = sample_shop()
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
