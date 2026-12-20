"""Build an optional Windows update from two already packaged desktop archives."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

FIRST_DELTA = (1, 0, 8)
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
    with ZipFile(current) as new:
        return write_patch(current, base, target, new, inventory(previous), index(new))


def write_patch(current, base, target, new, before, after):
    output = current.with_name(f"{NAME}{base}-to-{target}.zip")
    temp = output.with_suffix(".tmp")
    keep = {n: h for n, (h, _) in after.items() if n in before and before[n] == h}
    # Windows treats case-only renames as replacements. Ship the new spelling
    # in the payload, never also schedule that path for removal.
    target_paths = {name.lower() for name in after}
    removed = {n: h for n, h in before.items() if n.lower() not in target_paths}
    manifest = json.dumps(dict(Base=base, Target=target, Keep=keep, Removed=removed))
    if len(manifest) > 8 * 1024 * 1024 or len(keep) + len(removed) > 50000:
        return
    with ZipFile(temp, "w", ZIP_DEFLATED) as patch:
        patch.writestr("delta.json", manifest)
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



def version(tag):
    if re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        return tuple(map(int, tag[1:].split(".")))
    return ()


def history(releases, target):
    """Only stable releases whose clients understand the existing delta format."""
    bases = {}
    for release in releases:
        tag = release["tag_name"]
        if release["draft"] or release["prerelease"] or not (FIRST_DELTA <= version(tag) < version(target)):
            continue
        for asset in release["assets"]:
            if asset["name"] == f"{NAME}{tag}.zip":
                bases[tag] = asset.get("digest") or ""
    return sorted(bases.items(), key=lambda item: version(item[0]), reverse=True)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(path):
    with ZipFile(path) as archive:
        return {name: h for name, (h, _) in index(archive).items()}


def cache_index(path, hashes):
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf8") as output:
        json.dump(hashes, output, ensure_ascii=False)
    tmp.replace(path)


def previous_index(tag, checksum, cache):
    # Key caches by the release asset itself, not by a mutable version label.
    key = checksum.removeprefix("sha256:")
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Missing release asset SHA-256")
    file = cache / (key + ".json.gz")
    if file.exists():
        try:
            with gzip.open(file, "rt", encoding="utf8") as stream:
                hashes = json.load(stream)
            if isinstance(hashes, dict) and hashes and all(
                    isinstance(h, str) and re.fullmatch("[A-F0-9]{64}", h) for h in hashes.values()):
                return hashes
        except (OSError, EOFError, ValueError):
            pass
    with TemporaryDirectory() as work:
        old = Path(work) / "base.zip"
        subprocess.run(["gh", "release", "download", tag, "--pattern", f"{NAME}{tag}.zip",
                        "--output", str(old)], check=True, timeout=180)
        if digest(old) != key:
            raise ValueError("Downloaded archive digest mismatch")
        hashes = inventory(old)
        cache_index(file, hashes)
        return hashes


def build_history(current, target, cache):
    if not version(target):
        return
    pages = subprocess.check_output(
        ["gh", "api", "--paginate", "--slurp", "repos/{owner}/{repo}/releases?per_page=100"],
        timeout=120)
    bases = history((r for page in json.loads(pages) for r in page), target)
    cache.mkdir(parents=True, exist_ok=True)
    with ZipFile(current) as new:
        after = index(new)
        cache_index(cache / (digest(current) + ".json.gz"), {n: h for n, (h, _) in after.items()})
        built = 0
        for tag, checksum in bases:
            try:
                before = previous_index(tag, checksum, cache)
                if write_patch(current, tag, target, new, before, after):
                    built += 1
                else:
                    print(f"::notice::{tag} needs the full installer.")
            except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
                print(f"::warning::Skipping {tag}: {error}")
        print(f"Published candidates: {built}/{len(bases)} direct updates to {target}.")


if __name__ == "__main__":
    if sys.argv[1] == "--history":
        build_history(Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
    else:
        build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4])
