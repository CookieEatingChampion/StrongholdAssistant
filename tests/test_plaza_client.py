"""Public plaza data projection and ban filtering without a network dependency."""
from datetime import datetime, timedelta
import tempfile
from pathlib import Path
from unittest.mock import patch

from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.plaza_client import online_lineups
from weishu_app.infrastructure import plaza_client as plaza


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
    with tempfile.TemporaryDirectory() as folder, patch.object(plaza, "config_file", side_effect=lambda name: Path(folder)/name):
        cache = Path(folder)/"plaza-cache.json"
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        info = {}
        with patch.object(plaza, "_download", return_value=[sample]) as download:
            assert not online_lineups(game, set(), cache_only=True, info=info)
            assert info["needsSync"] and not download.called
            assert not online_lineups(game, {bond})
            assert online_lineups(game, set())[0]["title"] == "样例阵容"
            assert download.call_count == 1
            plaza._save_cache([sample], (midnight - timedelta(seconds=1)).timestamp())
            assert online_lineups(game, set(), cache_only=True, info=info) and info["needsSync"]
            assert download.call_count == 1
            assert online_lineups(game, set(), info=info) and not info["needsSync"]
            assert download.call_count == 2
            download.return_value = [dict(sample, title="手动更新")]
            assert online_lineups(game, set(), force=True)[0]["title"] == "手动更新"
            assert download.call_count == 3
        original = cache.read_bytes()
        for value in [TimeoutError("超时"), [], [{}]]:
            with patch.object(plaza, "_download", side_effect=[value]):
                info = {}
                assert online_lineups(game, set(), force=True, info=info)[0]["title"] == "手动更新"
                assert "沿用" in info["onlineError"] and cache.read_bytes() == original
        cache.write_text("broken")
        with patch.object(plaza, "_download", return_value=[sample]):
            assert online_lineups(game, set())[0]["title"] == "样例阵容"
    print("阵容广场筛选、自然日缓存、手动刷新及失败回退测试通过")


if __name__ == "__main__":
    main()
