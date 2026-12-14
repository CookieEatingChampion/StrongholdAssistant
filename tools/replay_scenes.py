"""Replay local screenshots without copying images to the report."""
import argparse
import json
from pathlib import Path
import sys

from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from weishu_app.application.scene_analysis import review_scene
from weishu_app.infrastructure.game_catalog import Game


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    args = parser.parse_args()
    debug = ROOT / "debug"
    themes = debug / "screenshot/shop-themes"
    scenes = debug / "screenshot/scenes"
    scenes.mkdir(parents=True, exist_ok=True)
    folders = [args.folder.resolve()] if args.folder else [themes, scenes]
    manifest = themes / "samples.json"
    rois = {}
    if manifest.exists():
        rois = {Path(s["file"]).name: s["roi"]
                for s in json.loads(manifest.read_text(encoding="utf-8"))}
    game = Game()
    results = []
    errors = spots = named = 0
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
                continue
            if "spectator" in path.stem.lower():
                continue
            roi = rois.get(path.name, ()) if themes in path.parents else ()
            if roi is None:
                continue
            record = {"file": str(path.relative_to(folder.parent))}
            try:
                image = QImage(str(path))
                if roi:
                    image = image.copy(*roi)
                if image.isNull():
                    raise ValueError("图片无法解码")
                result = review_scene(game, image)
                record.update(result)
                spots += len(result["units"])
                named += sum(bool(u["name"]) for u in result["units"])
            except Exception as exc:
                errors += 1
                record["error"] = str(exc)
                print(path.name, exc)
            results.append(record)
    if not results:
        parser.error("未找到可回放的截图")
    totals = dict(images=len(results), errors=errors, positions=spots, named=named, unknown=spots-named)
    report = debug / "scene-report.json"
    report.write_text(json.dumps(dict(totals=totals, results=results), ensure_ascii=False,
                                 indent=2), encoding="utf-8")
    print(totals, report)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
