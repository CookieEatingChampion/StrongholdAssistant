"""Locate tier badges independently of board positions, then fit the camera."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class Badge:
    x: int
    y: int
    tier: int
    score: float
    radius: int


def _squares(gray):
    # Compare the square's border against a narrow band just inside it.
    table = np.pad(gray.astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    h, w = gray.shape
    x0, x1 = max(22, w//2-570), min(w-22, w//2+520)
    y0, y1 = 80, min(h-22, 590)
    if x1 <= x0 or y1 <= y0:
        return []

    def total(r):
        # Use strided views instead of allocating index arrays for each radius.
        lo, hi = -r, r+1
        def corner(dy, dx):
            return table[y0+dy:y1+dy:2, x0+dx:x1+dx:2]
        return corner(hi, hi) - corner(lo, hi) - corner(hi, lo) + corner(lo, lo)

    proposals = []
    for radius in (11, 13, 15):
        inner = total(radius-2)
        ring = (total(radius+1)-inner)/(24*radius)
        band = (inner-total(radius-5))/(24*(radius-3))
        score = ring - band
        mask = (score > 34) & (band < 84)
        peak = np.pad(score, 1)
        ys, xs = np.where(mask)
        values = score[ys, xs]
        for i in range(3):
            for j in range(3):
                keep = values >= peak[ys+i, xs+j]
                ys, xs, values = ys[keep], xs[keep], values[keep]
        proposals.extend((float(s), x0+2*int(j), y0+2*int(i), radius)
                         for i, j, s in zip(ys, xs, values))
    return sorted(proposals, reverse=True)[:120]


def scan(gray, symbols):
    squares = _squares(gray)
    if not squares:
        return []
    _, x, y, radii = np.array(squares, dtype=int).T
    dy, dx = np.mgrid[-2:3, -2:3].reshape(2, -1)
    best = np.zeros(len(x))
    hits = {}
    for scale in (.9, 1., 1.1):
        q = np.rint(np.arange(-10, 11) * scale).astype(int)
        rows = y[:, None, None] + dy[:, None] + q
        cols = x[:, None, None] + dx[:, None] + q
        pixels = gray[rows[:, :, :, None], cols[:, :, None, :]].reshape(len(x), -1, 441).astype('f', copy=False)
        pixels -= pixels.mean(-1, keepdims=True)
        norms = np.maximum(np.linalg.norm(pixels, axis=-1), 300)
        scores = (pixels @ symbols.T) / norms[:, :, None]
        for i in np.where(scores.max((1, 2)) > np.maximum(.57, best))[0]:
            j, k = np.unravel_index(scores[i].argmax(), scores[i].shape)
            best[i] = scores[i, j, k]
            hits[i] = Badge(int(x[i]+dx[j]), int(y[i]+dy[j]), int(k+1), float(best[i]), int(radii[i]))
    found = []
    for hit in sorted(hits.values(), key=lambda b: -b.score):
        if not any(abs(hit.x-b.x) < 16 and abs(hit.y-b.y) < 16 for b in found):
            found.append(hit)
    return sorted(found, key=lambda b: (b.y, b.x))


ROWS = {
    False: ((103, 65.5), (156, 68), (212, 70), (273, 73.5)),
    True: ((148, 78), (210, 82), (279, 86), (353, 90)),
}


@dataclass(frozen=True)
class Fit:
    collapsed: bool
    scale: float = 1.
    dx: int = 0
    dy: int = 0
    left: bool = False
    support: int = 0
    rows: int = 0
    quality: float = 0.


def fit_board(width, badges, collapsed, factor=1.):
    """Vote on a common camera transform. Keep elevated tiles out of the fit."""
    reliable = [b for b in badges if b.score >= .70 and b.y < (395 if collapsed else 310)]
    if len(reliable) < 3:
        return Fit(collapsed)
    x = np.array([b.x for b in reliable])
    y = np.array([b.y for b in reliable])
    center = 3 if collapsed else 3.5
    geometry = ROWS[collapsed]
    tops, pitches = np.array(geometry, dtype=float).T
    tops += 90*(1-factor)
    scales, ys = np.mgrid[.90:1.121:.02, -30:31:3].reshape(2, -1, 1)
    vertical = y[:,None] - ((tops-300)*scales[:,:,None] + 300 + ys[:,:,None])
    row = np.abs(vertical).argmin(axis=2)
    dy = np.take_along_axis(vertical, row[:,:,None], axis=2)[:,:,0]
    pitch = pitches[row] * scales
    rel = x-width/2 + 31*factor
    col = np.rint(rel/pitch + center)
    dx = rel - (col-center)*pitch
    best = Fit(collapsed)
    for left in (False, True):
        cols = col + (2 if left else 0)
        valid = (cols>=1) & (cols<=7) & (abs(dy)<=8) & (abs(dx)<=23)
        for shift in range(-18,19,3):
            error = (dy/9)**2 + ((dx-shift)/10)**2
            support = valid & (error < 1)
            votes = np.where(support, 1-.55*error, 0).sum(axis=1)
            votes -= (abs(scales[:,0]-1)*2 + abs(ys[:,0])*.005 + abs(shift)*.01)
            i = votes.argmax()
            if votes[i] <= best.quality or support[i].sum() < 3:
                continue
            sel = support[i]
            best = Fit(collapsed, round(float(scales[i,0]),2),
                       round(float(np.median(dx[i,sel]))),
                       round(float(ys[i,0]+np.median(dy[i,sel]))), left,
                       int(sel.sum()), len(set(row[i,sel])), float(votes[i]))
    return best
