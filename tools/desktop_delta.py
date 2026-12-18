"""Build an optional Windows update from two already packaged desktop archives."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from zipfile import ZipFile, ZIP_DEFLATED

PREFIX = "StrongholdAssistant/"
NAME = "StrongholdAssistant-Desktop-win-x86_64-"


def index(archive):
    files = {}
    names = set()
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        path = entry.filename.replace("\\", "/")
        relative = path.removeprefix(PREFIX)
        parts = relative.split("/")
        if (not path.startswith(PREFIX) or relative.lower() in names or
                any(p in ("", ".", "..") or ":" in p for p in parts) or
                parts[0].lower() in ("config", ".stronghold-updates")):
            raise ValueError(f"Unexpected package path {path}")
        names.add(relative.lower())
        with archive.open(entry) as stream:
            files[relative] = (hashlib.file_digest(stream, "sha256").hexdigest().upper(), entry)
    return files


def build(previous, current, base, target):
    if not all(re.fullmatch(r"v\d+\.\d+\.\d+", tag) for tag in (base, target)):
        return
    if tuple(map(int, base[1:].split("."))) >= tuple(map(int, target[1:].split("."))):
        return
    output = current.with_name(f"{NAME}{base}-to-{target}.zip")
    temp = output.with_suffix(".tmp")
    with ZipFile(previous) as old, ZipFile(current) as new:
        before, after = index(old), index(new)
        keep = {n: h for n, (h, _) in after.items() if n in before and before[n][0] == h}
        removed = {n: h for n, (h, _) in before.items() if n not in after}
        if {n.lower() for n in removed}.intersection(n.lower() for n in after):
            return  # A case-only rename needs the full updater.
        with ZipFile(temp, "w", ZIP_DEFLATED) as patch:
            patch.writestr("delta.json", json.dumps(dict(Base=base, Target=target, Keep=keep, Removed=removed)))
            for name, (_, entry) in after.items():
                if name not in keep:
                    with new.open(entry) as source, patch.open(PREFIX + name, "w") as dest:
                        shutil.copyfileobj(source, dest, 1024 * 1024)
    if temp.stat().st_size >= current.stat().st_size:
        temp.unlink()
        return
    temp.replace(output)
    print(f"{len(keep)} reused, {len(after)-len(keep)} changed, {len(removed)} obsolete. "
          f"{output.stat().st_size:,} / {current.stat().st_size:,} bytes")
    return output


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4])
