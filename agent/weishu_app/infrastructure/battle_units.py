"""准备阶段棋盘定位和透明小人匹配，所有输入和标签保留在本机。"""


from dataclasses import dataclass, replace
from functools import lru_cache
import json
import logging
from zipfile import BadZipFile
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage

from .ban_image import _load_rgb
from .paths import DATA, ASSETS, config_dir
from .scene_classifier import classifier
from .scene_geometry import ROWS, fit_board, scan


@lru_cache(maxsize=1)
def season():
    return json.loads((Path(DATA) / "operators.json").read_text(encoding="utf-8"))["season"]


def index_path():
    return Path(ASSETS) / "scene" / season() / "units.npz"


@dataclass(frozen=True)
class Spot:
    row: int  # -1 表示备战区
    col: int
    x: int    # 720 高画面中的脚底中心
    y: int
    tier: int
    size: int
    badge_x: int
    badge_y: int
    strength: float


def _grid(width, collapsed, factor, fit):
    center = (3 if collapsed else 3.5) + (2 if fit.left else 0)
    for row, (top, pitch) in enumerate(ROWS[collapsed]):
        for col in range(1, 8):
            x = width / 2 + (col - center) * pitch * fit.scale + fit.dx
            y = 300 + (top - 300 + (98 if collapsed else 90)) * fit.scale + fit.dy
            yield row, col, round(x), round(y), round(x - 31 * factor), round(
                y - ((98 if collapsed else 90) - 90*(1-factor)) * fit.scale)
    for col in range(10):
        # 收起商店时，镜头横移半个备战格，备战区与场地不共享列原点。
        x = width / 2 + (col - (5 if collapsed else 5.5)) * (99 if collapsed else 81) * fit.scale
        y = 300 + (311 if collapsed else 195) * fit.scale + fit.dy
        yield -1, col, round(x), round(y), round(x - 33*factor), round(y - 98*factor*fit.scale)


def _symbols():
    # 阶数只用于缩小候选范围，不代表精锐。斜线为 IV、V、VI。
    masks = np.zeros((6, 21, 21), 'f')
    for y in range(4,17):
        d = round((y - 4) / 3)
        for i, xs in enumerate(((10,), (7,13), (4,10,16), (3,8+d,18-d),
                                (5+d,15-d), (2+d,12-d,17))):
            for x in xs:
                masks[i,y,x-1:x+2] = 1
    a = masks.reshape(6,-1)
    a -= a.mean(axis=1,keepdims=True)
    return a / np.linalg.norm(a, axis=1, keepdims=True)


_SYMBOLS = _symbols()


