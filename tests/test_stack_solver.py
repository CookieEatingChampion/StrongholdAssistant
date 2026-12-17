import unittest
from itertools import permutations, product
from time import monotonic

from weishu_app.application.stack_exact import fixed, optimize
from weishu_app.application.stack_solver import DIRECTIONS, Problem, solve
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import warfarin_facing
from weishu_app.infrastructure.game_catalog import Game


class ExactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()
        cls.ids = {op.name: op.charId for op in cls.game.operators.values()}

    def problem(self, names, target=None, inventory=None, locked=True):
        units = [Placement(self.ids[n], 1, i+3, elite=True) for i, n in enumerate(names)]
        p = Problem(self.game, "act3autochess_m11", units, 8, inventory or {}, ((1,3), 10), target, locked, None)
        p.allowed = [[(1,3), (1,4), (2,3), (2,4)] for _ in names]
        return p

    def test_exhaustive(self):
        for names, target in [
            (["佩佩", "凛御银灰", "阿米娅"], None),
            (["霍尔海雅", "华法琳", "空弦"], "精准"),
            (["佩佩", "凛御银灰", "Mon3tr"], "灵巧"),
            (["罗比菈塔", "泡泡", "塞雷娅"], None),
            (["渡桥", "空弦", "塞雷娅"], None),
        ]:
            with self.subTest(names=names):
                p = self.problem(names, target)
                v, bound, proven = fixed(p, p.seed(range(3)), monotonic()+5)
                self.assertTrue(proven)
                bruteforce = max(p.score(tuple((i,*cell,d,None) for i,(cell,d) in enumerate(zip(cells,dirs))))[0]
                                 for cells in permutations(p.allowed[0], 3)
                                 for dirs in product(DIRECTIONS, repeat=3))
                self.assertEqual((v, bound), (bruteforce, bruteforce))

    def test_transfer_and_bench(self):
        p = self.problem(["佩佩", "霍尔海雅"], "聚合", {"聚合急救箱": 2}, False)
        p.units[1].bench = True
        p.units[1].slot = 6
        p.old.remove(1)
        p.score(p.seed([0, 1]))
        proven, bound = optimize(p, monotonic()+5)
        self.assertTrue(proven)
        self.assertGreater(bound, 0)
        self.assertEqual(sum(bool(m[-1]) for m in p.best), 2)
        self.assertEqual(p.result()["moves"][1]["fromCol"], 6)

    def test_pin(self):
        p = self.problem(["空弦", "渡桥"])
        p.pin = 0
        p.allowed[0] = [(1, 3)]
        p.score(p.seed([0, 1]))
        self.assertTrue(optimize(p, monotonic()+5)[0])
        self.assertEqual(p.best[0][1:3], (1, 3))

    def test_priority_matches_exhaustive(self):
        for priority, names in [
            ("投资人", ["锡人", "山", "凛御银灰", "空弦"]),
            ("奇迹", ["云迹", "星极", "空弦", "渡桥"]),
            ("远见", ["空弦", "渡桥", "霍尔海雅", "华法琳"]),
        ]:
            p = self.problem(names, "精准")
            p.priority, p.value = priority, ((-1, -1), -1, -99)
            value, bound, proven = fixed(p, p.seed(range(4)), monotonic()+5)
            self.assertTrue(proven)
            choices = [DIRECTIONS if any(d[:2]) else ["right"] for d in p.deps]
            brute = max(p.score(tuple((i,*cell,d,None) for i,(cell,d) in enumerate(zip(cells,dirs))))[0]
                        for cells in permutations(p.allowed[0]) for dirs in product(*choices))
            self.assertEqual((value, bound), (brute, brute))
            self.assertGreater(value[0], 0)

    def test_single_lane_reproducible(self):
        field = self.game.fields["act3autochess_m03", 1]
        self.assertEqual((field.matrix[4][3], field.view[3][1]), (".", "."))
        names = "Mon3tr 霍尔海雅 华法琳 空弦 纯烬艾雅法拉 佩佩 薇薇安娜 华法琳 艾雅法拉".split()
        cells = [(2,6), (2,7), (3,4), (3,5), (3,6), (3,7), (4,4), (4,5), (-1,3)]
        def run(order, face):
            units = [Placement(self.ids[names[i]], r, c, elite=i < 7, dir=face,
                               bench=r < 0, slot=c) for i, (r,c) in zip(order, cells)]
            result = solve(self.game, "act3autochess_m03", units, inventory={"莱塔尼亚小鼓": 2})
            self.assertEqual(sum(bool(m["transfer"]) for m in result["moves"]), 2)
            return result["score"], result["trials"]
        first = run(range(9), "right")
        self.assertGreaterEqual(first[0], 832)
        self.assertEqual(first, run([0, 8, 3, 2, 5, 4, 7, 6, 1], "down"))

    def test_power_strike(self):
        for name in ("空弦", "隐德来希", "锏", "霍尔海雅"):
            self.assertEqual(self.game.operators[self.ids[name]].power_strike(False), 1)
        mech = self.game.operators[self.ids["机械师"]]
        self.assertIsNone(mech.power_strike(False))
        self.assertEqual(mech.power_strike(True), 1)
        board = {(0,0): Placement(self.ids["华法琳"],0,0),
                 (0,1): Placement(self.ids["佩佩"],0,1),
                 (1,0): Placement(self.ids["空弦"],1,0)}
        self.assertEqual(warfarin_facing(self.game, board), {(0,0): "down"})
