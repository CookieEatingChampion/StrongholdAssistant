#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 data/maps/*.json 里的「场地」矩阵画成俯视图（PNG + SVG），并生成对照页。

    python render_maps.py              # 全部
    python render_maps.py m06          # 只画一场
    python render_maps.py --contact 3  # 只出台词...出「场地3」拼图

产物：
    data/preview/<stageId>_场地<k>.png / .svg
    data/preview/contact_场地<k>.png     10 张图拼一张，方便一眼过一遍
    data/preview/compare.html            官方截图（data/ref）与矩阵并排
    data/preview/index.html              总览
"""
from __future__ import annotations

import html
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
MAPS = os.path.join(DATA, "maps")
OUT = os.path.join(DATA, "preview")
REF = os.path.join(DATA, "ref")

FONT = "C:/Windows/Fonts/msyh.ttc"
CELL = 40
PAD = 30

# 字符 -> (名称, 填充色, 文字色, 类别, 可部署, 是否加斜纹)
STYLE = {
    "R": ("红门·敌出生", "#E04B3A", "#FFFFFF", "门", False, False),
    "B": ("蓝门·防守目标", "#1F5FA8", "#FFFFFF", "门", False, False),
    ".": ("可部署地面", "#6FA8DC", "#0B1A2A", "可部署·地面", True, False),
    "^": ("可部署高台", "#E8A33D", "#2A1704", "可部署·高台", True, False),
    "f": ("围栏·可部署地面", "#4A7EBB", "#FFFFFF", "可部署·围栏", True, True),
    "F": ("围栏·可部署高台", "#C9803A", "#FFFFFF", "可部署·围栏", True, True),
    "*": ("特殊地块·可部署", "#3FB59A", "#04231C", "可部署·特殊", True, False),
    "o": ("地面·不可部署", "#E6E6E6", "#1B1B1B", "不可部署·地面", False, False),
    "#": ("障碍·不可部署", "#2B2F33", "#B9C0C7", "不可部署·障碍", False, False),
    "h": ("手牌区", "#FFD98A", "#3A2A05", "UI", False, False),
    "g": ("背包区", "#FFB27A", "#3A2005", "UI", False, False),
    "i": ("传送入口", "#8E6FC7", "#FFFFFF", "特殊·传送", False, False),
    "u": ("传送出口", "#8E6FC7", "#FFFFFF", "特殊·传送", False, False),
    " ": ("空", "#0E1116", "#0E1116", "空白", False, False),
    "?": ("未知", "#FF00FF", "#FFFFFF", "未知", False, False),
}
ORDER = ["可部署·地面", "可部署·高台", "可部署·围栏", "可部署·特殊",
         "不可部署·地面", "不可部署·障碍", "门", "特殊·传送", "UI", "空白"]


def font(size: int):
    try:
        return ImageFont.truetype(FONT, size)
    except Exception:
        return ImageFont.load_default()


def _legend_items(matrix: str) -> list[str]:
    chars = sorted({ch for ch in matrix})
    return sorted(chars, key=lambda c: (ORDER.index(STYLE[c][3]) if c in STYLE
                                        and STYLE[c][3] in ORDER else 99, c))


def render_png(board: dict, title: str, path: str) -> None:
    matrix = board["矩阵"]
    rows, cols = len(matrix), len(matrix[0])
    f_cell, f_small, f_title = font(17), font(12), font(18)

    legend = _legend_items("".join(matrix))
    per_row = 3
    legend_h = 28 * ((len(legend) + per_row - 1) // per_row) + 14
    W = PAD * 2 + cols * CELL
    H = PAD + 28 + rows * CELL + legend_h

    img = Image.new("RGB", (W, H), (14, 17, 22))
    d = ImageDraw.Draw(img)
    d.text((PAD, 8), title, font=f_title, fill=(232, 236, 241))

    for c in range(cols):
        d.text((PAD + c * CELL + CELL // 2 - 4, PAD + 4), str(c), font=f_small, fill=(120, 128, 138))

    top = PAD + 24
    for r in range(rows):
        d.text((6, top + r * CELL + CELL // 2 - 7), str(r), font=f_small, fill=(140, 148, 158))
        for c in range(cols):
            ch = matrix[r][c]
            _name, fill, fg, _cat, _dep, hatch = STYLE.get(ch, STYLE["?"])
            x, y = PAD + c * CELL, top + r * CELL
            d.rectangle([x, y, x + CELL - 1, y + CELL - 1], fill=fill, outline=(24, 27, 33))
            if hatch:                                   # 围栏：加斜纹，和普通可部署地面区分开
                for i in range(-CELL, CELL, 9):
                    d.line([x + i, y + CELL - 1, x + i + CELL - 1, y], fill="#2F5B85", width=3)
            if ch in "RB*iu":
                d.text((x + CELL // 2 - 5, y + CELL // 2 - 10), ch, font=f_cell, fill=fg)

    ly = top + rows * CELL + 10
    colw = (W - PAD * 2) // per_row
    for i, ch in enumerate(legend):
        name, fill, _fg, _cat, dep, _h = STYLE.get(ch, STYLE["?"])
        col, row = i % per_row, i // per_row
        x, y = PAD + col * colw, ly + row * 28
        d.rectangle([x, y + 4, x + 14, y + 18], fill=fill, outline=(70, 76, 84))
        label = ("√ " if dep else "  ") + name
        while d.textlength(label, font=f_small) > colw - 26 and len(label) > 4:
            label = label[:-2] + "…"
        d.text((x + 20, y + 1), label, font=f_small,
               fill=(120, 220, 160) if dep else (208, 214, 222))
    img.save(path)


def render_svg(board: dict, title: str, path: str) -> None:
    matrix = board["矩阵"]
    rows, cols = len(matrix), len(matrix[0])
    W, H = cols * CELL, rows * CELL
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
             f'viewBox="0 0 {W} {H}" font-family="Microsoft YaHei, sans-serif">',
             f"<title>{html.escape(title)}</title>",
             '<defs><pattern id="fence" width="9" height="9" patternTransform="rotate(45)" '
             'patternUnits="userSpaceOnUse"><rect width="9" height="9" fill="#4A7EBB"/>'
             '<line x1="0" y1="0" x2="0" y2="9" stroke="#2F5B85" stroke-width="3"/></pattern></defs>',
             f'<rect width="{W}" height="{H}" fill="#0E1116"/>']
    for r in range(rows):
        for c in range(cols):
            ch = matrix[r][c]
            name, fill, fg, cat, dep, hatch = STYLE.get(ch, STYLE["?"])
            use = 'url(#fence)' if hatch else fill
            parts.append(
                f'<rect x="{c * CELL}" y="{r * CELL}" width="{CELL}" height="{CELL}" '
                f'fill="{use}" stroke="#181B21" stroke-width="1" '
                f'data-row="{r}" data-col="{c}" data-code="{html.escape(ch)}" '
                f'data-kind="{html.escape(name)}" data-cat="{html.escape(cat)}" '
                f'data-deployable="{1 if dep else 0}">'
                f"<title>{html.escape(name)}（第{r}行 第{c}列）</title></rect>")
            if ch in "RB*iu":
                parts.append(f'<text x="{c * CELL + CELL / 2}" y="{r * CELL + CELL / 2 + 6}" '
                             f'text-anchor="middle" font-size="15" fill="{fg}">{ch}</text>')
    parts.append("</svg>")
    open(path, "w", encoding="utf-8").write("\n".join(parts))


def contact_sheet(stage_files: list[tuple[str, str, int]], k: int) -> str:
    """把同一「场地k」的 10 张图拼成一张，便于一次看全。"""
    imgs = []
    for stage, name, _k in stage_files:
        p = os.path.join(OUT, f"{stage}_场地{k}.png")
        if os.path.exists(p):
            imgs.append((f"{name} · 场地{k}", Image.open(p)))
    if not imgs:
        return ""
    col_w, gap, head = 760, 18, 28
    tiles = []
    for label, im in imgs:
        w = col_w
        h = int(im.height * w / im.width)
        tiles.append((label, im.resize((w, h), Image.LANCZOS)))
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    cell_h = max(t.height for _l, t in tiles) + head
    W = cols * col_w + (cols + 1) * gap
    H = rows * cell_h + (rows + 1) * gap
    sheet = Image.new("RGB", (W, H), (10, 12, 16))
    d = ImageDraw.Draw(sheet)
    f = font(15)
    for i, (label, im) in enumerate(tiles):
        c, r = i % cols, i // cols
        x = gap + c * (col_w + gap)
        y = gap + r * (cell_h + gap)
        d.text((x + 2, y), label, font=f, fill=(225, 230, 236))
        sheet.paste(im, (x, y + head))
    out = os.path.join(OUT, f"contact_场地{k}.png")
    sheet.save(out)
    return out


def main() -> int:
    args = [a for a in sys.argv[1:]]
    only = None
    contact = None
    if "--contact" in args:
        i = args.index("--contact")
        contact = args[i + 1] if i + 1 < len(args) else "3"
        args = args[:i] + args[i + 2:]
    if args:
        only = args[0]

    os.makedirs(OUT, exist_ok=True)
    cards, per_map = [], []
    for fn in sorted(os.listdir(MAPS)):
        if not fn.endswith(".json") or fn == "index.json":
            continue
        m = json.load(open(os.path.join(MAPS, fn), encoding="utf-8"))
        if only and only not in m["stageId"]:
            continue
        per_map.append((m["stageId"], m["名称"], m["编号"]))
        for b in m.get("场地", []):
            title = (f'{m["名称"]} · 场地{b["场地"]}（{b["行"]}×{b["列"]}，'
                     f'红门{len(b["红门"])} / 蓝门{len(b["蓝门"])}，可部署 {b["可部署格数"]}）')
            stem = f'{m["stageId"]}_场地{b["场地"]}'
            render_png(b, title, os.path.join(OUT, stem + ".png"))
            render_svg(b, title, os.path.join(OUT, stem + ".svg"))
            cards.append((m["名称"], b["场地"], stem))

    lines = []
    for name, k, stem in cards:
        ref = f"../ref/{stem}.png"
        has_ref = os.path.exists(os.path.join(REF, stem + ".png"))
        pic = (f'<img src="{ref}" style="width:48%;border:1px solid #333">' if has_ref
               else '<div style="width:48%">（缺官方截图）</div>')
        lines.append(f"<tr><td nowrap>{name}<br>场地{k}<br><a href='{stem}.svg'>svg</a></td>"
                     f"<td>{pic}</td>"
                     f"<td><img src='{stem}.png' style='width:100%;border:1px solid #333'></td></tr>")
    open(os.path.join(OUT, "compare.html"), "w", encoding="utf-8").write(
        "<meta charset='utf-8'><h3>官方截图（左） vs 矩阵渲染（右）</h3>"
        "<table border=1 cellpadding=8 style='border-collapse:collapse;"
        "font:13px Microsoft YaHei;table-layout:fixed;width:1500px'>"
        "<tr><th>地图</th><th>游戏内截图</th><th>矩阵</th></tr>" + "".join(lines) + "</table>")

    open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write(
        "<meta charset='utf-8'><h3>卫戍协议·规程 场地俯视图</h3>"
        "<p><a href='compare.html'>↔ 与官方截图对照</a></p>"
        "<table border=1 cellpadding=6 style='border-collapse:collapse;font:13px Microsoft YaHei'>"
        + "".join(f'<tr><td>{n}</td><td>{k}</td><td><img src="{s}.png" style="width:520px"></td>'
                  f'<td><a href="{s}.svg">svg</a></td></tr>' for n, k, s in cards)
        + "</table>")

    if contact:
        p = contact_sheet([(s, n, int(c)) for s, n, c in per_map], int(contact))
        print(f"拼图 -> {p}")
    print(f"渲染 {len(cards)} 张场地图 -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
