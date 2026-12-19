"""Opt-in loopback collector. Only /submit should be proxied to other machines."""
import base64
import hashlib
import json
import secrets
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PySide6.QtGui import QImage
from weishu_app.infrastructure.paths import config_dir
from weishu_app.application.scene_analysis import remember_scene

LIMIT = 16 * 1024 * 1024
SOURCES = {
    "pc": {"FramePool", "PrintWindow", "NativePrintWindow", "ScreenDC", "DXGI_DesktopDup_Window", "unknown"},
    "mumu": {"ADB", "unknown"}, "ldplayer": {"ADB", "unknown"},
    "import": {"file"}, "simulator": {"local"},
}


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def decode_image(data):
    raw = base64.b64decode(data, validate=True)
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) < 24:
        raise ValueError()
    width, height = (int.from_bytes(raw[i:i+4], "big") for i in (16, 20))
    if not 0 < width * height <= 16_000_000:
        raise ValueError()
    image = QImage.fromData(raw, "PNG")
    if image.isNull() or (image.width(), image.height()) != (width, height):
        raise ValueError()
    return image


def validate(report):
    if not isinstance(report, dict):
        raise ValueError()
    source = report["source"]
    if not isinstance(report.get("alias", ""), str) or len(report.get("alias", "")) > 36:
        raise ValueError()
    methods = SOURCES[source["device"]]
    if source["actual"] not in methods or source["requested"] not in methods:
        raise ValueError()
    for field in ("version", "issue", "created"):
        if not isinstance(report[field], str) or not 0 < len(report[field]) <= 80:
            raise ValueError()
    labels = report["labels"]
    if not isinstance(labels, list) or len(labels) > 60:
        raise ValueError()
    if report.get("image"):
        image = decode_image(report["image"])
        if (source["width"], source["height"]) != (image.width(), image.height()):
            raise ValueError()
    if labels:
        if not report.get("image") or not isinstance(report.get("result"), dict):
            raise ValueError()
        if type(report["result"]["collapsed"]) is not bool:
            raise ValueError()
    seen = set()
    for item in labels:
        pos = (item["row"], item["col"])
        if (not all(type(i) is int for i in pos) or pos in seen or
                not isinstance(item["name"], str) or len(item["name"]) > 60 or
                (item.get("elite") is not None and type(item["elite"]) is not bool)):
            raise ValueError()
        seen.add(pos)


class Store:
    def __init__(self, game, folder):
        self.game = game
        self.names = sorted({op.name for op in game.operators.values()})
        self.path = folder / "reports.sqlite"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY, received TEXT, version TEXT, device TEXT,
                requested TEXT, actual TEXT, issue TEXT, body BLOB, decisions TEXT, count INTEGER, alias TEXT)""")

    def submit(self, raw):
        data = json.loads(raw)
        json.dumps(data, allow_nan=False, ensure_ascii=False).encode()
        validate(data)
        key = hashlib.sha256(raw).hexdigest()
        src = data["source"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR IGNORE INTO reports VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (key, now(), data["version"], src["device"], src["requested"],
                        src["actual"], data["issue"], raw, "{}", len(data["labels"]), data.get("alias") or "未填写"))
        return {"id": key}

    def admin(self, req):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            if req["action"] == "list":
                rows = db.execute("""SELECT id,received,version,device,requested,actual,issue,
                                  count,decisions,alias FROM reports ORDER BY received DESC""")
                return [dict(row) for row in rows]
            key = req["id"]
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body,decisions FROM reports WHERE id=?", (key,)).fetchone()
            report = json.loads(row["body"])
            decisions = json.loads(row["decisions"])
            if req["action"] == "detail":
                return dict(report=report, decisions=decisions, names=self.names)
            i = req["index"]
            if (type(i) is not int or i < 0 or str(i) in decisions or
                    req["action"] not in ("approve", "reject")):
                raise ValueError()
            label = dict(report["labels"][i])
            if req["action"] == "approve":
                label.update(name=req["name"], elite=req["elite"])
                result = report["result"]
                remember_scene(self.game, decode_image(report["image"]), {
                    "corrections": [label], "collapsed": result["collapsed"],
                    "scale": result.get("scale")}, reviewed=True)
            decisions[str(i)] = dict(action=req["action"], time=now(), label=label)
            db.execute("UPDATE reports SET decisions=? WHERE id=?", (json.dumps(decisions), key))
            return decisions


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *_):
        pass

    def reply(self, code, data, mime="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; "
                         "style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != self.server.local:
            return self.reply(404, b"{}")
        self.reply(200, Path(__file__).with_name("feedback.html").read_bytes(), "text/html")

    def do_POST(self):
        upload = self.path == "/submit"
        if not upload and (self.path != "/admin" or self.headers.get("Host") != self.server.local):
            return self.reply(404, b"{}")
        token = self.server.upload if upload else self.server.admin
        if not secrets.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()):
            return self.reply(403, b"{}")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (LIMIT if upload else 4096):
                return self.reply(413, b"{}")
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError()
            response = self.server.store.submit(raw) if upload else self.server.store.admin(json.loads(raw))
            data = json.dumps(response, ensure_ascii=False, allow_nan=False).encode()
        except (TypeError, ValueError, KeyError, IndexError, RecursionError, OverflowError, RuntimeError):
            return self.reply(400, b"{}")
        except (OSError, sqlite3.Error):
            return self.reply(500, b"{}")
        self.reply(200, data)


def serve(game):
    folder = config_dir() / "feedback"
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", 17863), Handler) as server:
        server.local = "127.0.0.1:17863"
        server.store = Store(game, folder)
        key = folder / "upload.key"
        if not key.exists():
            key.write_text(secrets.token_urlsafe(32), encoding="ascii")
        server.upload = key.read_text(encoding="ascii").strip()
        if len(server.upload) < 32:
            raise ValueError("Invalid upload key")
        server.admin = secrets.token_urlsafe(32)
        print(json.dumps(dict(admin=server.admin, upload=server.upload)), flush=True)
        threading.Thread(target=lambda: (sys.stdin.readline(), server.shutdown()), daemon=True).start()
        server.serve_forever()
