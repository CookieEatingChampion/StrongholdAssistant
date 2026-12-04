# -*- coding: utf-8 -*-
"""有证据的阵容直接入库，并保留分界前的版本标记。"""
import os
from pathlib import Path
import sys
from contextlib import closing
from unittest.mock import patch

from .fixtures import temporary_database

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP.parent / "tools"))
from video_research import add_lineup
from weishu_app.infrastructure.game_catalog import Game
from weishu_app.application.recommendations import recommend
from weishu_app.infrastructure.lineup_store import connect


def main() -> None:
    game = Game()
    operator = next(iter(game.operators.values()))
    with (temporary_database() as path, patch.dict(os.environ, WEISHU_RECOMMEND_DB=path),
          closing(connect()) as db):
        url = "https://www.bilibili.com/video/BV1TEST00000"
        db.execute("INSERT INTO videos(url,title,discovered_at) VALUES (?,?,?)",
                   (url, "测试来源", "2026-11-19"))
        db.commit()
        entry = add_lineup(url, "测试阵容", [operator.name], [operator.name], [],
                           ["12:frame:显示上场名单"], [], "")
        result = recommend(game, set())
        assert len(result) == 1 and result[0].lineup_id == entry
        assert result[0].version_label == "DLC 前仅供参考"
    print("证据入库与 DLC 标记测试通过")


if __name__ == "__main__":
    main()
