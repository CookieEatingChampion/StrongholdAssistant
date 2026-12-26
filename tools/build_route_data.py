"""Compact V3_1_1 ordinary battle inputs, first arena only (Archettto/alpha-ark)."""
import json
from start_alpha_ark import HOME, ROOT


def read(key):
    return json.loads((HOME / "data/versions/act3autochess-v3_1_1" / (key + ".json")).read_text(encoding="utf8"))


def export():
    enemies = read("enemies")
    maps, waves, actors = {}, {}, {}
    for key, stage in read("stages").items():
        if stage["active"]:
            maps[key] = {k: stage["groundPathsWithDevices"][k]
                         for k in ("9,10->9,2", "12,10->9,2")}
    for key, wave in read("waves").items():
        if wave["kind"] != "normal":
            continue
        rows = waves[key.split("_")[-1]] = []
        for spawn in wave["spawns"]:
            route = wave["routes"][spawn["routeIndex"]]
            if route["end"] != [9, 2]:
                continue
            stats = enemies[spawn["key"]]["stats"]
            rows.append(dict(key=spawn["key"], count=spawn["count"], time=spawn["time"],
                             interval=spawn["interval"], speed=stats["moveSpeed"],
                             motion=route["motion"], start=route["start"], via=route["checkpoints"]))
    for actor in read("chess").values():
        if not actor["charId"] or actor["isDiy"]:
            continue
        key = actor["charId"] + ("+" if actor["isGolden"] else "")
        stats = actor["stats"]
        actors[key] = [actor["canHitFly"], stats["blockCnt"], stats["bat"], stats["atk"]]
    return dict(maps=maps, waves=waves, actors=actors,
                enemies={key: [e["name"], e["stats"]["motion"], e["stats"]["moveSpeed"]]
                         for key, e in enemies.items()})


if __name__ == "__main__":
    (ROOT / "assets/data/route_v311.json").write_text(
        json.dumps(export(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8", newline="\n")