def _badge(gray, x, y, delta):
    from numpy.lib.stride_tricks import sliding_window_view
    if x < 15 or x + 15 >= gray.shape[1]:
        return 0., 0, 0, 0
    windows = sliding_window_view(gray[y-13-delta:y+14,x-15:x+16], (21,21))
    samples = windows.reshape(-1,441).astype('f')
    samples -= samples.mean(1,keepdims=True)
    norms = np.maximum(np.linalg.norm(samples,axis=1),300)
    scores = (samples @ _SYMBOLS.T) / norms[:,None]
    i,t = np.unravel_index(scores.argmax(), scores.shape)
    return float(scores[i,t]), int(t+1), int(i%11-5), int(i//11-3-delta)


def _presence(gray, x, y, size):
    """Two distinct textured regions reduce false triggers from floors and UI lines."""
    body = gray[y-size:y-3, x-20:x+20]
    if body.shape != (size-3, 40):
        return False
    for part in np.array_split(body, 2):
        if (part.std() < 22 or (np.abs(np.diff(part, axis=1)) > 26).mean() < .13
                or (np.abs(np.diff(part, axis=0)) > 26).mean() < .10):
            return False
    return True


def infer_layout(frame):
    """For unknown shop themes require several badges across two distinct rows."""
    gray = _load_rgb(frame).mean(2, dtype='f')
    badges = scan(gray, _SYMBOLS)
    fits = [fit_board(frame.width(), badges, mode) for mode in (False, True)]
    best = max(fits, key=lambda item: item.quality)
    if (best.support >= 4 and best.rows >= 2 and best.quality >= 3.2
            and sum(_presence(gray, b.x+31, b.y+round(94*best.scale), round(80*best.scale))
                    for b in badges if b.y < 395 and b.score >= .7) >= 2):
        return best.collapsed
    return None


def locate_spots(rgb, collapsed=False, factor=1.):
    gray = rgb.mean(2, dtype='f')
    badges = scan(gray, _SYMBOLS)
    fit = fit_board(rgb.shape[1], badges, collapsed, factor)
    for row, col, x, y, bx, by in _grid(rgb.shape[1], collapsed, factor, fit):
        size = (95 if row < 0 else 85) if collapsed else (82 if row < 0 else 72 + 2*row)
        size = round(size * fit.scale)
        if x < 75 or x + 75 >= gray.shape[1] or y < size+50 or y+34 >= gray.shape[0] or by < 36:
            continue
        # Search windows are smaller than half a cell, so two cells cannot own
        # the same anchor. A raised platform shifts a badge upward, never sideways.
        above, below = (24, 23) if row < 0 else (25, 13)
        hit = max((b for b in badges if abs(b.x-bx) <= 20 and -above <= b.y-by <= below),
                  key=lambda b: b.score, default=None)
        if hit and hit.score >= (.64 if fit.support else .72):
            quality, tier, dx, dy = hit.score, hit.tier, hit.x-bx, hit.y-by
        else:
            # Local fallback for missing/occluded borders, notably the top row.
            quality, tier, dx, dy = _badge(gray, bx, by, 5 if row < 0 else 21)
        if quality < .72 and row == 0 and not collapsed and not hit:
            patch = gray[by-7:by+8,bx-5:bx+8]
            best = max(range(2,10), key=lambda k: patch[2:13,k:k+2].mean())
            if (patch[2:13,best:best+2].mean() > 70 and
                    patch[2:13,best+2:best+4].mean() < 46 and
                    patch[2:13,best:best+2].std() < 26):
                quality, tier, dx, dy = .73, 1, best-5, 0
        foot_x = x + dx if abs(dx) > 3 else x
        foot_y = y + dy if abs(dy) > 3 else y
        if quality < .72 and not (fit.support and quality >= .62 and _presence(gray, foot_x, foot_y, size)):
            # Occlusion rescue still requires independent identity verification.
            if not _presence(gray, x, y, size):
                continue
            tier, dx, dy, foot_x, foot_y = 0, 0, 0, x, y
        # A badge on the next row can intrude into the sides of an empty cell.
        core = gray[foot_y-size:foot_y-3, foot_x-12:foot_x+12]
        if core.std() < 9 or (np.abs(np.diff(core, axis=1)) > 18).mean() < .025:
            continue
        yield Spot(row, col, foot_x, foot_y, tier, size, bx+dx, by+dy, quality)


class Gallery:
    """将带脚底锚点的软掩膜投影到统一采样网格，批量计算加权相关性。"""
    def __init__(self, game, path):
        self.game = game
        with np.load(path, allow_pickle=False) as archive:
            if archive["season"].item() != season():
                raise ValueError("场面索引赛季不匹配")
            self.ids = archive["ids"].tolist()
            self.coarse = archive["coarse"]
            self.features = archive["samples"]
        if (not self.ids or self.features.shape != (len(self.ids), 19*17, 4)
                or self.features.dtype != np.uint8 or self.coarse.shape != (len(self.ids),)):
            raise ValueError("场面索引格式错误")
        self.cache = {}

    def bank(self, tier):
        if tier in self.cache:
            return self.cache[tier]
        # 两个相位、正背面和镜像参与初筛。
        idx = [i for i, key in enumerate(self.ids) if (tier or self.coarse[i]) and key in self.game.operators
               and (not tier or self.game.operators[key].tier == tier)]
        if not idx:
            return None
        data = self.features[idx].astype('f')
        mask = (data[:, :, 3] > 0).astype('f')
        w = mask / np.maximum(mask.sum(1,keepdims=True),1)
        rgb = data[:,:,:3]*255/np.maximum(1,data[:,:,3:])
        rgb -= rgb.mean(2,keepdims=True)*.25
        mean = (rgb*w[:,:,None]).sum(1)
        ref = rgb-mean[:,None,:]
        norm = np.sqrt((ref**2*w[:,:,None]).sum((1,2)))
        self.cache[tier] = (idx, mean, norm, (ref*w[:,:,None]).reshape(len(idx),-1).T.copy(), w.T.copy())
        return self.cache[tier]

    def rank(self, image, spot):
        group = self.bank(spot.tier)
        if group is None:
            return []
        idx, mean, norm, ref, w = group
        y,x = np.mgrid[-19:0,-8:9]
        h,dy,dx = np.mgrid[.78:1.46:.04,-6:9:2,-6:7:2] if spot.tier else np.mgrid[.8:1.32:.05,-4:6:2,-4:6:2]
        u = np.rint(spot.x+dx.ravel()[:,None]+x.ravel()*h.ravel()[:,None]*spot.size/20).astype(int)
        v = np.rint(spot.y+dy.ravel()[:,None]+y.ravel()*h.ravel()[:,None]*spot.size/20).astype(int)
        rgb = image[v.clip(0,image.shape[0]-1),u.clip(0,image.shape[1]-1)]
        rgb = rgb-rgb.mean(2,keepdims=True)*.25
        m = np.stack([rgb[:,:,i]@w for i in range(3)],axis=-1)
        sigma = np.sqrt(np.maximum(1,(rgb**2).sum(2)@w-(m*m).sum(2)))
        corr = (rgb.reshape(len(u),-1)@ref)/np.maximum(400,sigma*norm)
        scores = (corr-np.linalg.norm(m-mean,axis=-1)*.002).max(0)
        best = {}
        for key, value in zip(idx, scores):
            name = self.game.operators[self.ids[key]].name
            best[name] = max(best.get(name,0.),float(value))
        ranked = sorted(best.items(), key=lambda pair:-pair[1])[:3]
        if not spot.tier and ranked and .47 <= ranked[0][1] < .60:
            # 粗检索仅用一帧；可疑位置再用相应阶数的多帧模型验证。
            tier = next(op.tier for op in self.game.operators.values() if op.name == ranked[0][0])
            for name, value in self.rank(image, replace(spot, tier=tier)):
                best[name] = max(best.get(name, 0.), value)
            ranked = sorted(best.items(), key=lambda pair:-pair[1])[:3]
        return ranked

def _similarity(a, b):
    a = a.astype('f') - a.mean(dtype='f')
    b = b.astype('f') - b.mean(dtype='f')
    return float(np.sum(a*b) / max(1., np.linalg.norm(a) * np.linalg.norm(b)))


def _body_matches(body, samples):
    """批量复核实拍样本，容许脚点定位在缩略图上偏移两格。"""
    if not samples or body.shape != (32, 22, 3):
        return ()
    from numpy.lib.stride_tricks import sliding_window_view
    # 比较相同大小的内部区域，不引入补边颜色。
    windows = sliding_window_view(body, (28, 18), axis=(0, 1))
    queries = windows.transpose(0, 1, 3, 4, 2).reshape(25, -1).astype('f')
    queries -= queries.mean(1, keepdims=True)
    queries /= np.maximum(1., np.linalg.norm(queries, axis=1, keepdims=True))
    names, refs = samples
    scores = (queries @ refs).max(axis=0)
    return zip(names, scores)


def _body_bank(examples, tiers):
    valid = [(n, ref) for n, ref, _, _ in examples
             if n in tiers and ref.shape == (32, 22, 3)]
    if not valid:
        return None
    names, refs = zip(*valid)
    data = np.stack(refs)[:, 2:-2, 2:-2].reshape(len(refs), -1).astype('f')
    data -= data.mean(1, keepdims=True)
    data /= np.maximum(1., np.linalg.norm(data, axis=1, keepdims=True))
    return names, data.T.copy()


def _descriptor(rgb, spot):
    # 脚底上方的主体用于身份复核。状态特征仅取阶数右侧的标识区域。
    x, y, size = spot.x, spot.y, spot.size
    body = rgb[y-size:y, x-22:x+22]
    bx, by = spot.badge_x, spot.badge_y
    marker = rgb[by-10:by+10,bx+14:bx+62]
    return body[np.linspace(0,len(body)-1,32).astype(int),::2].astype('uint8'), marker.astype('uint8')


def _status(marker, references):
    # 同一阶数必须有正反例，且两类特征可以分开。没有样本时绝不推断普通。
    support = {True: -1., False: -1.}
    for elite, ref in references:
        if elite is None or marker.shape != ref.shape:
            continue
        support[elite] = max(support[elite], _similarity(marker, ref))
    best = max(support, key=support.get)
    if (min(support.values()) > -1 and support[best] >= .94
            and support[best] - support[not best] > .18 and marker.std() > 20):
        return best
    return None


def _examples():
    path = config_dir() / 'scene' / season()
    # Local corrections take precedence over reviewed submissions of the same crop.
    files = {p.name: p for p in (path / 'reviewed').glob('*.npz')}
    files.update((p.name, p) for p in path.glob('*.npz'))
    for file in sorted(files.values(), key=lambda p: p.stat().st_mtime, reverse=True)[:500]:
        try:
            with np.load(file, allow_pickle=False) as data:
                value = int(data['elite'])
                yield str(data['name']), data['body'], data['marker'], None if value < 0 else bool(value)
        except (OSError, KeyError, ValueError):
            continue


def _available(game):
    path = index_path()
    try:
        return Gallery(game, path)
    except (OSError, ValueError, KeyError, BadZipFile, EOFError) as exc:
        logging.getLogger("stronghold.capture").warning("场面索引加载失败 · %s", exc)
        return None


def _object_shape(tile):
    """Look for detail concentrated at the feet and a dark ×N badge above it."""
    gray = tile.mean(2)
    foot = len(gray) - 6
    def texture(area):
        return ((np.abs(np.diff(area, axis=0)) > 20).mean()
                + (np.abs(np.diff(area, axis=1)) > 20).mean()) / 2

    upper = texture(gray[round(foot*.26):round(foot*.58), 29:67])
    lower = texture(gray[round(foot*.64):foot, 29:67])
    compact = upper < .105 and lower > max(.105, upper * 1.65)
    # Textured backgrounds can hide the silhouette. Check for an X with a
    # neighbouring digit on the same dark capsule, never just a bright digit.
    y, x = np.mgrid[-4:5, -4:5]
    cross = np.abs(np.abs(y)*.75 - np.abs(x)) <= .8
    header = gray[:26, 35:73]
    if (header < 100).mean() < .25:
        return compact, False
    windows = np.lib.stride_tricks.sliding_window_view(header, (9, 25))
    letters = windows[:, :, :, 4:13]
    stroke = letters[:, :, cross].mean(-1)
    contrast = stroke - letters[:, :, ~cross].mean(-1)
    digit = (windows[:, :, :, 13:22] > 145).sum((-1, -2))
    dark = (windows < 105).mean((-1, -2))
    stacked = ((contrast > 48) & (stroke > 130) & (digit >= 9) & (dark > .52)).any()
    return compact, bool(stacked)


def _decide(spot, ranked, conflict, prediction, tiers, compact, stacked, sample_match):
    """Return kind, confirmed name and candidates without pooling unrelated scores."""
    key, score = ranked[0] if ranked else ('', 0.)
    gap = score - (ranked[1][1] if len(ranked) > 1 else 0.)
    template = score >= .60 and gap >= .12
    if sample_match and template:
        return "operator", key if not conflict else "", ranked
    if compact and stacked:
        if template or (prediction and prediction.stable):
            return "unknown", "", []
        return "nonOperator", "", []
    if compact or stacked:
        if not (template and prediction and prediction.stable and prediction.name == key):
            return "unknown", "", []
    if prediction is None:
        return "operator", key if template and not conflict else "", ranked

    name = prediction.name
    if prediction.stable:
        if name not in tiers:
            return "unknown", "", []
        # A high model score may challenge, but cannot overrule, a strong
        # contradictory template or tier. The UI displays the model hit first.
        choices = [(name, prediction.score)] + [(n, s) for n, s in ranked if n != name][:2]
        aligned = not spot.tier or tiers[name] == spot.tier
        supported = key == name and score >= .48
        unanimous = prediction.votes == 4 and prediction.score >= .85 and spot.tier
        confirmed = (aligned and not conflict and not (template and key != name)
                     and (supported or unanimous))
        return "operator", name if confirmed else "", choices
    if template and not conflict and (name == key or score >= .78):
        return "operator", key, ranked
    if prediction.score < .30 and not template:
        return "unknown", "", []
    return "operator", "", ranked


def read_units(game, frame, *, collapsed=False, factor=1., field_only=False, bench_only=False):
    gallery = _available(game)
    model = classifier()
    examples = list(_examples())
    tiers = {op.name: op.tier for op in game.operators.values()}
    samples = _body_bank(examples, tiers)
    rgb = _load_rgb(frame).astype('f')
    results = []
    for spot in locate_spots(rgb, collapsed, factor):
        if bench_only and (spot.row >= 0 or spot.badge_y < 490):
            continue
        if field_only and (spot.row < 0 or spot.badge_y >= 400):
            continue
        body, marker = _descriptor(rgb, spot)
        scores = dict(gallery.rank(rgb, spot)) if gallery else {}
        # 透视与脚底光圈可能让脚点偏低。只复核有可靠徽标的临界候选，
        # 合并竞争者，避免挑选某次搜索中恰好较大的分差。
        if (gallery and spot.row >= 0 and spot.tier and spot.strength >= .85
                and .50 <= max(scores.values(), default=0.) < .60):
            for name, value in gallery.rank(rgb, replace(spot, y=spot.y + 5)):
                scores[name] = max(scores.get(name, 0.), value)
        for name, ref, _, _ in examples:
            if name in tiers and body.shape == ref.shape and (not spot.tier or tiers[name] == spot.tier):
                value = _similarity(body, ref)
                if value >= .86:
                    scores[name] = max(scores.get(name, 0.), value)
        conflict = False
        matches = set()
        for name, value in _body_matches(body, samples):
            if value >= .94:
                matches.add(name)
                scores[name] = max(scores.get(name, 0.), float(value))
                # 实拍身份和徽标矛盾时，展示候选供核对，不自动认定。
                if spot.tier and tiers[name] != spot.tier:
                    conflict = True
        ranked = sorted(scores.items(), key=lambda item: -item[1])[:3]
        tile = rgb[spot.y-spot.size-24:spot.y+6, spot.x-48:spot.x+48].astype('uint8')
        compact, stacked = _object_shape(tile)
        prediction = None
        if model is not None:
            try:
                prediction = model.predict(tile)
                # Preserve the original crop for ordinary matches. Large sprites
                # can extend outside it, especially with the shop collapsed.
                if (not prediction.stable and spot.tier and not compact and not stacked
                        and spot.strength >= .7 and not matches):
                    half = round(spot.size * .86)
                    mid = spot.badge_y + round(spot.size * .6)
                    height = round(half * 1.16)
                    if (half <= spot.x <= rgb.shape[1]-half and height <= mid <= rgb.shape[0]-height):
                        wide = rgb[mid-height:mid+height, spot.x-half:spot.x+half].astype('uint8')
                        other = model.predict(wide)
                        if (other.stable and tiers.get(other.name) == spot.tier
                                and (other.name == prediction.name or
                                     (ranked and other.name == ranked[0][0]))):
                            prediction = other
            except Exception as exc:
                logging.getLogger("stronghold.capture").warning("场面模型推理失败，回退到模板 · %s", exc)
                model = None
        kind, key, ranked = _decide(spot, ranked, conflict, prediction, tiers, compact, stacked,
                                    bool(ranked and ranked[0][0] in matches))
        if not spot.tier and not key:
            continue
        elite = _status(marker, [(e,m) for n,_,m,e in examples if n == key]) if key and spot.tier else None
        results.append(dict(row=spot.row, col=spot.col, x=spot.x, y=spot.y, size=spot.size,
                            badgeX=spot.badge_x, badgeY=spot.badge_y, tier=spot.tier,
                            name=key, kind=kind, elite=elite,
                            candidates=[dict(name=n, score=round(s,3)) for n,s in ranked]))
    return results, gallery is not None or model is not None


def save_corrections(game, frame, corrections, *, collapsed=False, factor=1., reviewed=False):
    """仅用户显式确认时保存两块小样本。坐标必须在本帧的棋盘或备战区内。"""
    from hashlib import sha256
    from uuid import uuid4

    folder = config_dir() / 'scene' / season()
    if reviewed:
        folder /= 'reviewed'
    names = {op.name for op in game.operators.values()}
    rgb = _load_rgb(frame).astype('f')
    spots = {(s.row,s.col):s for s in locate_spots(rgb,collapsed,factor)}
    entries = []
    for item in corrections:
        spot = spots.get((item['row'],item['col']))
        name, elite = item['name'], item.get('elite')
        if spot is None or name not in names or (elite is not None and type(elite) is not bool):
            raise ValueError("请重新识别并检查干员或位置")
        body, marker = _descriptor(rgb,spot)
        digest = sha256(body.tobytes()+marker.tobytes()).hexdigest()
        entries.append((folder/(digest+'.npz'), name, body, marker, elite if spot.tier else None))
    folder.mkdir(parents=True,exist_ok=True)
    for path, name, body, marker, elite in entries:
        tmp = folder/(uuid4().hex+'.tmp')
        with tmp.open('wb') as stream:
            np.savez_compressed(stream, name=name, body=body, marker=marker, elite=-1 if elite is None else int(elite))
        tmp.replace(path)
    return len(entries)
