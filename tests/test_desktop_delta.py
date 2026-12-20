import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

from tools import desktop_delta as delta


class DesktopDeltaTests(unittest.TestCase):
    def test_direct_reconstruction_from_multiple_versions(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            shared = os.urandom(65536)
            versions = {
                "v1.0.8": {"app": b"old", "obsolete": b"remove"},
                "v1.0.21": {"app": b"intermediate", "extra": b"temporary"},
                "v1.0.22": {"app": b"recent", "extra": b"new"},
                "v1.0.23": {"app": b"current", "extra": b"new"},
            }
            releases = []
            for tag, files in versions.items():
                files["shared"] = shared
                archive = root / (tag + ".zip")
                with ZipFile(archive, "w", ZIP_DEFLATED) as z:
                    for name, content in files.items():
                        z.writestr(delta.PREFIX + name, content)
                releases.append(dict(tag_name=tag, draft=False, prerelease=False, assets=[
                    dict(name=delta.NAME + tag + ".zip", digest="sha256:" + delta.digest(archive))]))
            target = "v1.0.23"
            releases.extend([dict(releases[0], draft=True, tag_name="v1.0.14"),
                             dict(releases[0], prerelease=True, tag_name="v1.0.15")])

            def download(cmd, **kwargs):
                Path(cmd[-1]).write_bytes((root / (cmd[3] + ".zip")).read_bytes())

            with patch.object(delta.subprocess, "check_output",
                              return_value=json.dumps([releases[:2], releases[2:]])), patch.object(
                    delta.subprocess, "run", side_effect=download) as fetch:
                for _ in range(2):
                    delta.build_history(archive, target, root / "cache")
                self.assertEqual(fetch.call_count, 3)
            for base, old in list(versions.items())[:-1]:
                with ZipFile(root / f"{delta.NAME}{base}-to-{target}.zip") as z:
                    manifest = json.loads(z.read("delta.json"))
                    self.assertEqual((manifest["Base"], manifest["Target"]), (base, target))
                    result = old.copy()
                    for name in manifest["Removed"]:
                        del result[name]
                    for name in z.namelist():
                        if name != "delta.json":
                            result[name.removeprefix(delta.PREFIX)] = z.read(name)
                    self.assertEqual(result, versions[target])
                    self.assertIn("shared", manifest["Keep"])

    def test_windows_runtime_case_change(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            old, new = root / "old.zip", root / "new.zip"
            shared = os.urandom(8192)
            for archive, name in [(old, "VCRUNTIME140.dll"), (new, "vcruntime140.dll")]:
                with ZipFile(archive, "w") as z:
                    z.writestr(delta.PREFIX + "app", shared)
                    z.writestr(delta.PREFIX + name, b"runtime")
            with ZipFile(delta.build(old, new, "v1.0.19", "v1.0.24")) as z:
                manifest = json.loads(z.read("delta.json"))
                self.assertEqual(manifest["Removed"], {})
                self.assertEqual(list(manifest["Keep"]), ["app"])
                self.assertEqual(z.read(delta.PREFIX + "vcruntime140.dll"), b"runtime")

    def test_filter(self):
        def row(tag, draft=False, prerelease=False):
            return dict(tag_name=tag, draft=draft, prerelease=prerelease,
                        assets=[dict(name=delta.NAME + tag + ".zip", digest="digest")])
        releases = [row("v1.0.7"), row("v1.0.8"), row("v1.0.10", True), row("v1.0.11", False, True),
                    row("v1.0.12-beta"), row("v1.0.23"), row("v1.0.24"), row("v1.0.22")]
        self.assertEqual([tag for tag, _ in delta.history(releases, "v1.0.23")], ["v1.0.22", "v1.0.8"])
