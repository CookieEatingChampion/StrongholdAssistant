"""Channel v1 uses fixed adapter filenames. Only verified data files may come from upstream."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen
from zipfile import ZipFile, ZIP_DEFLATED

CHANNEL = "alpha-win-v1"
BASE = "v0.3.2"
GEN = "v0.2.0"
REPO = "Archettto/alpha-ark"


def sha(data):
    return hashlib.sha256(data).hexdigest().upper()


def latest():
    req = Request(f"https://api.github.com/repos/{REPO}/releases/latest")
    with urlopen(req, timeout=30) as response:
        return json.load(response)


def versions(release):
    version = release["tag_name"]
    if not re.fullmatch(r"v0\.3\.\d+", version) or int(version.split(".")[-1]) < 2:
        raise ValueError("Review engine and season compatibility for " + version)
    generators = [a["name"][10:-6] for a in release["assets"]
                  if re.fullmatch(r"placement-v0\.2\.\d+\.genrs", a["name"])]
    return version, max([GEN, *generators], key=lambda v: int(v.split(".")[-1]))


def download(root, release, econ, gen):
    assets = {a["name"]: a for a in release["assets"]}
    targets = {}
    if econ != BASE:
        for suffix in ("", ".json"):
            targets["econ-"+econ+suffix] = "econ-"+BASE+suffix
    if gen != GEN:
        targets["placement-"+gen+".genrs"] = "placement-"+GEN+".genrs"
    for name, dest in targets.items():
        with urlopen(f"https://github.com/{REPO}/releases/download/{econ}/{name}", timeout=90) as r:
            data = r.read(50_000_001)
        if len(data)>50_000_000 or assets[name]["digest"] != "sha256:"+sha(data).lower():
            raise ValueError("Unexpected upstream digest: "+name)
        (root/dest).write_bytes(data)


def pack(root, out, revision):
    metadata = json.loads((root/"models.json").read_bytes())
    files = {}
    out.mkdir(exist_ok=True, parents=True)
    archive = out/"model.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED) as z:
        for f in sorted(root.rglob("*")):
            if f.is_file() and f.name!="sh_env.exe" and not f.relative_to(root).parts[0].startswith("eval-"):
                name = f.relative_to(root).as_posix()
                files[name] = sha(f.read_bytes())
                z.write(f, name)
    data = archive.read_bytes()
    info = dict(metadata, Channel=CHANNEL, Revision=revision, Digest=sha(data), Size=len(data), Files=files)
    (out/"payload.json").write_text(json.dumps(info), encoding="utf8")


if __name__ == "__main__":
    action, folder = sys.argv[1:3]
    root = Path(folder)
    if action == "pack":
        pack(root, Path(sys.argv[3]), int(os.environ["GITHUB_RUN_NUMBER"]))
    elif action == "prepare":
        root.mkdir(exist_ok=True,parents=True)
        econ, gen = BASE, GEN
        old = None
        if Path("previous.json").exists():
            old = json.loads(base64.b64decode(json.loads(Path("previous.json").read_bytes())["payload"]))
        # An adapter-only rebuild of the pinned baseline must also work offline.
        if os.environ.get("GITHUB_EVENT_NAME") != "push" or (
                old and (old["Economy"],old["Placement"]) != (BASE,GEN)):
            release = latest()
            econ, gen = versions(release)
            download(root, release, econ, gen)
        metadata = dict(Economy=econ, Placement=gen, Engine=BASE, Season="V3_1_1")
        if old:
            for key in ("Economy","Placement"):
                if int(metadata[key].split(".")[-1]) < int(old[key].split(".")[-1]):
                    raise ValueError("Refusing model downgrade")
            if os.environ.get("GITHUB_EVENT_NAME")=="schedule" and all(old[k]==v for k,v in metadata.items()):
                sys.exit(0)
        (root/"models.json").write_text(json.dumps(metadata), encoding="utf8")
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            print("publish=true",file=f)
