# -*- coding: utf-8 -*-
"""MaaFramework OCR 封装：把一张截图丢进去，拿回所有文字框。

- 首次调用才加载 maafw 和 OCR 模型（约 1~3 秒），之后复用 Tasker；
- 模型目录：app/assets/ocr（det.onnx / rec.onnx / keys.txt）；
- 没有安装 maafw 或模型缺失时抛 OcrUnavailable，页面会退化成手动勾选。
"""
from __future__ import annotations

import os
from threading import Lock

from PySide6.QtGui import QImage

from .maa_runtime import prepare_maa
from .paths import ASSETS

MODEL_DIR = os.path.join(ASSETS, "ocr")
MODEL_FILES = ("det.onnx", "rec.onnx", "keys.txt")


class OcrUnavailable(RuntimeError):
    """OCR 依赖/模型不可用。"""


def models_ready() -> tuple[bool, str]:
    for name in MODEL_FILES:
        path = os.path.join(MODEL_DIR, name)
        if not os.path.exists(path) or os.path.getsize(path) < 1024:
            return False, f"缺少 OCR 模型：{os.path.join('assets', 'ocr', name)}"
    prepare_maa()
    try:
        import maa  # noqa: F401
    except Exception as e:
        return False, f"未安装 maafw（{e}），请先 pip install maafw"
    return True, ""


def _to_bgr(img: QImage):
    import numpy as np

    if img.isNull():
        raise OcrUnavailable("图片打不开")
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    buf = img.constBits()
    arr = np.frombuffer(buf, np.uint8).reshape(h, img.bytesPerLine())[:, : w * 3]
    arr = arr.reshape(h, w, 3).copy()
    return arr[:, :, ::-1].copy()          # RGB -> BGR，Maa 习惯的输入顺序


class _ImageController:
    """把 maafw 的 CustomController 接口包成一个最小实现（只用于给 OCR 供图）。"""

    def __new__(cls, image):
        from maa.controller import CustomController

        class ImageController(CustomController):
            def __init__(self, img):
                super().__init__()
                self.image = img

            def connect(self):
                return True

            def request_uuid(self):
                return "weishu-image"

            def start_app(self, intent):
                return False

            def stop_app(self, intent):
                return False

            def screencap(self):
                return self.image

            def click(self, x, y):
                return False

            def swipe(self, x1, y1, x2, y2, duration):
                return False

            def touch_down(self, contact, x, y, pressure):
                return False

            def touch_move(self, contact, x, y, pressure):
                return False

            def touch_up(self, contact):
                return False

            def click_key(self, keycode):
                return False

            def input_text(self, text):
                return False

            def key_down(self, keycode):
                return False

            def key_up(self, keycode):
                return False

        return ImageController(image)


class _Engine:
    def __init__(self) -> None:
        prepare_maa()
        try:
            from maa.pipeline import JOCR, JRecognitionType
            from maa.resource import Resource
            from maa.tasker import Tasker
        except Exception as e:                     # pragma: no cover
            raise OcrUnavailable(f"maafw 导入失败：{e}") from e

        self._JOCR = JOCR
        self._type = JRecognitionType
        self._run_lock = Lock()
        self.res = Resource()
        self.res.use_cpu()
        ok = self.res.post_ocr_model(MODEL_DIR).wait().succeeded
        if not ok:
            raise OcrUnavailable("OCR 模型加载失败，检查 assets/ocr 是否完整")
        import numpy as np
        self.ctrl = _ImageController(np.zeros((16, 16, 3), dtype=np.uint8))
        if not self.ctrl.post_connection().wait().succeeded:
            raise OcrUnavailable("OCR 控制器初始化失败")
        self.tasker = Tasker()
        if not self.tasker.bind(self.res, self.ctrl):
            raise OcrUnavailable("OCR Tasker 绑定失败")

    def run(self, image, **options) -> list[dict]:
        with self._run_lock:
            job = self.tasker.post_recognition(self._type.OCR, self._JOCR(**options), image)
            job.wait()
            if not job.succeeded:
                raise OcrUnavailable("OCR 识别失败")
            task = job.get()
        if not task or not task.nodes:
            return []
        rec = task.nodes[0].recognition
        if not rec:
            return []
        out = []
        results = rec.filtered_results if options.get("expected") else rec.all_results
        for r in results:
            out.append({
                "text": r.text,
                "box": list(r.box) if r.box else [],
                "score": float(r.score or 0),
            })
        out.sort(key=lambda x: (x["box"][1] if len(x["box"]) > 1 else 0,
                                x["box"][0] if x["box"] else 0))
        return out


_ENGINE: _Engine | None = None
_ENGINE_LOCK = Lock()


def _engine() -> _Engine:
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            ready, why = models_ready()
            if not ready:
                raise OcrUnavailable(why)
            _ENGINE = _Engine()
        return _ENGINE


def ocr_image(path: str) -> list[dict]:
    """识别整张截图，返回 [{text, box:[x,y,w,h], score}]。"""
    if not os.path.exists(path):
        raise OcrUnavailable(f"截图不存在：{path}")
    image = QImage(path)
    if image.isNull():
        raise OcrUnavailable(f"图片打不开：{path}")
    return ocr_frame(image)


def ocr_frame(image: QImage) -> list[dict]:
    return _engine().run(_to_bgr(image))


class RegionOcr:
    """同一张图只转换一次，后续用 Maa OCR 的 ROI 参数识别各区域。"""

    def __init__(self, image: QImage) -> None:
        self.image = _to_bgr(image)
        self.engine = _engine()

    def read(self, roi: tuple[int, int, int, int], *, enhance: bool = False, **options) -> list[dict]:
        x, y, width, height = roi
        if not width or not height:
            return []
        if not enhance:
            return self.engine.run(self.image, roi=roi, **options)

        import numpy as np

        crop = self.image[y:y + height, x:x + width]
        gray = crop.max(axis=2)
        low, high = np.percentile(gray, (20, 96))
        if high <= low:
            return []
        gray = np.clip((gray - low) * (255 / (high - low)), 0, 255).astype(np.uint8)
        lines = self.engine.run(np.repeat(gray[:, :, None], 3, axis=2), **options)
        for line in lines:
            if len(line["box"]) == 4:
                line["box"][0] += x
                line["box"][1] += y
        return lines
