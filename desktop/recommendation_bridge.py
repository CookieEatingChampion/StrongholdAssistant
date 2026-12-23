from weishu_app.infrastructure.game_catalog import Game
from weishu_app.application.recommendations import recommend
from weishu_app.infrastructure.plaza_client import online_lineups


def recommendation_cards(game: Game, request: dict) -> dict:
    banned = set(request.get("banned") or [])
    excluded = None if request.get("excluded") is None else set(request["excluded"])
    local = recommend(game, banned, limit=100, excluded=excluded)
    cards = [{
        "id": f"local-{row.lineup_id}", "title": row.lineup_name or row.title,
        "source": "本地阵容库", "sourceKind": "local", "url": row.video_url,
        "author": row.source_author or "未知作者", "updated": row.source_published,
        "season": row.version_label, "difficulty": "", "likes": row.rating_count,
        "comments": 0, "bonds": row.target_bonds,
        "requiredBonds": row.required_bonds or [], "operators": row.operators,
        "summary": row.notes, "tempo": row.opening_strategy,
        "equipment": "、".join(row.equipment),
        "stages": [], "prepZone": [],
    } for row in local]
    info = {"onlineError": "", "syncedAt": "", "needsSync": False}
    try:
        cards.extend(online_lineups(game, banned, force=request.get("refreshPrts") is True,
                                    cache_only=request.get("cacheOnly") is True, info=info, excluded=excluded))
    except Exception as exc:
        info["onlineError"] = f"在线阵容暂时无法加载：{exc}"
    return {"items": cards, **info,
            "onlineCount": sum(card["sourceKind"] == "online" for card in cards)}


def opening_recommendations(game: Game, request: dict) -> dict:
    from weishu_app.application.lineup_clusters import clustered_recommendations

    response = recommendation_cards(game, request)
    response["items"] = clustered_recommendations(response["items"], limit=5)
    response["onlineCount"] = sum(card["sourceKind"] == "online" for card in response["items"])
    return response
