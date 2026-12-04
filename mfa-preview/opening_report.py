"""读取 Maa Pipeline 传入的截图，复用 StrongholdAssistant 的开局识别。"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

from PySide6.QtGui import QImage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from weishu_app.application.opening_analysis import match_boss_panel
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.opening_ocr import recognize_opening


def analyze(frame: QImage) -> dict:
    game = Game()
    refs = [(field.stage_id, game.field_shot(field)) for field in game.fields.values()]
    found = recognize_opening(frame, map_references=tuple((stage, path) for stage, path in refs if path))
    boss, training = match_boss_panel(found.boss_lines,
                                      game.analysis["bosses"], game.analysis["training_groups"])
    return {
        "ok": found.bans["ok"],
        "reason": found.bans["reason"],
        "banned_main": found.bans["main"],
        "banned_sub": found.bans["sub"],
        "boss": boss["name"] if boss else None,
        "stage": dict(game.stage_order).get(found.stage_id),
        "training": training,
    }


def write_report(frame: QImage, output: Path) -> bool:
    try:
        result = analyze(frame)
    except Exception as exc:
        result = {"ok": False, "reason": str(exc)}

    output.mkdir(parents=True, exist_ok=True)
    (output / "latest-opening.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    has_image = not frame.isNull() and frame.save(str(output / "latest-opening.png"))
    rows = [
        ("主盟约禁用", "、".join(result.get("banned_main", [])) or "—"),
        ("副盟约禁用", "、".join(result.get("banned_sub", [])) or "—"),
        ("敌方领袖", result.get("boss") or "未识别"),
        ("地图", result.get("stage") or "未识别"),
    ]
    details = "".join(f"<dt>{label}</dt><dd>{html.escape(value)}</dd>" for label, value in rows)
    reason = html.escape(result["reason"]) if not result["ok"] else ""
    image = '<img src="latest-opening.png" alt="本次输入的开局截图">' if has_image else ""
    (output / "latest-opening.html").write_text(
        f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>开局识别 · StrongholdAssistant</title>
<style>
body {{ max-width: 960px; margin: 0 auto; padding: 28px; background: #10151e; color: #edf2f9; font: 16px system-ui; }}
h1 {{ margin: 0 0 20px; font-size: 26px; }} p {{ color: #ffbb92; }}
dl {{ display: grid; grid-template-columns: max-content 1fr; gap: 10px 20px; background: #1c2736; padding: 20px; border-radius: 12px; }}
dt {{ color: #afc3db; }} dd {{ margin: 0; }} img {{ display: block; width: 100%; border-radius: 12px; }}
</style>
<main><h1>开局识别</h1><p>{reason}</p><dl>{details}</dl>{image}</main></html>
""", encoding="utf-8")
    return result["ok"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    sys.exit(0 if write_report(QImage(str(args.image)), args.output) else 1)
