"""准备并启动 MFAAvalonia。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path
from zipfile import ZipFile


PROJECT = Path(__file__).resolve().parent.parent
PREVIEW = PROJECT / "assets"
VERSION = "v2.16.6"
ARCHIVE = f"MFAAvalonia-{VERSION}-win-x64.zip"
SHA256 = "01c5bd3747c50e1d302a69e4c5b728b956e4b3ede5eedfdb19afe546de072313"
DOWNLOAD = f"https://github.com/MaaXYZ/MFAAvalonia/releases/download/{VERSION}/{ARCHIVE}"
PYTHON = PROJECT / ".venv" / "Scripts" / "python.exe"


def install(archive: Path, destination: Path) -> Path:
    if not archive.is_file():
        partial = archive.with_suffix(".tmp")
        try:
            with urllib.request.urlopen(DOWNLOAD, timeout=90) as response, partial.open("wb") as out:
                shutil.copyfileobj(response, out)
            partial.replace(archive)
        finally:
            partial.unlink(missing_ok=True)
    with archive.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != SHA256:
            raise RuntimeError(f"MFAAvalonia 下载包校验失败，请检查 {archive}\n官方地址 {DOWNLOAD}")
    with ZipFile(archive) as package:
        exe = next((entry for entry in package.namelist()
                    if Path(entry).name == "MFAAvalonia.exe"), None)
        if not exe:
            raise RuntimeError("官方压缩包里没有找到 MFAAvalonia.exe")
        package.extractall(destination)
    return destination / exe


def prepare() -> Path:
    if os.name != "nt" or not PYTHON.is_file():
        raise RuntimeError("需要 Windows x64 和 .venv 中已装好依赖的 Python")
    dependencies = subprocess.run(
        [str(PYTHON), "-c", "import maa, numpy, PySide6"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if dependencies.returncode:
        error = dependencies.stderr.strip().splitlines()[-1:] or ["Python 无法加载试用版依赖"]
        raise RuntimeError(
            f"开局识别依赖不可用（{error[0]}）。"
            "请用 .venv 中的 Python 安装 requirements.txt 后重新启动。"
        )
    cache = PROJECT / ".tools"
    cache.mkdir(exist_ok=True)
    destination = cache / f"StrongholdAssistant-MFAA-{VERSION}"
    exe = next(destination.rglob("MFAAvalonia.exe"), None)
    if exe is None:
        exe = install(cache / ARCHIVE, destination)
    root = exe.parent
    shutil.copyfile(PREVIEW / "interface.json", root / "interface.json")
    pipeline = json.loads((PREVIEW / "resource/pipeline/opening.json").read_text(encoding="utf-8"))
    command = pipeline["StrongholdOpening"]
    command["exec"] = str(PYTHON)
    command["args"] = [str(PROJECT / "agent" / "opening_report.py"), "{IMAGE}", str(root / "preview-output")]
    config = root / "resource" / "pipeline" / "opening.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(pipeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "Assets").mkdir(exist_ok=True)
    shutil.copyfile(PREVIEW / "chibi-portrait-icon.ico", root / "Assets" / "logo.ico")
    return exe


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="准备试用目录，暂不打开窗口")
    parser.add_argument("--sample", action="store_true", help="先用仓库中的示例截图生成报告")
    args = parser.parse_args()
    exe = prepare()
    if args.sample:
        subprocess.run([str(PYTHON), str(PROJECT / "agent" / "opening_report.py"),
                        str(PROJECT / "assets/samples/ban_view2.jpg"),
                        str(exe.parent / "preview-output")], check=True)
    print(f"MFAAvalonia 试用入口 {exe}")
    if not args.prepare_only:
        subprocess.Popen([str(exe)], cwd=exe.parent)


if __name__ == "__main__":
    main()
