"""Local 流形终端 v2.0.25 adapter. Never promote a raw top-1 to a confirmed name."""
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory

from PySide6.QtGui import QPainter, QColor

from .ban_image import _load_rgb
from .battle_units import _grid, _SYMBOLS
from .paths import INSTALL_DIR
from .scene_classifier import _DIGESTS, _folders
from .scene_geometry import fit_board, scan

# Only run the reviewed local release. The weights on their own are also
# supported, via the separate in-process ONNX fallback.
_RELEASE = {
    "index.html": "bb205efd0131392a520122e070ee7c475b2a2c0ba8bedeab9e5a368b197ef2a0",
    "server.mjs": "f9c0f09a5592c8f94b18452f587e9b637151650d06205209e9e71905db11f1c5",
    "runtime/node.exe": "1a86b01b32f129527aaf4226c334a8f75a0d318fd021c9f05112f3b8bac08c25",
    **{"assets/operator-model/" + key: value for key, value in _DIGESTS.items()},
}


def installation():
    override = os.environ.get("SHCALC_APP_DIR")
    folders = [Path(override)] if override else (
        folder.parent.parent for folder in _folders() if folder.parent.name == "assets")
    for folder in folders:
        if (folder / "index.html").is_file() and all(
                (folder / name).is_file() and sha256((folder / name).read_bytes()).hexdigest() == digest
                for name, digest in _RELEASE.items()):
            return folder.resolve()
    return None


def crop_field(client, frame, factor):
    """Keep original resolution and origin. Cut below the field, pad for OCR."""
    gray = _load_rgb(frame).mean(2, dtype="f")
    badges = scan(gray, _SYMBOLS)
    fit = fit_board(frame.width(), badges, True, factor)
    grid = [cell for cell in _grid(frame.width(), True, factor, fit) if cell[0] >= 0]
    last = max(c[5] for c in grid)
    # If the back row has units, their feet extend into the equipment badge
    # band. Mask only the interfering badges in that band.
    cutoff = min(400, last + 37)
    occupied = any(abs(b.y-last) <= 30 and b.score >= .62 for b in badges)
    bottom = min(480, max(c[3] for c in grid)+15) if occupied else cutoff
    ratio = client.height()/720
    result = client.convertToFormat(client.Format.Format_RGB32)
    painter = QPainter(result)
    try:
        fill = QColor(32, 32, 32)
        painter.fillRect(0, round(bottom*ratio), client.width(), client.height(), fill)
        for badge in badges:
            if cutoff <= badge.y < bottom+18:
                r = round((badge.radius+4)*ratio)
                painter.fillRect(round(badge.x*ratio)-r, round(badge.y*ratio)-r, 2*r+1, 2*r+1, fill)
    finally:
        painter.end()
    return result, grid, fit


def crop_bench(client):
    # Retain the covenant strip for the full screenshot OCR and the original
    # coordinate system. Equipment badges are above the reserve row.
    result = client.convertToFormat(client.Format.Format_RGB32)
    painter = QPainter(result)
    try:
        ratio = client.height()/720
        top = round(125*ratio)
        painter.fillRect(0, top, client.width(), round(490*ratio)-top, QColor(32, 32, 32))
    finally:
        painter.end()
    return result


def run(app, field, bench):
    root = Path(INSTALL_DIR)
    if root.name == "backend":
        root = root.parent
    script = root / "tools/run_liuxing.cjs"
    with TemporaryDirectory(prefix="stronghold-scene-") as folder:
        files = [str(Path(folder) / name) for name in ("field.png", "bench.png")]
        for image, file in zip((field, bench), files):
            if not image.save(file, "PNG"):
                raise OSError("无法保存临时识别区域")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, SHCALC_APP_DIR=str(app), SHCALC_PORT=str(port))
        proc = subprocess.run([str(app / "runtime/node.exe"), str(script), "--scene", *files],
                              env=env, cwd=root, capture_output=True, timeout=115,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            error = proc.stderr.decode("utf8", "replace")
            if "Cannot find module 'puppeteer-core'" in error:
                raise RuntimeError("缺少 puppeteer-core")
            raise RuntimeError("流形本地服务或浏览器运行失败")
        data = json.loads(proc.stdout)
        if data["modelSha256"] != _DIGESTS["sprite-model.onnx"]:
            raise ValueError("模型校验失败")
        return data["regions"]


def _key(item):
    a = item["anchor"]
    return a["centerX"], a["centerY"]


def map_units(game, data, width, grid, fit, factor, *, bench=False):
    if bench:
        grid = [cell for cell in _grid(width, True, factor, fit) if cell[0] == -1]
    names = {o.name.strip("“”"): o.name for o in game.operators.values()}
    identities = {_key(i): i for i in data["identities"]}
    cards = {c["operatorId"]: c["text"] for c in data["cards"]}
    accepted = {(a["id"], a["score"]) for a in data["accepted"]}
    result = {}
    for match in data["matches"]:
        x, y = _key(match)
        bx, by = round(x*width/1920), round(y*720/1080)
        if not (490 <= by <= 574 if bench else 90 <= by < 400):
            continue
        row, col, _, _, gx, gy = min(grid, key=lambda c: (c[4]-bx)**2 + (c[5]-by)**2)
        if abs(gx-bx) > (44 if bench else 36) or not -34 <= by-gy <= 27:
            continue
        anchor = match["anchor"]
        other = identities.get((x, y))
        operator = match.get("operator")
        preset = (operator, round(match["score"]*100))
        choices = match["identityTop3"]
        ranked = {names[i["name"].strip("“”")]: i["score"] for i in choices
                  if i["name"].strip("“”") in names}
        name, accepted_name = "", ""
        # Form is a per-position observation, independent of identity acceptance.
        form = (other or {}).get("form") or match.get("form")
        elite = {"normal": False, "elite": True}.get(form)
        if other:
            if other["status"] == "accepted":
                accepted_name = other["name"]
                name = names.get(accepted_name.strip("“”"), "")
                if name:
                    ranked[name] = other["fusedScore"]
        elif preset in accepted and operator in cards:
            card = cards[operator]
            accepted_name = card[2]
            canonical = next((i["name"] for i in choices if i.get("presetOperatorId") == operator), accepted_name)
            name = names.get(accepted_name.strip("“”"), "") or names.get(canonical.strip("“”"), "")
            if name:
                ranked[name] = match["score"]
                # Final confirmed card includes skin-specific state corrections.
                if len(card) > 6 and card[3] == "已识别":
                    elite = {"普通": False, "精锐": True}.get(card[6], elite)
            accepted.remove(preset)
        candidates = sorted(ranked, key=lambda n: (n == name, ranked[n]), reverse=True)[:3]
        size = round((95 if bench else 85) * fit.scale)
        foot_x = bx + round((33 if bench else 31) * factor)
        foot_y = by + round((98*factor if bench else 98 - 90*(1-factor)) * fit.scale)
        if not (48 <= foot_x <= width-48 and size+24 <= foot_y <= 714):
            continue
        unit = dict(row=row, col=col, x=foot_x, y=foot_y, size=size, badgeX=bx, badgeY=by,
                    tier=anchor.get("colorTier") or anchor.get("glyphTier") or 0, name=name,
                    elite=elite, kind="operator" if name else "unknown",
                    candidates=[dict(name=n, score=round(ranked[n], 3)) for n in candidates])
        previous = result.get((row, col))
        if previous is None or (not previous["name"] and name):
            result[row, col] = unit
    return [result[key] for key in sorted(result)]
