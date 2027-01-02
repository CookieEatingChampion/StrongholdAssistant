"""Build the offline coach runtime from pinned inputs. No developer paths in the package."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "models/alphaark"


def package(destination, simulation=False):
    for line in (MODEL / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split()
        if hashlib.sha256((MODEL / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"AlphaArk checksum mismatch: {name}")
    destination.mkdir(exist_ok=True, parents=True)
    (ROOT / ".tools").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tools") as tmp:
        source = Path(tmp)
        with ZipFile(MODEL / "engine-source.zip") as archive:
            archive.extractall(source)
        shutil.copyfile(ROOT / "tools/alpha_snapshot.rs", source / "src/bin/alpha_snapshot.rs")
        # MinGW can lose non-ASCII characters in the Windows user temp path.
        env = dict(os.environ, TMP=tmp, TEMP=tmp, CARGO_PROFILE_RELEASE_DEBUG="0",
                   CARGO_PROFILE_RELEASE_LTO="off", CARGO_PROFILE_RELEASE_CODEGEN_UNITS="16")
        subprocess.run(["cargo", "build", "--locked", "--release", "--bin", "alpha_snapshot",
                        *(["--bin", "sh_env"] if simulation else []), "--target-dir", str(source / "target")], cwd=source, check=True, env=env)
        shutil.copyfile(source / "target/release/alpha_snapshot.exe", destination / "alpha_snapshot.exe")
        if simulation:
            shutil.copyfile(source / "target/release/sh_env.exe", destination / "sh_env.exe")
    (destination/"serve-v1").write_bytes(b"1")
    with ZipFile(MODEL / "season.zip") as archive:
        archive.extractall(destination)
    for name in ("econ-v0.3.2", "econ-v0.3.2.json", "placement-v0.2.0.genrs",
                 "engine-source.zip", "LICENSE", "NOTICE.md", "README.md"):
        shutil.copyfile(MODEL / name, destination / name)
    shutil.copyfile(ROOT / "tools/alpha_snapshot.rs", destination / "alpha_snapshot.rs")


if __name__ == "__main__":
    package(Path(sys.argv[1]).resolve(), "--simulation" in sys.argv)
