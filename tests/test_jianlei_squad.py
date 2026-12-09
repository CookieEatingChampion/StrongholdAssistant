"""坚雷分队仅提升指定干员的战斗中叠层上限。"""
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import turn_stack_upper_bound
from weishu_app.infrastructure.game_catalog import Game


def test_jianlei_squad() -> None:
    game = Game()
    names = {op.name: op.charId for op in game.operators.values()}
    support = [op for op in game.operators.values()
               if "萨尔贡" in op.bonds and op.name != "艾丝黛尔"][:2]
    board = {
        (0, 0): Placement(names["华法琳"], 0, 0, dir="right"),
        (0, 1): Placement(names["艾丝黛尔"], 0, 1),
        (2, 0): Placement(support[0].charId, 2, 0),
        (2, 1): Placement(support[1].charId, 2, 1),
    }

    def target_effects(buff):
        return {(detail["source"], detail["bond"]): detail
                for detail in turn_stack_upper_bound(game, board, squad_buff=buff)["details"]
                if detail["source"] == "艾丝黛尔" or
                detail["source"].startswith("华法琳→艾丝黛尔")}

    base = target_effects(None)
    assert base
    for rounds in (4, 10):
        boosted = target_effects(((0, 1), rounds))
        assert boosted.keys() == base.keys()
        assert all(boosted[key]["amount"] == detail["amount"] + rounds and
                   boosted[key]["squad_bonus"] == rounds
                   for key, detail in base.items())

    assert {key: detail["amount"] for key, detail in target_effects(((2, 0), 10)).items()} == {
        key: detail["amount"] for key, detail in base.items()}


if __name__ == "__main__":
    test_jianlei_squad()
    print("坚雷分队目标与回合数测试通过")