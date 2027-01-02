"""JSON entry point for the Avalonia workbench and its packaged worker."""
from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

from weishu_app.domain.ban_rules import NON_BANNABLE_SUB, analyze
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import RoundContext, turn_stack_upper_bound
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.preferences import load_preferred_ids, preferences_path, save_preferred_ids


def gain_bonds(op) -> list[str] | None:
    """None 为非候选，空列表表示只提供刷新的获得时效果。"""
    effect = op.trait_base.partition("「获得时」")[2].split("「", 1)[0]
    if "自身所属盟约层数" in effect:
        return list(op.bonds)
    if "层数" in effect:
        return re.findall(r"【([^】]+)】", effect) or None
    return [] if "刷新" in effect else None


def catalog(game: Game) -> dict:
    maps = []
    for stage_id, title in game.stage_order:
        field = game.fields.get((stage_id, 1))
        if field is None:
            continue
        tiles = []
        for r, row in enumerate(field.view):
            for c, ch in enumerate(row):
                info = field.legend.get(ch, {})
                tiles.append({
                    "row": field.row0 + r, "col": field.col0 + c,
                    "name": info.get("名称", "空地"), "color": info.get("颜色", "#333333"),
                    "high": info.get("高度") == "高台", "deployable": info.get("可部署") == "是",
                    "marker": {"R": "红", "B": "蓝"}.get(ch, ""),
                })
        maps.append({"id": stage_id, "name": title, "columns": field.vcols,
                     "tiles": tiles, "reference": game.field_shot(field)})
    return {
        "operators": [
            {"id": op.charId, "name": op.name, "tier": op.tier, "bonds": op.bonds,
             "main": op.main, "sub": op.sub, "melee": op.is_melee, "profession": op.profession,
             "gainBonds": gain_bonds(op), "trait": op.trait_base, "traitElite": op.trait_elite,
             "avatar": op.avatar, "range": op.range_cells}
            for op in game.ops_by_tier(None)
        ],
        "bonds": [{"name": b.name, "kind": b.kind, "need": b.need,
                   "bannable": b.kind == "主盟约" or b.name not in NON_BANNABLE_SUB}
                  for b in game.bonds],
        "maps": maps,
        "equipment": [{"name": e.name, "tier": e.tier, "effect": e.effect, "icon": e.icon, "grant": e.grant}
                      for e in game.equips],
        "preferred": sorted(load_preferred_ids(preferences_path())),
        "bosses": [{"id": b["id"], "name": b["name"]} for b in game.analysis["bosses"]],
        "training": [{"name": g["name"], "enemies": g["enemies"]} for g in game.analysis["training_groups"]],
    }


def describe(detail: dict) -> str:
    formula = str(detail["base"])
    if detail["flat"] or detail["multiplier"] != 1:
        formula = f"⌊({detail['base']} + {detail['flat']}) × {detail['multiplier']:g}⌋"
    if detail["extra"]:
        formula += f" + {detail['trigger_count']} × {detail['extra_per_trigger']}（阿米娅）"
    bonus = f" · 坚雷分队上限+{detail['squad_bonus']}" if detail.get("squad_bonus") else ""
    return (f"{detail['source']} → {detail['bond']}：{formula} = {detail['amount']}"
            f"（{detail['phase']}{bonus}）")


def evaluate(game: Game, request: dict) -> dict:
    context = RoundContext(**request.get("context", {}))
    board, bench = {}, []
    for data in request["units"]:
        p = Placement(charId=data["charId"], row=data["row"], col=data["col"],
                      bench=data["bench"], slot=data["slot"], elite=data["elite"],
                      dir=data["direction"], equips=data["equips"], sale_price=data["salePrice"])
        if p.bench:
            bench.append(p)
        else:
            board[p.row, p.col] = p
    buff = request.get("squadBuff")
    squad_buff = None
    if buff and (buff["row"], buff["col"]) in board:
        squad_buff = ((buff["row"], buff["col"]), max(0, int(buff["rounds"])))
    if request.get("action") == "alphaPlacement":
        from weishu_app.infrastructure.alpha_ark import suggest
        try:
            if request.get("mode") == "stack":
                from weishu_app.application.stack_solver import solve
                fallback = None
                if request.get("coachRoster"):
                    import subprocess
                    from weishu_app.application.native_formation import native_plan
                    try:
                        return native_plan(game, request["stage"], [*board.values(), *bench],
                                           9 if request.get("personnel") else 8, context, request)
                    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError) as exc:
                        if isinstance(exc, subprocess.TimeoutExpired):
                            fallback = "原生站位试战超时"
                        elif isinstance(exc, subprocess.CalledProcessError):
                            fallback = f"站位引擎异常退出（{exc.returncode}）"
                        elif isinstance(exc, FileNotFoundError):
                            fallback = "未找到站位引擎或权重"
                        else:
                            fallback = str(exc) if type(exc) is ValueError else "实况数据与站位模型不匹配"
                result = solve(game, request["stage"], [*board.values(), *bench],
                             9 if request.get("personnel") else 8, request.get("transfers"),
                             squad_buff, request.get("target"), request.get("seconds", 3),
                             request.get("locked", False), request.get("pin"), request.get("priority"), context,
                             request.get("wave", "05"), request.get("compareModel", False),
                             live_wave=request.get("liveWave"), flexible=request.get("flexible", False))
                if fallback:
                    result["battleNote"] = "本地站位回退 · "+fallback+"\n"+result.get("battleNote","")
                return result
            return suggest(game, request["stage"], [*board.values(), *bench],
                           request.get("personnel", False), request.get("summons", False),
                           request.get("transfers"), squad_buff, balanced=request.get("mode") == "balanced", context=context)
        except (ValueError, OSError) as error:
            return {"moves": [], "error": str(error)}
    stack = turn_stack_upper_bound(game, board, bench, squad_buff, context) if request["full"] else {}
    by_bond = {}
    for detail in stack.get("details", []):
        by_bond.setdefault(detail["bond"], []).append(describe(detail))
    return {"counts": game.bond_counts(board, bench), "totals": stack.get("totals", {}),
            "byBond": by_bond,
            "pending": stack.get("pending", []),
            "details": [describe(d) for d in stack.get("details", [])]}


