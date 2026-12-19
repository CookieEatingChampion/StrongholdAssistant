"""Offline experiment for scene review crops. Prints evidence only, never assigns an operator."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TOKENS = ROOT.parent / "Stronghold-RL/Stronghold-Protocol/public/assets/token/avatar"
SIDE = 32


def gradient_features(gray):
    gy, gx = np.gradient(gray)
    m = np.hypot(gx, gy)
    return np.stack((gx, gy), axis=-1) / (m[..., None] + 18)


def build_bank(tokens, equipment):
    """Center each icon on a neutral background with space for its outline."""
    keys, refs = [], []
    for kind, folder in (("summon", tokens), ("item", equipment)):
        if not folder.is_dir():
            raise ValueError(f"Missing icon directory: {folder}")
        for path in sorted(folder.glob("*.png")):
            with Image.open(path) as image:
                rgba = image.convert("RGBA")
            box = rgba.getchannel("A").point(lambda x: 255 if x >= 210 else 0).getbbox()
            if not box:
                continue
            art = rgba.crop(box)
            art.thumbnail((SIDE - 4, SIDE - 4), Image.Resampling.LANCZOS)
            tile = Image.new("RGBA", (SIDE, SIDE))
            tile.paste(art, ((SIDE - art.width) // 2, (SIDE - art.height) // 2))
            alpha = np.asarray(tile.getchannel("A"), dtype="f") / 255.
            gray = np.asarray(tile.convert("L"), dtype="f") * alpha + (1 - alpha) * 160
            ref = gradient_features(gray).ravel()
            ref -= ref.mean()
            norm = np.linalg.norm(ref)
            if norm < 0.05 * np.sqrt(ref.size):
                continue
            keys.append((kind, path.stem))
            refs.append(ref / norm)
    if not keys:
        raise ValueError("No usable icons")
    return keys, np.stack(refs).T.copy()


def rank_icons(crop, bank):
    """Normalized gradient correlation at several scales around the foot."""
    keys, refs = bank
    height = round(96 * crop.height / crop.width)
    if not 72 <= height <= 144:
        raise ValueError("Expected a single upright scene preview crop")
    image = crop.convert("L").resize((96, height), Image.Resampling.LANCZOS)
    scores = np.full(len(keys), -1., dtype="f")
    for size in range(26, 57):
        scale = SIDE / size
        width, h = round(96 * scale), round(height * scale)
        gray = np.asarray(image.resize((width, h), Image.Resampling.LANCZOS), dtype="f")
        gray = gradient_features(gray)
        x = (width - SIDE) // 2
        radius = round(12 * scale)
        area = gray[max(0, h - SIDE - round(16 * scale)):, x - radius:x + SIDE + radius]
        windows = np.lib.stride_tricks.sliding_window_view(area, (SIDE, SIDE), axis=(0, 1))
        pixels = windows.transpose(0, 1, 3, 4, 2).reshape(-1, refs.shape[0]).copy()
        pixels -= pixels.mean(1, keepdims=True)
        norm = np.maximum(np.linalg.norm(pixels, axis=1, keepdims=True), 0.1 * np.sqrt(refs.shape[0]))
        corr = (pixels @ refs) / norm
        scores = np.maximum(scores, corr.max(axis=0))
    return [(keys[i], float(scores[i])) for i in np.argsort(-scores)]


def model_probe(folder):
    """Optional local comparison for the 192x160 RGB classifier. No files are copied."""
    import onnxruntime as ort

    names = json.loads((folder / "sprite-model-classes.json").read_text(encoding="utf-8-sig"))
    session = ort.InferenceSession(str(folder / "sprite-model.onnx"), providers=["CPUExecutionProvider"])
    if (session.get_inputs()[0].shape != [1, 3, 192, 160]
            or session.get_outputs()[0].shape != [1, len(names)]):
        raise ValueError("Unexpected classifier input or class count")

    def predict(crop):
        # Coordinates relative to a 105 x 118 review tile, from full tile to tighter body.
        for box in [(0, 0, 105, 118), (7, 9, 98, 118), (12, 20, 93, 117), (15, 27, 90, 117)]:
            bounds = tuple(round(v * scale) for v, scale in zip(box, (crop.width / 105, crop.height / 118) * 2))
            rgb = crop.convert("RGB").crop(bounds).resize((160, 192), Image.Resampling.LANCZOS)
            tensor = np.asarray(rgb, dtype="f").transpose(2, 0, 1)[None] / 255.
            logits = session.run(None, {session.get_inputs()[0].name: tensor})[0][0]
            dist = np.exp(logits - logits.max())
            best = dist.argmax()
            print(f"  {bounds}  {names[best]}  softmax={dist[best] / dist.sum():.3f}")

    return predict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--tokens", type=Path, default=TOKENS)
    parser.add_argument("--items", type=Path, default=ROOT / "assets/equip")
    parser.add_argument("--model-dir", type=Path, help="Optional extracted operator-model directory")
    parser.add_argument("--box", type=int, nargs=4, action="append", metavar=("X", "Y", "W", "H"),
                        help="Repeat for each full preview tile, or omit for one pre-cropped tile.")
    args = parser.parse_args()
    bank = build_bank(args.tokens, args.items)
    predict = model_probe(args.model_dir) if args.model_dir else None
    print(f"Usable icons: {len(bank[0])}")
    with Image.open(args.image) as image:
        for x, y, w, h in args.box or [(0, 0, *image.size)]:
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > image.width or y + h > image.height:
                parser.error("Invalid crop bounds")
            crop = image.crop((x, y, x + w, y + h))
            ranked = rank_icons(crop, bank)
            print((x, y, w, h), "  ".join(f"{k}/{n} {v:.3f}" for (k, n), v in ranked[:3]))
            if predict:
                predict(crop)


if __name__ == "__main__":
    main()
