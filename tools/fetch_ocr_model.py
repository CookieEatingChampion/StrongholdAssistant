#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""下载 MaaFramework 的 PP-OCRv5 中文模型 -> app/assets/ocr/

    python tools/fetch_ocr_model.py
    python tools/fetch_ocr_model.py --force

模型来自 https://github.com/MaaXYZ/MaaCommonAssets/tree/main/OCR/ppocr_v5/zh_cn
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.request

from logger import Logger

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "app", "assets", "ocr")
BASE = "https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/main/OCR/ppocr_v5/zh_cn"
FILES = {
    "det.onnx": 4748769,
    "rec.onnx": 16517247,
    "keys.txt": 74012,
}
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
}
log = Logger("fetch_ocr_model")


def download(name: str, force: bool = False) -> bool:
    path = os.path.join(OUT, name)
    want = FILES[name]
    if not force and os.path.exists(path) and os.path.getsize(path) == want:
        log.info(f"跳过（已存在）：{name}")
        return True
    url = f"{BASE}/{name}"
    log.info(f"下载 {name} <- {url}")
    req = urllib.request.Request(url, headers=HEADERS)
    tmp = path + ".part"
    try:
        with urllib.request.urlopen(req, timeout=180) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
        size = os.path.getsize(tmp)
        if size != want:
            raise RuntimeError(f"大小不对：{size} != {want}")
        os.replace(tmp, path)
        log.info(f"完成：{name}（{size / 1024 / 1024:.1f} MB）")
        return True
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        log.error(f"失败：{name}: {e}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="重新下载")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    log.step("准备 OCR 模型")
    ok = all(download(name, args.force) for name in FILES)
    if ok:
        log.info(f"模型目录：{OUT}")
        return 0
    log.error("有文件下载失败；不影响手动勾选，但 OCR 不可用。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