def handle(game: Game, request: dict):
    match request["action"]:
        case "catalog":
            return catalog(game)
        case "evaluate" | "alphaPlacement":
            return evaluate(game, request)
        case "recommendations":
            from recommendation_bridge import recommendation_cards
            return recommendation_cards(game, request)
        case "opening_recommendations":
            from recommendation_bridge import opening_recommendations
            return opening_recommendations(game, request)
        case "count_bonds":
            slots = request["slots"]
            if len(slots) != 10 or any(char_id is not None and char_id not in game.operators
                                       for char_id in slots):
                raise ValueError("棋盘需要 10 个有效干员槽位")
            placements = {}
            for index, char_id in enumerate(slots):
                if char_id is not None:
                    row, col = divmod(index, 5)
                    placements[row, col] = Placement(charId=char_id, row=row, col=col)
            return game.bond_counts(placements)
        case "preferences":
            selected = request.get("ids")
            if not isinstance(selected, list) or any(not isinstance(cid, str) or cid not in game.operators
                                                     for cid in selected):
                raise ValueError("偏好列表含有无效干员")
            path = preferences_path()
            previous = set(load_preferred_ids(path))
            saved = (previous - set(game.operators)) | set(selected)
            save_preferred_ids(path, frozenset(saved))
            return sorted(saved)
        case "preference":
            path = preferences_path()
            selected = set(load_preferred_ids(path))
            char_id = request["charId"]
            if char_id not in game.operators:
                raise ValueError("干员不在当前赛季")
            if request["preferred"]:
                selected.add(char_id)
            else:
                selected.discard(char_id)
            save_preferred_ids(path, frozenset(selected))
            return sorted(selected)
        case _:
            from runtime_services import handle_runtime
            return handle_runtime(game, request)


def main() -> None:
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    log = logging.getLogger("stronghold.capture")
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[Stronghold] %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False

    if "--feedback-server" in sys.argv:
        from feedback_server import serve
        serve(Game())
        return
    if "--check-scene-index" in sys.argv:
        import onnxruntime as ort
        if "CPUExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("Missing ONNX CPU provider")
        from weishu_app.infrastructure.battle_units import Gallery, index_path, season
        game = Game()
        gallery = Gallery(game, index_path())
        missing = set(game.operators) - set(gallery.ids)
        if missing - {"char_4169_caledo", "char_4078_bdhkgt"}:
            raise RuntimeError(f"Missing scene operators: {sorted(missing)}")
        for tier in {0, *(op.tier for op in game.operators.values())}:
            if gallery.bank(tier) is None:
                raise RuntimeError(f"Missing scene tier: {tier}")
        print(f"Scene index {season()}: {len(game.operators)-len(missing)}/{len(game.operators)}")
        return
    if "--capture-service" in sys.argv or "--highlight" in sys.argv:
        from overlay_worker import main as run_overlay
        run_overlay(Game())
        return
    if "--coach-service" in sys.argv:
        from weishu_app.infrastructure import alpha_policy
        alpha_policy.resident = True
        game = Game()
        for line in sys.stdin.buffer:
            try:
                data = handle(game, json.loads(line))
                encoded = json.dumps({"data": data}, ensure_ascii=False, allow_nan=False)
            except Exception as exc:
                encoded = json.dumps({"failure": type(exc).__name__})
            sys.stdout.buffer.write(encoded.encode() + b"\n")
            sys.stdout.buffer.flush()
        return
    request = json.loads(sys.stdin.buffer.read())
    try:
        result = handle(Game(), request)
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    finally:
        if request["action"] == "capture":
            from weishu_app.infrastructure.capture_devices import CAPTURE_SESSION
            CAPTURE_SESSION.close("单次命令已结束")


if __name__ == "__main__":
    main()
