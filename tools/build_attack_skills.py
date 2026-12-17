"""从本地赛季棋子表提取技能序号、回复方式、所需技力和持续时间，不依赖模型服务。"""
import json
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
home = Path(os.environ.get("ALPHA_ARK_HOME", root / "debug/alpha-ark"))
chess = json.loads((home / "data/versions/act3autochess-v3_1_1/chess.json").read_text(encoding="utf8"))
skills = {}
for piece in chess.values():
    if piece.get("isDiy") or not piece.get("charId"):
        continue
    key = "elite" if piece["isGolden"] else "base"
    skills.setdefault(piece["charId"], {})[key] = [
        [i, s["spType"], s["spCost"], s["duration"]]
        for i, s in enumerate(piece.get("skills") or [], 1)
        if s.get("spType") == "INCREASE_WHEN_ATTACK" or piece["charId"] == "char_4027_heyak"
    ]
rows = {k: v for k, v in skills.items() if any(v.values())}
(root / "assets/data/attack_skills.json").write_text(
    json.dumps(rows, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf8")
