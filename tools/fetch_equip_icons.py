#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""下载 70 件装备的图标 → app/assets/equip/<装备名>.png

PRTS 的文件名是「文件:卫戍协议 道具 <装备名>.png」。
缺失的会回落到「文件:技能 <装备名>.png」，再缺就跳过（界面用色块兜底）。

    python tools/fetch_equip_icons.py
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
OUT = os.path.join(ROOT, "app", "assets", "equip")

HDR = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept-Encoding": "gzip, deflate",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://prts.wiki/",
}
BATCH = 35


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HDR)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
    return raw


def query(titles: list[str]) -> dict[str, str]:
    q = urllib.parse.urlencode({"action": "query", "format": "json", "prop": "imageinfo",
                                "iiprop": "url", "iiurlwidth": 96,
                                "titles": "|".join(titles)}, safe="|:")
    j = json.loads(http_get("https://prts.wiki/api.php?" + q).decode())
    out = {}
    for page in j.get("query", {}).get("pages", {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if url:
            out[page["title"]] = url
    return out


def main() -> int:
    items = json.load(open(os.path.join(DATA, "equipment.json"), encoding="utf-8"))["items"]
    os.makedirs(OUT, exist_ok=True)
    todo = [i["name"] for i in items
            if not os.path.exists(os.path.join(OUT, i["name"] + ".png"))]
    print(f"待下载 {len(todo)}/{len(items)}")

    got = 0
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        titles = [f"文件:卫戍协议 道具 {n}.png" for n in chunk]
        urls = query(titles)
        for name, title in zip(chunk, titles):
            url = urls.get(title) or urls.get(f"文件:技能 {name}.png")
            if not url:
                alt = query([f"文件:技能 {name}.png"])
                url = alt.get(f"文件:技能 {name}.png")
            if not url:
                print("✗ 无图标:", name)
                continue
            try:
                open(os.path.join(OUT, name + ".png"), "wb").write(http_get(url))
                got += 1
            except Exception as e:
                print("✗ 下载失败:", name, e)
        print(f"  {min(i + BATCH, len(todo))}/{len(todo)}")
    print(f"完成 {got} 张 -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
