"""开局分析的标题锚点、区域 OCR 和图标状态识别。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage

from ..domain.text import normalize
from .ban_image import MAIN_NAMES, SUB_NAMES, _detect_image, failed_bans
from .map_recognition import match_stage
from .ocr import RegionOcr
from .paths import DATA

Rect = tuple[int, int, int, int]


@dataclass
class OpeningRecognition:
    bans: dict
    boss_lines: list[dict]
    lines: list[dict]
    stage_id: str | None = None


@lru_cache(maxsize=1)
def _settings() -> dict:
    return json.loads((Path(DATA) / "opening_ocr.json").read_text(encoding="utf-8"))


def _clip(box, width: int) -> Rect:
    x, y, w, h = box
    left = max(0, min(width, round(x)))
    top = max(0, min(720, round(y)))
    right = max(left, min(width, round(x + w)))
    bottom = max(top, min(720, round(y + h)))
    return left, top, right - left, bottom - top


def _anchored(anchor: dict, offset: list[int], scale: float, width: int) -> Rect:
    x, y, _, h = anchor["box"]
    dx, dy, w, rh = offset
    return _clip((x + dx * scale, y + h / 2 + dy * scale, w * scale, rh * scale), width)


def _heading_matches(lines: list[dict], title: str) -> list[dict]:
    return [line for line in lines if title in normalize(line["text"])
            and len(line["box"]) == 4 and line["score"] >= .55]


def _heading(lines: list[dict], title: str) -> dict | None:
    return max(_heading_matches(lines, title), key=lambda line: line["score"], default=None)


def _read_heading_zone(ocr: RegionOcr, zone: dict, width: int) -> list[dict]:
    x, y, w, h = zone["roi"]
    return ocr.read(_clip((x * width / 1280, y, w * width / 1280, h), width),
                    expected=zone["expected"], replace=zone.get("replace", []))


def _bond_anchors(headings: list[dict]) -> tuple[dict | None, dict | None]:
    main = _heading(headings, "核心盟约")
    sub = _heading(headings, "附加盟约")
    known = main or sub
    if not known or (main and sub):
        return main, sub

    # 鼠标可能遮住一个标题。两栏左对齐，右侧的阵容提示与对应标题垂直居中。
    x, y, w, h = known["box"]
    direction = 1 if main else -1
    candidates = []
    for line in _heading_matches(headings, "干员阵容不完整"):
        left, top, _, height = line["box"]
        delta = direction * (top + height / 2 - y - h / 2)
        if left > x and delta > h:
            candidates.append({"box": [x, top, w, height]})
    if len(candidates) == 1:
        return (main, candidates[0]) if main else (candidates[0], sub)
    return main, sub


def _label_options(names: list[str], replacements: list) -> dict:
    terms = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    # 相邻两格有时会合成一个框，允许连续出现多个词库名称。
    return {"expected": [rf"^\s*(?:(?:{terms})\s*)+$"], "replace": replacements}


def _read_bonds(frame: QImage, ocr: RegionOcr, main: dict, sub: dict, scale: float,
                settings: dict) -> tuple[dict, list[dict]]:
    width = frame.width()
    rows = (
        (main, settings["main_row"], MAIN_NAMES),
        (sub, settings["sub_first_row"], SUB_NAMES),
        (sub, settings["sub_second_row"], SUB_NAMES),
    )
    label_options = [
        _label_options(names, settings["bond_replacements"])
        for _, _, names in rows
    ]
    icon_zones = [
        _anchored(anchor, row["icons"], scale, width)
        for anchor, row, _ in rows
    ]
    normal = [
        _anchored(anchor, row["labels"], scale, width)
        for anchor, row, _ in rows
    ]
    lines = [line for roi, options in zip(normal, label_options) for line in ocr.read(roi, **options)]
    result = _detect_image(frame, lines, icon_zones)
    if result["ok"]:
        return result, lines

    # 小窗口的灰字可能贴着识别边缘，扩大同一行的上下留白并提高对比度。
    retry_lines = []
    for (anchor, row, _), options in zip(rows, label_options):
        x, y, w, h = row["labels"]
        roi = _anchored(anchor, [x, y - 16, w, h + 21], scale, width)
        retry_lines.extend(ocr.read(roi, enhance=True, **options))
    return _detect_image(frame, retry_lines, icon_zones), retry_lines


def recognize_opening(image: QImage, *, include_boss: bool = True,
                      map_references: tuple[tuple[str, str], ...] = ()) -> OpeningRecognition:
    """统一至 Maa 的 720p 坐标，在同一帧内完成后续识别。"""
    if image.width() < image.height() or image.isNull():
        return OpeningRecognition(failed_bans("需要横向的游戏截图"), [], [])
    frame = image if image.height() == 720 else image.scaledToHeight(720, Qt.SmoothTransformation)
    width = frame.width()
    settings = _settings()
    ocr = RegionOcr(frame)
    headings = _read_heading_zone(ocr, settings["bond_headings"], width)
    main, sub = _bond_anchors(headings)
    scale = None
    labels: list[dict] = []
    if main and sub:
        delta = sub["box"][1] + sub["box"][3] / 2 - main["box"][1] - main["box"][3] / 2
        if 110 <= delta <= 290:
            scale = delta / 210
            bans, labels = _read_bonds(frame, ocr, main, sub, scale, settings)
        else:
            bans = failed_bans("盟约标题间距异常")
    else:
        titles = (("「核心盟约」", main), ("「附加盟约」", sub))
        missing = "和".join(title for title, anchor in titles if not anchor)
        bans = failed_bans(f"未定位到{missing}，请移开鼠标并截取完整盟约页面")

    boss_lines: list[dict] = []
    stage_id = None
    if include_boss:
        boss_headings = _read_heading_zone(ocr, settings["boss_heading"], width)
        anchor = _heading(boss_headings, "敌方领袖")
        if anchor:
            boss_scale = scale if scale is not None else max(.6, min(1.35, anchor["box"][3] / 23))
            if scale is not None and bans["ok"] and map_references:
                box = _anchored(anchor, settings["map_preview"]["roi_offset"], scale, width)
                stage_id = match_stage(frame, QRect(*box), map_references)
            boss_lines = [dict(anchor, text="敌方领袖")]
            for section in ("boss_name", "training"):
                roi = _anchored(anchor, settings[section]["roi_offset"], boss_scale, width)
                boss_lines.extend(ocr.read(roi))
        else:
            boss_lines = _read_heading_zone(ocr, settings["text_summary"], width)

    lines = headings + labels + boss_lines
    lines.sort(key=lambda line: (line["box"][1], line["box"][0]) if len(line["box"]) == 4 else (0, 0))
    return OpeningRecognition(bans, boss_lines, lines, stage_id)
