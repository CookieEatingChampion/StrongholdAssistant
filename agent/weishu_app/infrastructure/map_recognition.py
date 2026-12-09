"""将开局截图右上角的地图与本地场地图匹配。"""
from __future__ import annotations

from functools import lru_cache
from itertools import product

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage

from .ban_image import _load_rgb


def _features(image: QImage):
    import numpy as np

    small = image.scaled(48, 28, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    # 聚焦棋盘，降低边缘框和背景对同地形地图的影响。
    colors = _load_rgb(small)[4:25, 4:44].astype("float32")
    centered = colors - colors.mean()
    return centered / (np.linalg.norm(centered) or 1)


@lru_cache(maxsize=32)
def _reference(path: str):
    image = QImage(path)
    return _features(image) if not image.isNull() else None


def match_stage(frame: QImage, box: QRect, references: tuple[tuple[str, str], ...]) -> str | None:
    """容许锚点的少量像素误差，要求绝对相似度和领先幅度同时达标。"""
    import numpy as np

    known = [(sid, _reference(path)) for sid, path in references]
    known = [(sid, template) for sid, template in known if template is not None]
    if not known:
        return None
    scores = np.full(len(known), -1.0)
    templates = np.stack([template for _, template in known])
    for dx, dy, factor in product((0, -.024, .024), (0, -.048, .048), (1, .96, 1.04)):
        sample = QRect(box.x() + round(dx * box.width()), box.y() + round(dy * box.height()),
                       round(box.width() * factor), round(box.height() * factor))
        if sample.isEmpty() or not frame.rect().contains(sample):
            continue
        candidate = _features(frame.copy(sample))
        scores = np.maximum(scores, (templates * candidate).sum(axis=(1, 2, 3)))
    ranking = scores.argsort()
    best = ranking[-1]
    runner_up = scores[ranking[-2]] if len(ranking) > 1 else -1
    if scores[best] >= .94 and scores[best] - runner_up >= .055:
        return known[best][0]
    return None
