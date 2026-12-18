"""Validate offline idle renders and index normalized color/alpha samples for matching."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def export_index(base, season):
    """只发布识别器使用的采样点，保留相位顺序，排除原图、文件路径和用户留样。"""
    with np.load(base / "features.npz", allow_pickle=False) as source:
        paths = source["paths"]
        if not len(paths) or len(paths) % 16:
            raise ValueError("Expected eight mirrored frame pairs per view")
        idx = np.flatnonzero(np.arange(len(paths)) % 4 < 2)
        ids = [paths[i].split("/")[0] for i in idx]
        x0, y0, x1, y1 = source["boxes"][idx].T
        scale = 48 / np.maximum(x1-x0, y1-y0)
        step = (208-y0) * scale / 20
        anchor = (128-(x0+x1)/2)*scale + 23.5
        bottom = 47-(y1-208)*scale
        y, x = np.mgrid[-19:0, -8:9]
        u = np.rint(anchor[:, None] + x.ravel()*step[:, None]).astype(int)
        v = np.rint(bottom[:, None] + y.ravel()*step[:, None]).astype(int)
        samples = source["rgba"][idx[:, None], v.clip(0, 47), u.clip(0, 47)]
        valid = (u >= 0) & (u < 48) & (v >= 0) & (v < 48) & (samples[:, :, 3] > 190)
        samples[~valid] = 0
    out = ROOT / "assets" / "scene" / season / "units.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, season=season, ids=ids, coarse=idx % 16 < 2, samples=samples)
    print(f"{len(set(ids))} operators, {len(ids)} descriptors, {out.stat().st_size} bytes")


def build():
    catalog = json.loads((ROOT / 'assets/data/operators.json').read_text(encoding='utf-8'))
    base = ROOT / 'debug/spine' / catalog['season']
    report = json.loads((base / 'manifest.json').read_text(encoding='utf-8'))
    expected = {f"{op['charId']}/{view}" for op in catalog['operators'] for view in ('front', 'back')}
    if report['errors'] or set(report['rendered'] + report['missing']) != expected:
        raise ValueError('Incomplete render manifest')
    names, features, boxes = [], [], []
    for key in report['rendered']:
        for i in range(report['frames']):
            for suffix in ('', '_mirror'):
                name = f'{key}/idle_{i}{suffix}.png'
                with Image.open(base / name) as im:
                    rgba = im.convert('RGBA')
                alpha = np.array(rgba.getchannel('A'))
                y, x = np.where(alpha > 10)
                if len(x) < 500 or min(x.min(), y.min()) == 0 or max(x.max(), y.max()) >= report['size'] - 1:
                    raise ValueError(f'Empty or clipped: {name}')
                if suffix and not np.array_equal(alpha, normal[:, ::-1]):
                    raise ValueError(f'Bad mirror: {name}')
                if not suffix:
                    normal = alpha
                box = (x.min(), y.min(), x.max()+1, y.max()+1)
                thumb = rgba.crop(box)
                thumb.thumbnail((48, 48), Image.Resampling.LANCZOS)
                tile = Image.new('RGBA', (48, 48))
                tile.paste(thumb, ((48-thumb.width)//2, 48-thumb.height))
                features.append(np.array(tile.convert('RGBa')))
                names.append(name)
                boxes.append(box)
    # Last channel is the soft mask. Keep the original render and pivot for alignment.
    np.savez_compressed(base / 'features.npz', paths=names, boxes=boxes, rgba=features)
    export_index(base, catalog["season"])
    print(f'Validated {len(names)} poses, {len(report["missing"])} missing views')


if __name__ == '__main__':
    build()
