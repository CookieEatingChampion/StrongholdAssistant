# -*- coding: utf-8 -*-
"""阵容推荐的硬性筛选：核心禁用时不能推荐，草稿不能进入结果。"""
import json
from contextlib import closing

from .fixtures import temporary_database
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.application.recommendations import recommend
from weishu_app.infrastructure.lineup_store import connect, rate_lineup


def main() -> None:
    game = Game()
    op = next(o for o in game.operators.values() if len(o.main) == 1)
    with temporary_database() as path, closing(connect(path)) as db:
        db.execute("""INSERT INTO videos(url,title,discovered_at)
                      VALUES ('https://example.org/video/1','测试视频','2026-11-19')""")
        values = ("https://example.org/video/1", 0, "测试阵容", json.dumps([op.charId]),
                  json.dumps([op.charId]), "[]", "[]", "[]", "说明",
                  '[{"time":20,"source":"frame","description":"阵容画面"}]',
                  0.9, "draft", "2026-11-19")
        db.execute("""INSERT INTO lineups(video_url,variant,title,operator_ids,core_ids,
                   alternative_ids,target_bonds,equipment,notes,evidence,confidence,
                   status,extracted_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        db.commit()
        assert not recommend(game, set(), path), "未审核草稿不能推荐"
        db.execute("UPDATE lineups SET status='approved'")
        db.commit()
        assert len(recommend(game, set(), path)) == 1, "审核后应能推荐"
        assert not recommend(game, set(op.main), path), "核心干员被禁后不能推荐"
        assert recommend(game, set(op.main), path, excluded=set()), "明确保留的干员仍应可用"
        assert not recommend(game, set(), path, excluded={op.name}), "按服务器名单排除禁用干员"
        db.execute("UPDATE lineups SET required_bonds=?", (json.dumps(op.main),))
        db.commit()
        assert not recommend(game, set(op.main), path), "前置盟约被禁后不能推荐"
        rate_lineup(1, "玩家甲", 5, path=path)
        rate_lineup(1, "玩家乙", 3, path=path)
        rate_lineup(1, "玩家甲", 4, path=path)
        rated = recommend(game, set(), path)[0]
        assert rated.rating_count == 2 and rated.rating_average == 3.5
        db.execute("UPDATE lineups SET operator_ids=?", (json.dumps([op.charId, op.charId]),))
        db.commit()
        assert recommend(game, set(), path)[0].operators == [op.name, op.name], "允许重复上场"
        db.execute("UPDATE lineups SET target_bonds=?", (json.dumps([op.main[0]]),))
        db.commit()
        assert not recommend(game, set(), path), "重复干员不能重复计算盟约激活"
    print("推荐规则测试通过")


if __name__ == "__main__":
    main()
