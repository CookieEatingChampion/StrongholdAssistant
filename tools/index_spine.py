"""Validate offline idle renders and index normalized color/alpha samples for matching."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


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
    print(f'Validated {len(names)} poses, {len(report["missing"])} missing views')


if __name__ == '__main__':
    build()
