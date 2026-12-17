"""Export only the V3_1_1 fields used by the desktop AlphaArk client."""
import json
from pathlib import Path
from start_alpha_ark import HOME, ROOT


def project(rows, keys):
    return {k: {field: row[field] for field in keys.split() if field in row}
            for k, row in rows.items()}


def export(home):
    def read(name):
        return json.loads((home / "data/versions/act3autochess-v3_1_1" / (name + ".json"))
                          .read_text(encoding="utf8"))

    stages = project(read("stages"), "active groundPaths")
    for stage in stages.values():
        stage["groundPaths"] = list(stage.get("groundPaths") or {})
    tables = json.loads((home / "engine/tables_v3_1_1.json").read_text(encoding="utf8"))
    return dict(chess=project(read("chess"), "charId isGolden isDiy name tier chessId position rangeGrid canHitFly"),
                items=project(read("items"), "id isGolden name"), stages=stages,
                tokens=project(read("tokens"), "placeable name"),
                tables=dict(chess=project(tables["chess"], "tokens ownerGrid"),
                            tokens=project(tables["tokens"], "place ownerRange ownerRangeOutside")))


if __name__ == "__main__":
    path = ROOT / "assets/data/alpha_placement_v311.json"
    path.write_text(json.dumps(export(HOME), ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf8", newline="\n")
