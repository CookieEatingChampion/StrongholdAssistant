"""Public plaza data projection and ban filtering without a network dependency."""
from unittest.mock import patch

from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.plaza_client import online_lineups


def main() -> None:
    game = Game()
    op = next(op for op in game.operators.values() if len(op.main) == 1)
    bond = op.main[0]
    sample = {
        "id": "sample-1", "title": "样例阵容", "authorNickname": "测试作者",
        "likeCount": 3, "commentCount": 2,
        "lineup": {
            "alliances": [{"name": bond, "required": True}],
            "banPolicy": {"criticalOperators": [op.name]},
            "coverOps": [op.name],
            "prepZone": ["备选干员"],
            "stages": [{"name": "中期过渡", "startRound": 3, "endRound": 8,
                        "recommendedLevel": 3, "stageNote": "先叠层", "gearNote": "保留装备",
                        "units": [{"opId": op.name, "tier": op.tier, "skill": 2,
                                   "elite": 1, "isCore": True, "equips": ["测试装备"],
                                   "note": "持续站场"}]}],
            "summary": {"build": "构筑说明", "tempo": "回合节奏", "gear": "装备说明"},
        },
    }
    with patch("weishu_app.infrastructure.plaza_client._fetch", return_value=[sample]):
        cards = online_lineups(game, set())
        assert len(cards) == 1
        assert cards[0]["url"] == "https://plaza.prts325.top/comp/sample-1"
        assert cards[0]["sourceKind"] == "online"
        assert cards[0]["author"] == "测试作者"
        assert cards[0]["operators"] == [op.name]
        assert cards[0]["stages"][0]["units"][0]["equipment"] == ["测试装备"]
        assert cards[0]["stages"][0]["startRound"] == 3
        assert cards[0]["prepZone"] == ["备选干员"]
        assert online_lineups(game, {bond}) == []
    print("阵容广场筛选测试通过")


if __name__ == "__main__":
    main()
