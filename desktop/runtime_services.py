"""Screenshot, opening analysis and settings for the desktop worker."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage

from weishu_app.application.opening_analysis import build_record, match_boss_panel
from weishu_app.domain.ban_rules import NON_BANNABLE_SUB, analyze
from weishu_app.infrastructure.analysis_records import load_records, save_record
from weishu_app.infrastructure.capture_devices import CAPTURE_SESSION, CaptureDevice
from weishu_app.infrastructure.opening_ocr import recognize_opening
from weishu_app.infrastructure.paths import config_file
from weishu_app.infrastructure.preferences import load_preferred_ids, preferences_path
from weishu_app.infrastructure.workbench_settings import WorkbenchSettings


def screenshot(request: dict) -> tuple[QImage, str]:
    shot, _, actual = CAPTURE_SESSION.capture_with_source(
        CaptureDevice(request["device"]), require_game=False, wait_for_foreground=True, log_reuse=True)
    if shot.isNull():
        raise RuntimeError("设备返回空画面")
    return shot, actual


def recognize(game, image: QImage) -> dict:
    refs = tuple((f.stage_id, path) for f in game.fields.values() if (path := game.field_shot(f)))
    detection = recognize_opening(image, map_references=refs)
    boss, training = match_boss_panel(detection.boss_lines, game.analysis["bosses"],
                                      game.analysis["training_groups"])
    metadata = asdict(detection)
    lines = metadata["lines"] + metadata["boss_lines"]
    return {"ok": detection.bans["ok"], "reason": detection.bans["reason"],
            "main": detection.bans["main"], "sub": detection.bans["sub"],
            "stage": detection.stage_id, "bossId": boss["id"] if boss else None,
            "training": list(training), "lines": [row["text"] for row in lines]}


def analyze_bans(game, request: dict) -> dict:
    main = set(request["main"])
    sub = set(request["sub"]) - NON_BANNABLE_SUB
    selected = main | sub
    excluded = request.get("excluded")
    details = analyze(game, selected, None if excluded is None else set(excluded))
    preferred = load_preferred_ids(preferences_path())
    groups = [
        {"name": b, "ids": [op.charId for op in details["by_bond"].get(b, [])]}
        for b in sorted(sub)
    ]
    if main:
        ids = {op.charId for b in main for op in details["by_bond"].get(b, [])}
        groups.append({"name": "主盟约", "ids": [op.charId for op in details["usable"]
                                                    if op.charId in ids]})
    return {"groups": groups, "banned": [op.charId for op in details["banned"]],
            "preferredBanned": [op.charId for op in details["banned"] if op.charId in preferred]}


def record(game, request: dict) -> None:
    main, sub = request["main"], request["sub"]
    boss = next((item for item in game.analysis["bosses"] if item["id"] == request["bossId"]), None)
    groups = request["training"]
    enemies = {item["name"]: item["enemies"] for item in game.analysis["training_groups"]
               if item["name"] in groups}
    excluded = request.get("excluded")
    details = analyze(game, set(main + sub), None if excluded is None else set(excluded))
    data = build_record(request.get("file") or "", main, sub, details,
                        boss, groups, enemies)
    data["stage"] = request.get("stage")
    save_record(data)


def handle_runtime(game, request: dict):
    match request["action"]:
        case "sceneContext":
            from weishu_app.application.scene_advisor import advisor_text
            return advisor_text(game, request)
        case "liveAdvice":
            from weishu_app.application.scene_analysis import Scene
            from weishu_app.application.tactics import recommend_turn
            live_bonds = request.get("bonds") or ()
            shop = request.get("shop")
            if not shop:
                return recommend_turn(game, Scene("准备 · 商店待同步", request.get("turn")), request["units"], live_bonds=live_bonds)
            cards = tuple((o["slot"], "装备" if o["item"] else "干员", o["name"], o["price"])
                          for o in shop["offers"])
            free = shop.get("freeRefreshes")
            scene = Scene("准备 · 商店同步", request.get("turn"), gold=shop["gold"], level=shop["level"],
                          upgrade=shop.get("upgrade"), cards=cards, refresh=0 if free else None,
                          frozen=any(o["locked"] for o in shop["offers"]) if cards else None)
            offers = "、".join(f"{o['slot']} {o['name']}({o['price']})" + ("锁" if o["locked"] else "")
                               for o in shop["offers"])
            info = f"金币 {scene.gold} · 商店 {scene.level} 级 · 免费刷新 {free if free is not None else '待确认'}"
            detail = "商店从右起 · " + offers if cards else "暂无可确认的商品"
            return "\n".join((info, detail, recommend_turn(game, scene, request["units"], request.get("preferred") or (), live_bonds=live_bonds)))
        case "scene" | "sceneReview" | "sceneConfirm":
            from weishu_app.application.scene_analysis import review_scene, remember_scene, scene_text
            image = QImage(request["file"])
            if image.isNull():
                raise ValueError("无法读取场面截图")
            if request["action"] == "sceneConfirm":
                return remember_scene(game, image, request)
            shop = QImage(request["shopFile"]) if request.get("shopFile") else None
            if shop is not None and shop.isNull():
                raise ValueError("无法读取已记录的商店截图")
            result = review_scene(game, image, tactical=request["action"] == "sceneReview",
                                  shop_image=shop, full=True)
            return result if request["action"] == "sceneReview" else scene_text(result)
        case "recognize":
            image = QImage(request["file"])
            if image.isNull():
                raise ValueError("无法读取图片")
            return recognize(game, image)
        case "openingCapture":
            return CAPTURE_SESSION.capture_scene(CaptureDevice(request["device"]),
                                                 request["output"], opening=True, active=request["active"],
                                                 panel_only=request.get("panelOnly", False))
        case "reverseLocate" | "reverseExecute" | "reverseRelease" | "reverseDirect":
            from weishu_app.infrastructure.reverse_control import reverse_request
            if request["action"] == "reverseLocate" and request["op"] in ("equip", "discard", "give"):
                item_tiers = {item.name: item.tier for item in game.equips}
                for item in request["loose"]:
                    item["tier"] = item_tiers.get(item["name"])
                    item["give"] = bool(request.get("item") and item["instance"] == request["item"])
                    item["discard"] = bool(request.get("discard") and item["instance"] == request["discard"])
            if request["action"] == "reverseLocate" and request["op"] in ("equip", "sell", "give", "deploy"):
                tiers = {op.name: op.tier for op in game.operators.values()}
                units = request["units"]
                if request["op"] == "give":
                    target, = [u for u in units if u["eligible"] and u["row"] < 0]
                    request["worn"] = target["equipment"]
                request["benchTiers"] = {u["col"]: tiers.get(u["name"]) for u in units if u["row"] < 0}
                request["fieldTiers"] = {(u["row"], u["col"]): tiers.get(u["name"])
                                         for u in units if u["row"] >= 0}
                request["targets"] = [(u["row"], u["col"], tiers[u["name"]])
                                      for u in units if u["eligible"] and u["name"] in tiers]
            return reverse_request(request)
        case "sceneCapture":
            return CAPTURE_SESSION.capture_scene(CaptureDevice(request["device"]),
                                                 request["output"], request["shopOutput"])
        case "capture":
            image, actual = screenshot(request)
            if not image.save(str(Path(request["output"])), "PNG"):
                raise RuntimeError("无法保存捕获的画面")
            return {"width": image.width(), "height": image.height(), "actual": actual}
        case "analyze":
            return analyze_bans(game, request)
        case "history":
            return load_records()
        case "record":
            record(game, request)
            return True
        case "settings":
            settings = WorkbenchSettings()
            if "device" in request:
                settings.save(device=CaptureDevice(request["device"]), minimize_to_tray=request["tray"])
            preferences = QSettings(str(config_file("settings.ini")), QSettings.IniFormat)
            for name in ("font", "highlightScope", "fontSize", "pcMethod", "fastHighlight", "shopScale", "shopOffsetX", "shopOffsetY"):
                if name in request:
                    preferences.setValue(f"desktop/{name}", request[name])
            preferences.sync()
            if preferences.status() != QSettings.NoError:
                raise OSError("无法读取或保存桌面设置")
            return {"device": settings.capture_device.value, "tray": settings.minimize_to_tray,
                    "configured": settings.has_saved_device,
                    "pcMethod": preferences.value("desktop/pcMethod", "FramePool", type=str),
                    "shopScale": preferences.value("desktop/shopScale", 100, type=int),
                    "shopOffsetX": preferences.value("desktop/shopOffsetX", 0, type=int),
                    "shopOffsetY": preferences.value("desktop/shopOffsetY", 0, type=int),
                    "fastHighlight": preferences.value("desktop/fastHighlight", False, type=bool),
                    "fontSize": preferences.value("desktop/fontSize", 15, type=int),
                    "font": preferences.value("desktop/font", "", type=str),
                    "highlightScope": preferences.value("desktop/highlightScope", "both", type=str)}
        case _:
            raise ValueError("未知的工作台请求")
