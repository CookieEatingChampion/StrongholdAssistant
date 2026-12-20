"""Only explicit live scene requests may collapse the shop, at most once."""
from dataclasses import dataclass
from time import monotonic, sleep

import numpy as np
from PySide6.QtCore import Qt

from ..infrastructure.shop_cards import is_battle_frame, locate_shop, _shop_frame
from ..infrastructure.shop_themes import THEMES, _gray, match_score


@dataclass(frozen=True)
class ShopState:
    theme: str
    scale: float
    opened: bool


def shop_state(image):
    if image.isNull() or image.width() < image.height() * 1.4:
        return None
    frame = _shop_frame(image)
    shop, cards, scale = locate_shop(frame, pc=True)
    layouts = [(shop, scale)]
    if not cards:
        width = frame.width()
        compact = frame.copy(width-round(width*.9), 72, round(width*.9), 648)
        layouts.append((compact.scaled(width, 720, Qt.IgnoreAspectRatio, Qt.SmoothTransformation), .9))
    for view, factor in layouts:
        dx = view.width() - 1280
        for theme in ([cards[0].theme] if cards else THEMES):
            prefix = "Scene" + theme.title()
            # The bottom-right card artwork is shared by both states. Require
            # separate open-shop evidence before ever authorising input.
            freeze = max(match_score(view, prefix + suffix, dx) for suffix in ("Normal", "Frozen"))
            button = match_score(view, prefix + "Collapsed", dx)
            if freeze >= .78 and button >= .48 and (cards or freeze >= .9):
                return ShopState(theme, factor, True)
            if not cards and freeze < .55 and button >= .75:
                return ShopState(theme, factor, False)
    return None


def _board_sample(image):
    frame = _shop_frame(image)
    return _gray(frame.copy(frame.width()//2 - 370, 145, 740, 325).scaled(148, 65))


def capture_board(first, read, collapse, output, shop_output):
    if first.isNull():
        raise RuntimeError("设备返回空画面")

    def finish(frame, note="", paired=False):
        if not frame.save(str(output), "PNG"):
            raise RuntimeError("无法保存场面截图")
        return dict(width=frame.width(), height=frame.height(), paired=paired, captureNote=note)

    state = shop_state(first)
    if not state:
        return finish(first, "未确认商店状态，未操作游戏，按单帧分析")
    if not state.opened:
        return finish(first)
    if is_battle_frame(first):
        return finish(first, "战斗画面，未操作商店")

    # Persist the original pixels before input. OCR runs off this immutable
    # snapshot in the analysis worker, outside the shared capture lock.
    if not first.save(str(shop_output), "PNG"):
        raise RuntimeError("无法记录商店，未执行收起")
    try:
        current = read()
        if (current.size() != first.size() or shop_state(current) != state
                or is_battle_frame(current)):
            return finish(first, "商店或窗口已变化，未点击，按原图分析")
        unit = first.height() / 720 * state.scale
        collapse(first.width()-round(98*unit), first.height()-round(50*unit))
        start = monotonic()
        previous = None
        expected = ShopState(state.theme, state.scale, False)
        while monotonic() - start < 4:
            sleep(.16)
            frame = read()
            if frame.size() != first.size():
                break
            observed = shop_state(frame)
            if observed is None:
                from ..infrastructure.battle_units import infer_layout
                if infer_layout(_shop_frame(frame)) is True:
                    observed = expected
            if observed != expected:
                previous = None
                continue
            sample = _board_sample(frame)
            if (previous is not None and monotonic() - start >= .45
                    and np.mean(np.abs(sample-previous)) < 9):
                if is_battle_frame(frame):
                    break
                return finish(frame, "已记录商店，使用收起后的棋盘", True)
            previous = sample
    except (OSError, RuntimeError) as error:
        return finish(first, f"未取得收起后的画面，按原图分析 · {error}")
    return finish(first, "未确认商店收起或画面未稳定，按原图分析，请手动收起后重试")
