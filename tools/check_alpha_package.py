"""Exercise the actual frozen worker with no checkout, config or custom engine."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def check(root):
    worker = root / "backend/StrongholdWorker.exe"
    if not worker.exists() and "--source" not in sys.argv:
        raise FileNotFoundError(worker)
    if (root / "debug").exists():
        raise RuntimeError("Expected an isolated release folder")
    with tempfile.TemporaryDirectory() as config:
        env = dict(os.environ, STRONGHOLD_ALPHA_ROOT=str(root), STRONGHOLD_CONFIG_DIR=config,
                   PYTHONIOENCODING="utf-8", PYTHONPATH="")

        cmd = [worker] if worker.exists() else [sys.executable, Path(__file__).resolve().parents[1]/"desktop/game_bridge.py"]

        def run(action, **fields):
            result = subprocess.run(cmd, cwd=root, env=env, timeout=90, check=True,
                                    input=json.dumps(dict(action=action, **fields)).encode(),
                                    stdout=subprocess.PIPE)
            return json.loads(result.stdout)

        names = ["空弦", "华法琳", "渡桥"]
        ids = ["char_332_archet", "char_171_bldsk", "char_4147_mitm"]
        roster = [dict(row=0, col=i+1, name=name, direction="right", elite=True,
                       instance=i+1, equipment=[]) for i, name in enumerate(names)]
        stage = "act3autochess_m11"
        snapshot = dict(turn=3, stage=stage, units=roster, bonds=[],
                        shop=dict(level=3, gold=5, upgrade=4, offers=[
                            dict(slot=1, name="泡泡", item=False, price=1, locked=False)]))
        report = run("liveAdvice", coach=True, **snapshot)
        if not report["cards"] or report["cards"][0].get("weight") is None:
            raise RuntimeError("Economy did not use AlphaArk")
        cards = run("bountyPool", turn=3)
        pick = run("bountyAdvice", ids=[c["effectId"] for c in cards[:3]], **snapshot)
        if "AlphaArk" not in pick["source"]:
            raise RuntimeError("Bounty did not use AlphaArk")
        units = [dict(row=1, col=i+3, charId=key, direction="right", elite=True, bench=False,
                      slot=i+1, equips=[], salePrice=None) for i, key in enumerate(ids)]
        plan = run("alphaPlacement", mode="stack", units=units, stage=stage,
                   context=dict(turn=3, level=3), coachRoster=roster, liveWave=[], seconds=1)
        if plan.get("strategy") != "AlphaArk 原生站位" or "试战漏敌" not in plan["battleNote"]:
            raise RuntimeError(f"Native formation failed: {plan.get('error') or plan.get('battleNote')}")
        intent = dict(mode=1,keep=[1],protect=[1],prefer=[],skip=[],freeze=False)
        turn = dict(action="liveAdvice",coach=True,history=dict(intent=intent),**snapshot)
        draft = dict(action="bountyAdvice",ids=[c["effectId"] for c in cards[:6]],occupied=[2],**snapshot)
        batch = b"".join(json.dumps(r).encode()+b"\n" for r in (turn,draft,turn))
        lines = subprocess.run([*cmd,"--coach-service"],cwd=root,env=env,timeout=90,check=True,
                               input=batch,stdout=subprocess.PIPE).stdout.splitlines()
        first, pick, last = [json.loads(line)["data"] for line in lines]
        if first["cards"]!=last["cards"] or "AlphaArk" not in pick["source"] or pick["index"]==2:
            raise RuntimeError("Resident coach lost state isolation or chose occupied bounty")
        print("PASS packaged AlphaArk: economy, bounty, formation, battle, resident service")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
