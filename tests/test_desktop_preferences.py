"""Desktop batch preferences preserve old-season IDs and replace current-season picks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from weishu_app.infrastructure.game_catalog import Game
from weishu_app.infrastructure.preferences import load_preferred_ids, save_preferred_ids


def main() -> None:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
    import game_bridge

    game = Game()
    first, second = list(game.operators)[:2]
    older = "previous-season-operator"
    with TemporaryDirectory() as temporary:
        path = Path(temporary) / "preferences.json"
        save_preferred_ids(path, frozenset({first, older}))
        with patch.object(game_bridge, "preferences_path", return_value=path):
            result = game_bridge.handle(game, {"action": "preferences", "ids": [second]})
            assert set(result) == {older, second}
            assert load_preferred_ids(path) == {older, second}
            try:
                game_bridge.handle(game, {"action": "preferences", "ids": ["unknown"]})
            except ValueError:
                pass
            else:
                raise AssertionError("未知干员不能写入偏好")
            assert load_preferred_ids(path) == {older, second}
    print("桌面偏好批量保存测试通过")


if __name__ == "__main__":
    main()
