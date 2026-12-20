"""Index raw compressed byte ranges of the final Windows ZIP for HTTP Range updates."""
import hashlib
import json
from pathlib import Path
import struct
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

PREFIX = "StrongholdAssistant/"
INVENTORY = "desktop-files.json"


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def build(path):
    files = []
    names = set()
    with ZipFile(path, "a") as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            name = entry.filename.replace("\\", "/")
            relative = name.removeprefix(PREFIX)
            parts = relative.split("/")
            if (not name.startswith(PREFIX) or relative.lower() in names or
                    any(p in ("", ".", "..") or ":" in p for p in parts) or
                    parts[0].lower() in ("config", ".stronghold-updates", INVENTORY) or
                    entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                raise ValueError(f"Unexpected ZIP entry: {name}")
            names.add(relative.lower())
            with archive.open(entry) as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest().upper()
            files.append((relative, digest, entry))
        # Only previously shipped files are eligible for retirement on a later update.
        inventory = encode({name: digest for name, digest, _ in files})
        archive.writestr(PREFIX + INVENTORY, inventory, ZIP_DEFLATED)
        files.append((INVENTORY, hashlib.sha256(inventory).hexdigest().upper(),
                      archive.getinfo(PREFIX + INVENTORY)))

    rows = []
    with path.open("rb") as stream:
        for name, digest, entry in sorted(files, key=lambda f: f[2].header_offset):
            stream.seek(entry.header_offset)
            magic, n, extra = struct.unpack("<4s22xHH", stream.read(30))
            if magic != b"PK\x03\x04":
                raise ValueError("Invalid local ZIP header")
            rows.append(dict(Name=name, Hash=digest, Offset=stream.tell() + n + extra,
                             Packed=entry.compress_size, Size=entry.file_size, Method=entry.compress_type))
        stream.seek(0)
        full = hashlib.file_digest(stream, "sha256").hexdigest().upper()
    data = encode(dict(Archive=full, Files=rows))
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Desktop index too large")
    path.with_name("desktop-index.json").write_bytes(data)
    print(f"Indexed {len(files)} files in {len(data)} bytes")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
