import base64
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtGui import QImage
from weishu_app.infrastructure import battle_units as vision, capture_devices as capture
from weishu_app.infrastructure.game_catalog import Game

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "debug/screenshot/shop-themes/ursus/ursus-shop-glow.png"
sys.path.insert(0, str(ROOT / "desktop"))
from feedback_server import Store
from runtime_services import handle_runtime


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = Store(Game(), self.folder)
        self.report = dict(created="2026-12-19", issue="场面识别", version="test",
                           source=dict(device="import", actual="file", requested="file"), labels=[])

    def test_dedup(self):
        raw = json.dumps(self.report).encode()
        self.assertEqual(self.store.submit(raw), self.store.submit(raw))
        self.assertEqual(len(self.store.admin(dict(action="list"))), 1)
        self.report["source"]["actual"] = "ADB"
        with self.assertRaises(ValueError):
            self.store.submit(json.dumps(self.report).encode())

    def test_source_reuse(self):
        session = capture.CaptureSession()
        image = QImage(100, 50, QImage.Format_RGB32)
        image.fill(0)
        def read(*args):
            return image
        read.capture_method = "NativePrintWindow"
        session.pc_method = "PrintWindow"
        with (patch("runtime_services.CAPTURE_SESSION", session),
              patch.object(capture, "_connect_pc", return_value=(image, read, 7)),
              patch.object(capture.adb_capture, "connect_mumu", return_value=(image, read)),
              patch.object(capture.adb_capture, "connect_ldplayer", return_value=(image, read))):
            for device in ("pc", "pc", "mumu", "ldplayer"):
                reply = handle_runtime(None, dict(action="capture", device=device, output=str(self.folder/"test.png")))
                self.assertEqual(reply["actual"], "NativePrintWindow" if device == "pc" else "ADB")

    def test_approval(self):
        frame = QImage(1280, 720, QImage.Format_RGB32)
        frame.fill(0)
        path = self.folder / "input.png"
        frame.save(str(path))
        self.report["source"].update(width=1280, height=720)
        self.report.update(image=base64.b64encode(path.read_bytes()).decode(), result=dict(collapsed=False),
                           labels=[dict(row=0, col=i, name="空弦", elite=None) for i in (1,2)])
        key = self.store.submit(json.dumps(self.report).encode())["id"]
        spot = vision.Spot(0, 1, 90, 100, 1, 72, 60, 10, .75)
        with (patch.object(vision, "config_dir", return_value=self.folder),
              patch.object(vision, "locate_spots", return_value=[spot])):
            self.store.admin(dict(action="reject", index=1, id=key))
            self.assertEqual(list(vision._examples()), [])
            req = dict(action="approve", index=0, id=key, name="华法琳", elite=True)
            self.store.admin(req)
            self.assertEqual([(n,e) for n,_,_,e in vision._examples()], [("华法琳", True)])
            with self.assertRaises(ValueError):
                self.store.admin(req)
            self.assertEqual(len(self.store.admin(dict(action="detail", id=key))["decisions"]), 2)

    @unittest.skipUnless(REPLAY.exists(), "无本地乌萨斯样本")
    def test_replay(self):
        from weishu_app.application.scene_analysis import review_scene
        with patch.object(vision, "config_dir", return_value=self.folder):
            image = QImage(str(REPLAY))
            result = review_scene(self.store.game, image)
            self.report["source"].update(width=image.width(), height=image.height())
            labels = [dict(row=u["row"], col=u["col"], name=u["name"], elite=u["elite"])
                      for u in result["units"]]
            self.assertEqual([u["name"] for u in labels], ["烈夏", "旅骨"])
            self.report.update(image=base64.b64encode(REPLAY.read_bytes()).decode(), result=result, labels=labels)
            key = self.store.submit(json.dumps(self.report).encode())["id"]
            self.store.admin(dict(action="approve", id=key, index=1, name="旅骨", elite=None))
            self.assertEqual([n for n, *_ in vision._examples()], ["旅骨"])
            with patch.object(vision, "_available", return_value=None):
                self.assertEqual(review_scene(self.store.game, image)["units"][-1]["name"], "旅骨")
