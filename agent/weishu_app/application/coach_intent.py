"""Per-instance constraints and bounded, deterministic spending previews."""
from copy import deepcopy


def filter_cards(cards, request):
    intent = (request.get("history") or {}).get("intent")
    if not intent:
        return cards
    units = request["units"]
    stock = request["shop"]
    full = sum(u["row"]<0 for u in units)>=10
    preferred = {u["name"] for u in units if u.get("instance") in intent["prefer"]}
    result = []
    for card in cards:
        kind = card["kind"]
        index = card.get("unitIndex")
        uid = units[index].get("instance") if index is not None else None
        if kind=="sell" and uid in intent["protect"] or kind=="bench" and uid in intent["keep"]:
            continue
        if kind in ("field","bench") and intent["mode"]!=0:
            if not (kind=="field" and full and (stock.get("rewards") or any(
                    not o["item"] and o["price"]<=stock["gold"] for o in stock["offers"]))):
                continue
        if card["action"] in intent["skip"] or kind=="freeze" and intent["freeze"]:
            continue
        result.append(card)
    if preferred:
        result.sort(key=lambda c:not (c["kind"] in ("buy","offer","equip") and preferred.intersection(c["names"])))
    return result


def forecast(game, request, cards):
    # Only project ordinary purchases into vacant bench slots. Stop before
    # merges, rewards, new random stock, gear, unknown positions or prices.
    if not cards or cards[0]["kind"]!="buy" or not request.get("stage"):
        return []
    from .live_advisor import report
    data = deepcopy(request)
    data["previewOnly"] = True
    data["history"]["intent"]["skip"] = []
    data["useModel"] = False
    planned = []
    for _ in range(4):
        card = cards[0]
        shop, units = data["shop"], data["units"]
        if card["kind"]!="buy" or card.get("index") is None or shop.get("rewards"):
            break
        offer = shop["offers"][card["index"]]
        free = sorted(set(range(10))-{u["col"] for u in units if u["row"]<0})
        if not free or offer["item"] or any(u["name"]==offer["name"] for u in units):
            break
        shop["offers"].pop(card["index"])
        shop["gold"] = card["left"]
        units.append(dict(name=offer["name"],row=-1,col=free[0],elite=False,equipment=[],direction="right"))
        for key in ("buys","steps"):
            data["history"][key] = data["history"].get(key,0)+1
        cards = report(game,data)["cards"]
        if not cards or cards[0].get("weight") is None or cards[0]["kind"] not in ("buy","level","refresh"):
            break
        planned.append(cards[0]["action"]+f"（余 {cards[0]['left']} 金）")
    return planned
