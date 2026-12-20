import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZIP_DEFLATED
import zlib

from tools.desktop_index import build, PREFIX, INVENTORY


class DesktopIndexTests(unittest.TestCase):
    def test_signed_ranges(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "app.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr(PREFIX + "模型/测试.bin", b"model" * 2000, ZIP_DEFLATED)
                archive.writestr(PREFIX + "stored", b"raw")
                archive.writestr(PREFIX + "empty", b"")
            build(path)
            raw = path.read_bytes()
            index = json.loads(path.with_name("desktop-index.json").read_bytes())
            self.assertEqual(index["Archive"], hashlib.sha256(raw).hexdigest().upper())
            self.assertEqual(len(index["Files"]), 4)
            with ZipFile(path) as archive:
                for entry in index["Files"]:
                    start = entry["Offset"]
                    data = raw[start:start + entry["Packed"]]
                    if entry["Method"] == ZIP_DEFLATED:
                        data = zlib.decompress(data, -15)
                    self.assertEqual(data, archive.read(PREFIX + entry["Name"]))
                    self.assertEqual(entry["Hash"], hashlib.sha256(data).hexdigest().upper())
                self.assertEqual(len(json.loads(archive.read(PREFIX + INVENTORY))), 3)

    def test_reject_reserved_paths(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "app.zip"
            for name in ["../app", "config/test", ".stronghold-updates/file", INVENTORY, "APP"]:
                with ZipFile(path, "w") as archive:
                    archive.writestr(PREFIX + "app", b"")
                    archive.writestr(PREFIX + name, b"")
                with self.assertRaises(ValueError):
                    build(path)
