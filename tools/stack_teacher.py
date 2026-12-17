"""为本地 AlphaArk 生成器生成经 CP-SAT 证明的教学样本并单独微调。"""
import argparse
import json
import os
import random
import sys
from time import monotonic

from start_alpha_ark import command, HOME, ROOT

OUT = ROOT / "debug/stack-teacher"


def generate(count):
    sys.path.insert(0, str(ROOT / "agent"))
    from weishu_app.infrastructure.game_catalog import Game
    from weishu_app.domain.models import Placement
    from weishu_app.infrastructure.alpha_ark import suggest
    from weishu_app.application.stack_solver import Problem
    from weishu_app.application.stack_exact import optimize

    game = Game()
    ids = {op.name: op.charId for op in game.operators.values()}
    deck = "空弦 阿米娅 霍尔海雅 佩佩 华法琳 薇薇安娜 凛御银灰 Mon3tr 渡桥 青枳 夜莺 帕拉斯".split()
    rng = random.Random(42)
    stage = "act3autochess_m11"
    seen = set()
    with (OUT / "teacher.jsonl").open("w", encoding="utf8") as out:
        for _ in range(count*6):
            names = rng.sample(deck, rng.randint(5, 8))
            if tuple(sorted(names)) in seen:
                continue
            units = [Placement(ids[name], 0, i, elite=bool(rng.randrange(2))) for i, name in enumerate(names)]
            p = Problem(game, stage, units, 8, {}, None, None, True, None)
            p.score(p.seed(tuple(range(len(units)))))
            proven, _ = optimize(p, monotonic()+1.5)
            if not proven or p.value[0] <= 0:
                continue
            placed = list(p.unpack(p.best)[0].values())
            state = suggest(game, stage, placed, export_state=True)
            seen.add(tuple(sorted(names)))
            out.write(json.dumps(dict(state=state, score=p.value[0]), ensure_ascii=False)+"\n")
            out.flush()
            if len(seen) == count:
                break
    print(f"verified samples: {len(seen)}")


def train(epochs):
    import torch
    argv, env = command()
    os.environ.update(env)
    sys.path.insert(0, str(HOME / "training/train/gen"))
    import online
    from model import any_order_loss, geometry, decode

    torch.manual_seed(42)
    torch.set_num_threads(2)
    device = torch.device("cpu")
    model, checkpoint = online.load_gen(argv[3], device, terrain=False)
    records = [json.loads(row) for row in (OUT/"teacher.jsonl").read_text(encoding="utf8").splitlines()]
    features = [online.feats(r["state"])[0] for r in records]
    if len(features) < 8 or None in features:
        raise ValueError("至少需要 8 个有效样本")
    tb = online.range_tables(device)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-5)
    def loss(samples, seed):
        bt = online.Batch(samples, device).bt
        geo = geometry(tb, bt["frg"], bt["tiles"], bt["route"])
        gen = torch.Generator().manual_seed(seed)
        return any_order_loss(model, bt, bt["st_t"], bt["st_d"], geo, gen)[0]
    hold = max(2, len(features)//5)
    test, training = features[:hold], features[hold:]
    metrics = dict(training=len(training), validation=len(test), losses=[])
    def predictions():
        batch = online.Batch(test, device)
        bt = batch.bt
        geo = geometry(tb, bt["frg"], bt["tiles"], bt["route"])
        cells, dirs, _ = decode(model, bt, geo)
        return [online.plan_of(records[i]["state"], sample["kind"], sample["tiles"],
                               cells[i].tolist(), dirs[i].tolist()) for i, sample in enumerate(test)]
    for epoch in range(epochs+1):
        model.eval()
        with torch.no_grad():
            value = sum(loss(test, seed).item() for seed in range(4))/4
            if epoch in (0, epochs):
                metrics["after" if epoch else "before"] = predictions()
        metrics["losses"].append(value)
        print(epoch, value)
        if epoch == epochs:
            break
        model.train()
        random.Random(epoch).shuffle(training)
        for j in range(0, len(training), 8):
            opt.zero_grad()
            cost = loss(training[j:j+8], epoch*100+j)
            if not torch.isfinite(cost):
                raise ValueError("训练出现非有限损失")
            cost.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
            opt.step()
    torch.save(dict(cfg=checkpoint["cfg"], model=model.state_dict()), OUT/"experimental.pt")
    (OUT/"metrics.json").write_text(json.dumps(metrics), encoding="utf8")


def evaluate():
    sys.path.insert(0, str(ROOT / "agent"))
    from weishu_app.domain.models import Placement
    from weishu_app.domain.stacking import turn_stack_upper_bound
    from weishu_app.infrastructure.game_catalog import Game
    game = Game()
    metrics = json.loads((OUT/"metrics.json").read_text(encoding="utf8"))
    records = [json.loads(row) for row in (OUT/"teacher.jsonl").read_text(encoding="utf8").splitlines()]
    chess = json.loads((HOME/"data/versions/act3autochess-v3_1_1/chess.json").read_text(encoding="utf8"))
    ids = {(o.form_id or o.charId): o.charId for o in game.operators.values()}
    def score(record, plan):
        state = record["state"]
        board = {}
        for uid, key, d in plan or []:
            r, c = map(int, key.split(","))
            piece = state["pieces"][uid-1]
            cid = ids[chess[piece["id"]]["charId"]]
            if game.operators[cid].is_melee and dict(state["deployMap"])[key] != "melee":
                return None
            board[13-r, c] = Placement(cid, 13-r, c, dir=d.lower(), elite=bool(piece["e"]))
        if len(board) == len(state["pieces"]):
            return turn_stack_upper_bound(game, board)["total"]
    result = [[score(record, a), score(record, b), record["score"]]
              for record, a, b in zip(records, metrics["before"], metrics["after"])]
    print(result)
    (OUT/"scores.json").write_text(json.dumps(result), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", type=int)
    parser.add_argument("--train", type=int)
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.generate:
        generate(args.generate)
    if args.train:
        train(args.train)
    if args.evaluate:
        evaluate()
