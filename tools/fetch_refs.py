#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""下载 PRTS 上每个「场地」的官方截图，放到 data/ref/，用于和本地矩阵对照。

    python fetch_refs.py            # 全部 10 图 × 3 场地
    python fetch_refs.py 3          # 只下场地3

文件命名：data/ref/<stageId>_场地<k>.png
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
MAPS = os.path.join(DATA, "maps")
REF = os.path.join(DATA, "ref")
API = "https://prts.wiki/api.php?"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept-Encoding": "gzip, deflate",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://prts.wiki/",
}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
    return raw


def image_url(title: str) -> str | None:
    q = urllib.parse.urlencode({"action": "query", "titles": title,
                                "prop": "imageinfo", "iiprop": "url", "format": "json"})
    j = json.loads(get(API + q).decode())
    for p in j["query"]["pages"].values():
        info = p.get("imageinfo")
        if info:
            return info[0]["url"]
    return None


def main() -> int:
    only = int(sys.argv[1]) if len(sys.argv) > 1 else None
    os.makedirs(REF, exist_ok=True)
    n = 0
    for fn in sorted(os.listdir(MAPS)):
        if not fn.endswith(".json") or fn == "index.json":
            continue
        m = json.load(open(os.path.join(MAPS, fn), encoding="utf-8"))
        num = m["编号"]
        for k in (1, 2, 3):
            if only and k != only:
                continue
            out = os.path.join(REF, f'{m["stageId"]}_场地{k}.png')
            if os.path.exists(out) and os.path.getsize(out) > 1024:
                continue
            title = f"File:卫戍协议规程 战场{num} 场地{k} 地图.png"
            try:
                url = image_url(title)
                if not url:
                    print(f"✗ {title} 不存在")
                    continue
                open(out, "wb").write(get(url))
                n += 1
                print(f"✓ {os.path.basename(out)}")
            except Exception as e:
                print(f"✗ {title}: {e}")
    print(f"共下载 {n} 张 -> {REF}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
