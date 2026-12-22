"""Guarded preparation → alliance panel → return, on one pinned capture device."""
from functools import lru_cache
from time import monotonic, sleep

import numpy as np
from PySide6.QtCore import Qt

from . import opening_marks as marks
from .scene_capture import shop_state
from ..infrastructure.shop_cards import is_battle_frame
from ..infrastructure.shop_themes import _gray


class PcClickDenied(PermissionError):
    """Windows denied interaction with the pinned PC game window."""


@lru_cache(maxsize=12)
def _signature(rows):
    pixels = np.array([list(row) for row in rows], dtype=np.float32)
    pixels -= pixels.mean()
    return pixels / np.linalg.norm(pixels)


def _find(view, rows, region, threshold):
    x, y, w, h = region
    ref = _signature(rows)
    crop = view[y:y+h, x:x+w]
    if any(a < b for a, b in zip(crop.shape, ref.shape)):
        return None
    windows = np.lib.stride_tricks.sliding_window_view(crop, ref.shape)
    centered = windows - windows.mean(axis=(-1, -2), keepdims=True)
    norms = np.sqrt(np.einsum("ijkl,ijkl->ij", centered, centered))
    scores = np.einsum("ijkl,kl->ij", centered, ref) / np.maximum(norms, 1.)
    j, i = np.unravel_index(scores.argmax(), scores.shape)
    if scores[j, i] < threshold:
        return None
    return x + i + ref.shape[1]/2, y + j + ref.shape[0]/2


def _locate(image, panel):
    if image.isNull() or image.width() < image.height()*1.4:
        return None
    fixed_layout = abs(image.width() / image.height() - 16/9) <= .04
    for factor in (1., .9):
        scale = image.height() / 189 * factor
        w = round(image.width()/scale)
        view = _gray(image.scaled(w, round(image.height()/scale),
                                  Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        if panel:
            point = _find(view, marks.CLOSE, (w-36, 0, 36, 25), .73)
            if not _find(view, marks.CORE, (0, 22, 72, 25), .69):
                continue
            if not _find(view, marks.EXTRA, (0, 74, 72, 36), .67):
                continue
            if not point and fixed_layout:
                point = (w - 20.5, 11.5)
        else:
            if not _find(view, marks.REST, (w//2-28, 0, 56, 18), .65):
                continue
            if not _find(view, marks.READY, (w-54, 18, 54, 24), .64):
                continue
            # Magnifier immediately left of the round counter, never the board terminal.
            point = _find(view, marks.DETAILS, (w//2-98, 0, 40, 18), .74)
            if not point and fixed_layout:
                point = (w/2 - 79, 8.5)
        if point:
            return tuple(round(float(x)*scale) for x in point)
    if not panel and fixed_layout:
        # Shop controls are independent of the magnifier and cover all supported shop themes.
        state = shop_state(image)
        if state is not None and not is_battle_frame(image):
            scale = image.height() / 189 * state.scale
            return round(image.width()/2 - 79*scale), round(8.5*scale)
    return None


def capture_opening(first, read, click, output, active=lambda: True, *, panel_only=False):
    def result(note, saved=False):
        return dict(width=first.width() if saved else 0, height=first.height() if saved else 0,
                    captureNote=note)

    def save(frame, note):
        if not frame.save(str(output), "PNG"):
            raise RuntimeError("盟约截图保存失败")
        return result(note, True)

    if panel_only:
        # Windows denied input. Only observe a panel the player opened themselves.
        waiting = dict(result("PC 自动点击受限 · 请手动打开盟约面板，助手将自动识别"), panelOnly=True)
        if not active() or not _locate(first, True):
            return waiting
        check = read()
        if check.size() != first.size() or not _locate(check, True) or not active():
            return waiting
        return dict(save(check, "已截取手动打开的盟约面板"), manualClose=True)

    point = _locate(first, False)
    if not point or not active():
        return result("等待准备阶段和盟约入口")
    check = read()
    confirmed = _locate(check, False) if check.size() == first.size() else None
    # Template matching and the fixed point may differ by a few pixels between frames.
    tolerance = max(2, round(first.height() / 189 * 2))
    if not confirmed or max(abs(a-b) for a,b in zip(point, confirmed)) > tolerance or not active():
        return result("等待准备画面稳定")
    point = confirmed
    try:
        click(*point)
    except PcClickDenied:
        return dict(result("PC 打开盟约被拒绝 (WinError 5) · 请手动打开盟约面板，助手将自动识别"),
                    panelOnly=True)
    action = f"{first.width()}×{first.height()} · 入口 {point}"
    frames = 0
    last = None
    deadline = monotonic() + 2.5
    while monotonic() < deadline:
        sleep(.08)
        frame = read()
        frames += 1
        last = frame
        if frame.size() != first.size():
            break
        close = _locate(frame, True)
        if close:
            # Close the confirmed panel before file encoding or OCR.
            try:
                click(*close)
            except PcClickDenied:
                return dict(save(frame, "已截取盟约面板 · PC 关闭被拒绝 (WinError 5)"), manualClose=True)
            return save(frame, f"已截取盟约面板 · {action} · 第 {frames} 帧确认 · 关闭 {close}")
    if last is None or last.size() != first.size():
        reason = "未取得同尺寸画面"
    elif _locate(last, False):
        reason = "点击后仍在准备棋盘"
    else:
        reason = "画面已变化，未确认盟约面板"
    return dict(result(f"{reason} · {action} · 检查 {frames} 帧 · 已暂停自动点击"), openingBlocked=True)
