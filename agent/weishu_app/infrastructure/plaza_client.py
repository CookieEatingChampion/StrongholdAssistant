"""Read-only access to the public PRTS Stronghold lineup plaza."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime
from queue import Queue, Empty
from urllib.error import HTTPError
from urllib import parse, request
from uuid import uuid4

from ..domain.ban_rules import is_operator_banned
from .paths import config_file

API = "https://api.prts325.top/v1/comps/sync"
PLAZA = "https://plaza.prts325.top"


def _cached() -> tuple[float, list[dict]] | None:
    try:
        data = json.loads(config_file("plaza-cache.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list) and data["items"]:
            stamp = float(data["fetched_at"])
            if 0 < stamp <= time.time():
                return stamp, data["items"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _save_cache(items: list[dict], stamp: float) -> None:
    path = config_file("plaza-cache.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps({"fetched_at": stamp, "items": items}, ensure_ascii=False),
                        encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _download() -> list[dict]:
    query = request.Request(API, headers={"Accept": "application/json", "User-Agent": "StrongholdAssistant/1.0"})
    try:
        # Direct access avoids a stale system proxy; retry through the configured proxy when needed.
        try:
            with request.build_opener(request.ProxyHandler({})).open(query, timeout=12) as response:
                payload = json.load(response)
        except HTTPError:
            raise
        except OSError:
            if not request.getproxies().get("https"):
                raise
            with request.urlopen(query, timeout=12) as response:
                payload = json.load(response)
        if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("items"), list):
            raise ValueError("阵容广场返回的数据格式不正确")
        return payload["items"]
    except HTTPError as exc:
        raise OSError(f"PRTS HTTP {exc.code}") from exc


def _bounded_download(seconds=23):
    # urllib 的 timeout 只限制单次套接字操作，另设总时限给桌面后台留出返回时间。
    result = Queue(maxsize=1)

    def run():
        try:
            result.put(_download())
        except Exception as exc:
            result.put(exc)

    threading.Thread(target=run, daemon=True).start()
    try:
        value = result.get(timeout=seconds)
    except Empty:
        raise TimeoutError("PRTS 请求超时") from None
    if isinstance(value, Exception):
        raise value
    return value


def _fresh(cached):
    return bool(cached and date.fromtimestamp(cached[0]) == date.today())


def _fetch(game, *, force=False, cache_only=False, info):
    cached = _cached()
    if cached:
        info["syncedAt"] = datetime.fromtimestamp(cached[0]).strftime("%Y-%m-%d %H:%M")
    info["needsSync"] = not _fresh(cached)
    if cache_only or (not force and _fresh(cached)):
        return cached[1] if cached else []
    try:
        # 开局分析和推荐页在独立进程中执行，锁随文件关闭或进程退出释放。
        path = config_file("plaza-cache.lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as lock:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            latest = _cached()
            if not force and _fresh(latest):
                stamp, items = latest
            else:
                items = _bounded_download()
                # 在覆盖前验证未筛选的完整结果，空响应和格式错误不能破坏旧缓存。
                if not items or not _project(game, set(), items):
                    raise ValueError("未返回有效阵容")
                stamp = time.time()
                try:
                    _save_cache(items, stamp)
                except OSError:
                    info["onlineError"] = "本次同步成功，但本地缓存写入失败"
            info.update(syncedAt=datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M"), needsSync=False)
            return items
    except Exception as exc:
        info["onlineError"] = f"PRTS 刷新失败（{exc}）· " + ("沿用上次缓存" if cached else "仅显示本地阵容")
        return cached[1] if cached else []


def online_lineups(game, banned: set[str], *, force=False, cache_only=False, info=None, excluded=None) -> list[dict]:
    items = _fetch(game, force=force, cache_only=cache_only, info=info if info is not None else {})
    return _project(game, banned, items, excluded)


def _project(game, banned, items, excluded=None):
    names = {op.name: op for op in game.operators.values()}
    result = []
    for item in items:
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
        if any(name in names and is_operator_banned(names[name], banned, excluded) for name in critical):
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
