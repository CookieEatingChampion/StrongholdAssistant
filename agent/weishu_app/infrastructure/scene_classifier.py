"""Local character classifier. Keep out-of-season logits when measuring uncertainty."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import logging
import os
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .paths import config_dir, INSTALL_DIR

_LOG = logging.getLogger("stronghold.capture")
_MODEL = "sprite-model.onnx"
_LABELS = "sprite-model-classes.json"
# The model and ordered labels are a pair. Only load the verified export, including
# when discovering a neighbouring installation outside our own config directory.
_DIGESTS = {
    _MODEL: "c9c5e2c1952f7bd41cc2d221fd3ec815a028539ec43d25a8a805ef26db582e61",
    _LABELS: "2a3f8d1aa4398ea6147d4fbe301ed48600d07be219617393c4855c1d99d2b250",
}


def _folders():
    override = os.environ.get("STRONGHOLD_SCENE_MODEL_DIR")
    if override:
        yield Path(override)
        return
    yield config_dir() / "scene" / "operator-model"
    root = Path(INSTALL_DIR)
    if root.name == "backend":
        root = root.parent
    yield root / "debug/liuxing/v2.0.25/流形终端/app/assets/operator-model"
    for base in (root, root.parent):
        yield base / "流形终端/app/assets/operator-model"
        yield base / "流形终端-v2.0.25/流形终端/app/assets/operator-model"
        yield base / "流形终端-v2.0.14/流形终端/app/assets/operator-model"
    if local := os.environ.get("LOCALAPPDATA"):
        yield Path(local) / "Programs/流形终端/assets/operator-model"


@dataclass(frozen=True)
class Prediction:
    name: str
    score: float
    gap: float
    votes: int

    @property
    def stable(self):
        return self.votes >= 3 and self.score >= .70 and self.gap >= .35


class Classifier:
    def __init__(self, folder):
        import onnxruntime as ort

        files = {}
        for name, digest in _DIGESTS.items():
            path = folder / name
            if path.stat().st_size > 8_000_000:
                raise ValueError("unexpected model size")
            data = path.read_bytes()
            if sha256(data).hexdigest() != digest:
                raise ValueError(f"unrecognized scene model or labels: {name}")
            files[name] = data
        self.names = json.loads(files[_LABELS])
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self.session = ort.InferenceSession(files[_MODEL], sess_options=options,
                                            providers=["CPUExecutionProvider"])
        if (self.session.get_inputs()[0].shape != [1, 3, 192, 160]
                or self.session.get_outputs()[0].shape != [1, len(self.names)]):
            raise ValueError("unexpected scene model layout")

    def predict(self, tile):
        # Match the review image and three nested crops anchored near the feet.
        image = QImage(tile.data, tile.shape[1], tile.shape[0], tile.strides[0], QImage.Format_RGB888)
        scores = []
        for left, top, right, bottom in ((0, 0, 105, 118), (7, 9, 98, 118),
                                         (12, 20, 93, 117), (15, 27, 90, 117)):
            x, y = round(left * tile.shape[1] / 105), round(top * tile.shape[0] / 118)
            w = round(right * tile.shape[1] / 105) - x
            h = round(bottom * tile.shape[0] / 118) - y
            crop = image.copy(x, y, w, h).scaled(160, 192, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            crop = crop.convertToFormat(QImage.Format_RGB888)
            rgb = np.frombuffer(crop.constBits(), dtype=np.uint8).reshape(192, 160, 3)
            tensor = rgb.transpose(2, 0, 1)[None].astype("f") / 255.
            logits = self.session.run(["logits"], {"image": tensor})[0][0]
            prob = np.exp(logits - logits.max())
            scores.append(prob / prob.sum())
        scores = np.stack(scores)
        mean = scores.mean(0)
        first, second = np.argsort(-mean)[:2]
        name = self.names[first]
        if name == "暴躁铁皮":
            name = "“暴躁铁皮”"
        return Prediction(name, float(mean[first]), float(mean[first] - mean[second]),
                          int((scores.argmax(1) == first).sum()))


@lru_cache(maxsize=1)
def _load(folder, stamps):
    try:
        return Classifier(folder)
    except Exception as exc:  # ONNX Runtime raises provider-specific exceptions.
        _LOG.warning("场面模型不可用，回退到模板 · %s", exc)
        return None


def classifier():
    for folder in _folders():
        try:
            stamps = tuple((folder / name).stat().st_mtime_ns for name in _DIGESTS)
        except FileNotFoundError:
            continue
        except OSError as exc:
            _LOG.warning("场面模型读取失败 · %s", exc)
            continue
        if (model := _load(folder, stamps)) is not None:
            return model
    return None
