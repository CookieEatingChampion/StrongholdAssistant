import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.alpha_channel import pack, versions, sha


class ChannelTests(unittest.TestCase):
    def test_compatible_releases(self):
        self.assertEqual(versions(dict(tag_name="v0.3.3", assets=[
            dict(name="placement-v0.2.10.genrs"),dict(name="placement-v0.2.9.genrs")])),
            ("v0.3.3","v0.2.10"))
        with self.assertRaises(ValueError):
            versions(dict(tag_name="v0.4.0", assets=[]))

    def test_model_archive(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)/"runtime"
            out = Path(tmp)/"out"
            (root/"eval-2").mkdir(parents=True)
            (root/"eval-2/games.json").write_bytes(b"private")
            (root/"sh_env.exe").write_bytes(b"sim")
            (root/"models.json").write_bytes(b"{}")
            (root/"alpha_snapshot.exe").write_bytes(b"test")
            pack(root,out,7)
            info=json.loads((out/"payload.json").read_bytes())
            self.assertEqual(info["Revision"],7)
            self.assertEqual(info["Digest"],sha((out/"model.zip").read_bytes()))
            with ZipFile(out/"model.zip") as archive:
                self.assertEqual(set(archive.namelist()),{"models.json","alpha_snapshot.exe"})
                self.assertEqual(info["Files"],{n:sha(archive.read(n)) for n in archive.namelist()})
