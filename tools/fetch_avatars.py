#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""下载 143 名干员的 PRTS 头像到 assets/avatar/<charId>.png。

PRTS 的文件名是「文件:头像 <干员名>.png」（注意是空格，不是下划线），
用 api.php 批量取 96px 缩略图即可，一次问 40 个。

    python fetch_avatars.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "assets", "avatar")
HDR = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://prts.wiki/",
}


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HDR)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def thumbs(names: list[str]) -> dict[str, str]:
    titles = "|".join(f"文件:头像 {n}.png" for n in names)
    q = urllib.parse.urlencode({"action": "query", "format": "json", "prop": "imageinfo",
                                "iiprop": "url", "iiurlwidth": 96, "titles": titles},
                               safe="|:")
    j = json.loads(http_get("https://prts.wiki/api.php?" + q).decode())
    out = {}
    for page in j.get("query", {}).get("pages", {}).values():
        title = page.get("title", "")
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if not url:
            continue
        name = title.replace("文件:头像 ", "").rsplit(".png", 1)[0]
        out[name] = url
    return out


def main() -> int:
    ops = json.load(open(os.path.join(DATA, "operators.json"), encoding="utf-8"))["operators"]
    os.makedirs(OUT, exist_ok=True)
    todo = []
    for o in ops:
        p = os.path.join(OUT, o.get("formId", o["charId"]) + ".png")
        if o.get("formId"):
            # 同名的默认头像是术师，医疗形态使用本地复刻版资源。
            if not os.path.isfile(p):
                source = os.environ.get("SP_REPO", os.path.join(ROOT, "..", "Stronghold-RL", "Stronghold-Protocol"))
                shutil.copyfile(os.path.join(source, "public", "assets", "char", "avatar",
                                             o["formId"] + "_2.png"), p)
            continue
        if not (os.path.exists(p) and os.path.getsize(p) > 500):
            todo.append(o)
    print(f"待下载 {len(todo)} / {len(ops)}")

    batch = 40
    ok = 0
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        try:
            urls = thumbs([o["干员"] for o in chunk])
        except Exception as e:
            print("批量查询失败:", e)
            continue
        for o in chunk:
            url = urls.get(o["干员"])
            if not url:
                print("✗ 无头像:", o["干员"])
                continue
            try:
                open(os.path.join(OUT, o["charId"] + ".png"), "wb").write(http_get(url))
                ok += 1
            except Exception as e:
                print("✗ 下载失败:", o["干员"], e)
        print(f"  {min(i + batch, len(todo))}/{len(todo)}")
    print(f"完成 {ok} 张 -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
