"""Run or summarize the local, pinned single-player evaluation."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"agent"))
from weishu_app.infrastructure.alpha_env import HOME, NET, BIN, environment


def summarize(path):
    games = json.loads(path.read_text(encoding="utf8"))["games"]
    valid = [g for g in games if not g.get("err")]
    counts = dict.fromkeys(["boss_8","boss_9","boss_10","boss_14","boss_15","boss_16"],0)
    all_six = 0
    for g in valid:
        real = g["real"]
        if not real["hid"]:
            continue
        outcomes = {real["hcBoss"]:real,**{v["hc"]:v["real"] for v in g["br"]["x"]}}
        if outcomes.keys()!=counts.keys():
            raise ValueError("Missing hidden core branches")
        for boss,result in outcomes.items():
            counts[boss] += int(result["hcl"])
        all_six += int(all(v["hcl"] for v in outcomes.values()))
    if not valid:
        raise ValueError("No valid games")
    levels = [[(row[0],row[2]) for row in g["real"]["lp"] if len(row)>=3] for g in valid]
    return dict(valid=len(valid),errors=len(games)-len(valid),
                bands=Counter(g["band"] for g in valid),
                firstUpgrade=Counter(next((r for r,lvl in rows if lvl>1),0) for rows in levels),
                levelAfterPrep={r:Counter(lvl for rows in levels for turn,lvl in rows if turn==r)
                                for r in range(1,9)},
                assault=sum(bool(g["real"]["win"]) for g in valid),
                natural=sum(bool(g["real"]["hcl"]) for g in valid),allSix=all_six,
                byCore=counts,hcMeanAll=sum(counts.values())/(6*len(valid)))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("games",type=int)
    parser.add_argument("--summary",action="store_true")
    parser.add_argument("--detail",action="store_true",help="Save per-round actions in detail.jsonl")
    parser.add_argument("--seed",type=int,default=9700000)
    args = parser.parse_args()
    out = HOME / (f"eval-{args.games}" + (f"-{args.seed}" if args.seed!=9700000 else ""))
    if not args.summary:
        out.mkdir(exist_ok=True)
        env = environment()
        if args.detail:
            env["SH_DETAIL"] = "1"
        subprocess.run([BIN/"sh_env.exe",out,"policy",str(args.games),str(args.seed),NET,"1","6"],
                       env=env,check=True)
    print(json.dumps(summarize(out/"games.json"),indent=2))
