"""源码版和打包版共用的 MaaFramework 加载路径。"""
from __future__ import annotations

import importlib.util
import os
import sys

from collections.abc import Callable

from PySide6.QtGui import QImage


CaptureReader = Callable[[bool, bool], QImage]


class GameNotForeground(RuntimeError):
    """The controller is available, but the game is not in the foreground."""


def prepare_maa() -> None:
    if getattr(sys, "frozen", False):
        bin_dir = os.path.join(sys._MEIPASS, "maa", "bin")
    else:
        spec = importlib.util.find_spec("maa")
        bin_dir = os.path.join(os.path.dirname(spec.origin), "bin") if spec and spec.origin else ""

    if bin_dir and os.path.isdir(bin_dir):
        os.environ.setdefault("MAAFW_BINARY_PATH", bin_dir)
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(bin_dir)
            except OSError:
                pass


def capture_image(controller, *, reject_black: bool = False) -> QImage:
    job = controller.post_screencap().wait()
    if not job.succeeded:
        raise RuntimeError("MAA 截图失败")
    frame = job.get()
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        raise RuntimeError("MAA 返回了无效的截图")
    if reject_black and frame.max() <= 12:
        raise RuntimeError("MAA 截图为黑屏")
    height, width = frame.shape[:2]
    # Maa 返回 BGR。复制后图像可独立于 NumPy 数组和控制器使用。
    frame = frame.copy(order="C")
    return QImage(frame.data, width, height, frame.strides[0], QImage.Format_BGR888).copy()
