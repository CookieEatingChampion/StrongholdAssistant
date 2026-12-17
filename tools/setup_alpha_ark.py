"""Install Archettto/alpha-ark separately from the desktop worker. Python 3.11+."""
import hashlib
import io
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen
from zipfile import ZipFile

from start_alpha_ark import WEIGHTS

REV = "832e8b46e581e0ad26911746934d6c0d6ba3df75"
SHA = "2f6f8092734a810ca501490b37a2b08d1420f7af2c9432d6ddb63468e418ef94"
RELEASE = "https://github.com/Archettto/alpha-ark/releases/download/v0.3.0/"
DATA = "data/versions/act3autochess-v3_1_1/"


def download(url, digest):
    print("Downloading", url, flush=True)
    content = bytearray()
    for attempt in range(3):
        headers = {"Range": f"bytes={len(content)}-"} if content else {}
        try:
            with urlopen(Request(url, headers=headers), timeout=120) as response:
                if response.status != 206:
                    content.clear()
                while chunk := response.read(65536):
                    content.extend(chunk)
            if hashlib.sha256(content).hexdigest() == digest:
                return bytes(content)
            content.clear()
        except (OSError, IncompleteRead):
            if attempt == 2:
                raise
    raise ValueError("SHA-256 mismatch: " + url)


def unpack(archive, home):
    # The pinned patch contains only newly added JSON files. No Git dependency.
    prefix = "alpha-ark-" + REV + "/"
    with ZipFile(io.BytesIO(archive)) as source:
        for member in source.namelist():
            name = member.removeprefix(prefix)
            if member.endswith("/") or not (name.startswith("training/") or
                    name in ("engine/tables_v3_1_1.json", "NOTICE.md", "LICENSE")):
                continue
            path = home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source.read(member))
        patch = source.read(prefix + "data/sp-data.patch").decode()
        (home / DATA).mkdir(parents=True, exist_ok=True)
        for block in patch.split("+++ b/" + DATA)[1:]:
            name, hunk, *lines = block.split("\ndiff --git ", 1)[0].splitlines()
            if not hunk.startswith("@@ -0,0 ") or Path(name).name != name:
                raise ValueError("Unexpected data patch")
            body = "\n".join(line[1:] for line in lines if line.startswith("+"))
            json.loads(body)
            (home / DATA / name).write_bytes(body.encode())


def install(home):
    marker = home / ".revision"
    if not marker.exists() or marker.read_text() != REV or not all((home / path).is_file() for path in
            ("training/train/gen/serve_gen.py", "engine/tables_v3_1_1.json", DATA + "chess.json")):
        unpack(download("https://codeload.github.com/Archettto/alpha-ark/zip/" + REV, SHA), home)
        marker.write_text(REV)
    for name, digest in WEIGHTS.items():
        path = home / ("verified-" + name)
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            path.write_bytes(download(RELEASE + name, digest))


if __name__ == "__main__":
    if sys.maxsize < 2**32 or not (3, 11) <= sys.version_info[:2] <= (3, 13):
        raise SystemExit("Please install 64-bit Python 3.11 to 3.13.")
    cache = Path(os.environ["LOCALAPPDATA"]) / "StrongholdAssistant" / "AlphaArk"
    home = cache / REV
    install(home)
    env = cache / ("cpu-" + sys.implementation.cache_tag)
    python = env / "Scripts/python.exe"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True)
    if subprocess.run([python, "-c", "import numpy, torch"], stderr=subprocess.DEVNULL).returncode:
        subprocess.run([python, "-m", "pip", "install", "numpy"], check=True)
        subprocess.run([python, "-m", "pip", "install", "torch", "--index-url",
                        "https://download.pytorch.org/whl/cpu"], check=True)
    subprocess.run([python, "-B", str(Path(__file__).with_name("start_alpha_ark.py"))],
                   env=dict(os.environ, ALPHA_ARK_HOME=str(home)), check=True)
