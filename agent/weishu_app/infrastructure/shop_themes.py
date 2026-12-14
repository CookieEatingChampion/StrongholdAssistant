"""商店主题特征。桌面端直接在已捕获的帧上匹配 Maa 的局部模板。"""
from functools import lru_cache
import json
from pathlib import Path

from PySide6.QtGui import QImage

from .ban_image import _load_rgb
from .paths import ASSETS

RESOURCE = Path(ASSETS) / "resource"
THEMES = {"original": "卫戍协议终端", "ursus": "乌萨斯齐心团", "closure": "可露希尔"}


@lru_cache(maxsize=1)
def _nodes():
    return {key: value for file in ("shop_themes", "scene")
            for key, value in json.loads((RESOURCE / "pipeline" / (file + ".json")).read_text(encoding="utf-8")).items()}


def _gray(image):
    import numpy as np

    rgb = _load_rgb(image)
    return (rgb[:, :, 0] * .299 + rgb[:, :, 1] * .587 + rgb[:, :, 2] * .114).astype(np.float32)


@lru_cache(maxsize=32)
def _template(path: str):
    import numpy as np

    gray = _gray(QImage(str(RESOURCE / "image" / path)))
    # 冻结会覆盖纵向蓝色渐变，徽标只对比每行的横向轮廓。
    gray -= gray.mean(axis=1, keepdims=True) if "/equipment" in path else gray.mean()
    return gray / max(float(np.linalg.norm(gray)), 1.)


def _matches(frame: QImage, name: str, dx: int = 0) -> bool:
    return match_score(frame, name, dx) >= _nodes()[name]["threshold"]


def match_score(frame: QImage, name: str, dx: int = 0) -> float:
    """匹配小范围内的亮度相关性，允许缩放取整造成的偏移。"""
    import numpy as np

    node = _nodes()[name]
    x, y, w, h = node["roi"]
    x += dx
    if x < 0 or x + w > frame.width():
        return 0.
    best = 0.
    pixels = _gray(frame.copy(x, y, w, h))
    for path in node["template"]:
        ref = _template(path)
        windows = np.lib.stride_tricks.sliding_window_view(pixels, ref.shape)
        axis = -1 if name.endswith("Equipment") else (-2, -1)
        centered = windows - windows.mean(axis=axis, keepdims=True)
        norms = np.sqrt(np.einsum("ijkl,ijkl->ij", centered, centered))
        scores = np.einsum("ijkl,kl->ij", centered, ref) / np.maximum(norms, 1.)
        best = max(best, float(scores.max()))
    return best


def shop_theme(frame: QImage) -> str:
    for theme in ("original", "ursus"):
        if _matches(frame, theme + "Refresh", frame.width() - 1280):
            return theme
    return "closure"


def themed_slots(frame: QImage, theme: str):
    # 商品按右侧对齐，最左格随升本变化。空位不显示价格。
    for index in reversed(range(6)):
        left = frame.width() - 344 - index * 162
        if left < 0:
            continue
        if theme == "ursus":
            # 空位鹰徽也有斜边，阶数牌还必须有高对比度的罗马数字。
            if not _matches(frame, "ursusTier", left - 450):
                continue
            if _gray(frame.copy(left + 10, 518, 36, 16)).std() < 28:
                continue
        if _matches(frame, theme + "Price", left - 450):
            equipment = _matches(frame, theme + "Equipment", left - 450)
            yield left, "equipment" if equipment else "operator"


def round_theme(frame: QImage) -> str | None:
    for theme in ("original", "ursus"):
        if _matches(frame, theme + "Round", frame.width() // 2 - 640):
            return theme
    return None


def themed_battle(frame: QImage) -> bool:
    return any(_matches(frame, theme + "Battle", frame.width() // 2 - 640)
               for theme in ("original", "ursus"))


def matches_zheya(frame: QImage, left: int) -> bool:
    """冻结卡上 OCR 只读出“折”时用两个字的轮廓区分折桠与折光。"""
    return _matches(frame, "originalZheya", left - 612)
