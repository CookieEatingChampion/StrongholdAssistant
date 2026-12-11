"""Read-only access to the public PRTS Stronghold lineup plaza."""
from __future__ import annotations

import json
import time
from urllib import parse, request
from uuid import uuid4

from ..domain.ban_rules import is_operator_banned
from .paths import config_file

API = "https://api.prts325.top/v1/comps/sync"
PLAZA = "https://plaza.prts325.top"


def _cached() -> tuple[float, list[dict]] | None:
    try:
        data = json.loads(config_file("plaza-cache.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return float(data["fetched_at"]), data["items"]
    except (FileNotFoundError, OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _save_cache(items: list[dict]) -> None:
    path = config_file("plaza-cache.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps({"fetched_at": time.time(), "items": items}, ensure_ascii=False),
                        encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _fetch() -> list[dict]:
    cached = _cached()
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    query = request.Request(API, headers={"Accept": "application/json", "User-Agent": "StrongholdAssistant/1.0"})
    try:
        # Direct access avoids a stale system proxy; retry through the configured proxy when needed.
        try:
            with request.build_opener(request.ProxyHandler({})).open(query, timeout=12) as response:
                payload = json.load(response)
        except OSError:
            with request.urlopen(query, timeout=12) as response:
                payload = json.load(response)
        if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("items"), list):
            raise ValueError("阵容广场返回的数据格式不正确")
        try:
            _save_cache(payload["items"])
        except OSError:
            pass  # Current online response remains usable if the cache directory is read-only.
        return payload["items"]
    except (OSError, ValueError):
        if cached:
            return cached[1]
        raise


def online_lineups(game, banned: set[str]) -> list[dict]:
    """Project only fields used by the desktop page; never persist community content."""
    names = {op.name: op for op in game.operators.values()}
    result = []
    for item in _fetch():
        if not isinstance(item, dict) or not isinstance(item.get("lineup"), dict):
            continue
        lineup = item["lineup"]
        item_id = item.get("id")
        title = item.get("title") or lineup.get("title")
        if not isinstance(item_id, str) or not item_id or not isinstance(title, str) or not title:
            continue
        required = [entry.get("name") for entry in lineup.get("alliances", [])
                    if isinstance(entry, dict) and entry.get("required") is True and isinstance(entry.get("name"), str)]
        required += [name for name, needed in lineup.get("allianceRequirements", {}).items()
                     if needed is True and isinstance(name, str)] if isinstance(lineup.get("allianceRequirements"), dict) else []
        required = list(dict.fromkeys(required))
        if any(bond in banned for bond in required):
            continue
        critical = lineup.get("banPolicy", {}).get("criticalOperators", []) if isinstance(lineup.get("banPolicy"), dict) else []
        if any(name in names and is_operator_banned(names[name], banned) for name in critical):
            continue
        bonds = [entry.get("name") for entry in lineup.get("alliances", [])
                 if isinstance(entry, dict) and isinstance(entry.get("name"), str)]
        bonds = list(dict.fromkeys(bonds))
        operators = [name for name in lineup.get("coverOps", []) if isinstance(name, str)]
        if not operators:
            operators = [name for name in critical if isinstance(name, str)]
        stages = []
        for stage in lineup.get("stages") or []:
            if not isinstance(stage, dict):
                continue
            units = []
            for unit in stage.get("units") or []:
                if not isinstance(unit, dict) or not isinstance(unit.get("opId"), str):
                    continue
                units.append({
                    "name": unit["opId"], "tier": unit.get("tier") if isinstance(unit.get("tier"), int) else 0,
                    "skill": unit.get("skill") if isinstance(unit.get("skill"), int) else 0,
                    "elite": unit.get("elite") if isinstance(unit.get("elite"), int) else 0,
                    "core": unit.get("isCore") is True,
                    "equipment": [name for name in unit.get("equips") or [] if isinstance(name, str)],
                    "note": str(unit.get("note") or ""),
                })
            stages.append({
                "name": str(stage.get("name") or "阶段阵容"),
                "startRound": stage.get("startRound") if isinstance(stage.get("startRound"), int) else 0,
                "endRound": stage.get("endRound") if isinstance(stage.get("endRound"), int) else 0,
                "level": stage.get("recommendedLevel") if isinstance(stage.get("recommendedLevel"), int) else 0,
                "note": str(stage.get("stageNote") or ""),
                "gearNote": str(stage.get("gearNote") or ""),
                "units": units,
            })
        prep_zone = [name for name in lineup.get("prepZone") or [] if isinstance(name, str)]
        summary = lineup.get("summary", {})
        if not isinstance(summary, dict):
            summary = {}
        result.append({
            "id": item_id, "title": title, "source": "阵容广场", "sourceKind": "online",
            "url": f"{PLAZA}/comp/{parse.quote(item_id, safe='')}",
            "author": str(item.get("authorNickname") or lineup.get("strategist") or "未知作者"),
            "updated": str(item.get("updatedAt") or ""), "season": str(item.get("seasonId") or ""),
            "difficulty": str(item.get("difficulty") or lineup.get("category") or ""),
            "likes": max(0, int(item.get("likeCount") or 0)),
            "comments": max(0, int(item.get("commentCount") or 0)),
            "bonds": bonds, "requiredBonds": required, "operators": operators,
            "summary": str(summary.get("build") or ""),
            "tempo": str(summary.get("tempo") or ""),
            "equipment": str(summary.get("gear") or ""),
            "stages": stages, "prepZone": prep_zone,
        })
    return result
