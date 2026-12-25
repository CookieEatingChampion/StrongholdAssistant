import unittest
from itertools import permutations, product
from time import monotonic

from weishu_app.application.stack_exact import fixed, optimize
from weishu_app.application.stack_solver import DIRECTIONS, Problem, solve
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import RoundContext, turn_stack_upper_bound, warfarin_facing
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

    def test_ironhide_front_constraints(self):
        p = self.problem(["“暴躁铁皮”", "云迹", "风丸", "棘刺"], "不屈")
        for direction in DIRECTIONS:
            dr, dc = {"right": (0, 1), "down": (1, 0), "left": (0, -1), "up": (-1, 0)}[direction]
            for distance in (1, 2, 3):
                enemy = (4 + distance*dr, 4 + distance*dc)
                self.assertEqual(p.friendly_fire(((0, 4, 4, direction, None), (1, *enemy, "right", None))), -1)
            outside = (4 + 4*dr, 4 + 4*dc)
            self.assertEqual(p.friendly_fire(((0, 4, 4, direction, None), (1, *outside, "right", None))), 0)
        safe = ((0, 4, 4, "right", None), (2, 4, 7, "left", None), (3, 5, 5, "up", None))
        blocked = ((0, 4, 4, "right", None), (1, 4, 7, "left", None), (2, 4, 5, "up", None))
        self.assertEqual(p.friendly_fire(safe), 1)
        self.assertEqual(p.score(blocked), p.invalid)
        self.assertEqual(p.indomitable_preference({"totals": {"不屈": 20}}, 1), 1)
        self.assertEqual(p.indomitable_preference({"totals": {"精准": 20}}, 1), 0)

    def test_ironhide_prefers_an_active_indomitable_stacker_and_respects_transfer(self):
        p = self.problem(["“暴躁铁皮”", "风丸", "砾", "云迹"], "不屈", {"不屈弹射器": 1})
        front = ((0, 4, 4, "right", None), (1, 4, 6, "right", None), (2, 3, 5, "right", None))
        away = ((0, 4, 4, "down", None), *front[1:])
        self.assertGreater(p.score(front), p.score(away))
        with_transfer = (*front, (3, 4, 7, "right", "不屈弹射器"))
        self.assertEqual(p.friendly_fire(with_transfer), 2)
        self.assertEqual(p.friendly_fire((*front, (3, 4, 7, "right", None))), -1)

    def test_ironhide_exact_model_rotates_away_from_an_ally(self):
        p = self.problem(["“暴躁铁皮”", "云迹"])
        p.allowed = [[(4, 4)], [(4, 7)]]
        blocked = ((0, 4, 4, "right", None), (1, 4, 7, "right", None))
        value, bound, proven = fixed(p, blocked, monotonic()+5)
        self.assertTrue(proven)
        self.assertEqual(value, bound)
        self.assertNotEqual(p.best[0][3], "right")
        self.assertGreaterEqual(p.friendly_fire(p.best), 0)

    def test_device_occupancy(self):
        unit = Placement(self.ids["空弦"], 1, 6)
        for stage, blocked in {
            "m01": {(2, 5), (3, 5), (3, 6)},
            "m03": {(2, 5)},
            "m04": {(1, 3), (1, 4), (1, 8)},
        }.items():
            problem = Problem(self.game, "act3autochess_" + stage, [unit], 8, {}, None, None, False, None)
            self.assertTrue(blocked.isdisjoint(problem.cells), stage)
        # 双路图的工事隐藏，单路图蓝门右侧仍可部署。
        for stage, cell in (("m02", (1, 4)), ("m03", (4, 3))):
            problem = Problem(self.game, "act3autochess_" + stage, [unit], 8, {}, None, None, False, None)
            self.assertIn(cell, problem.cells)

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
            p.priority = priority
            p.invalid = p.value = ((-1, -1), -1, -99, -1)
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

    def test_suzuran_investor(self):
        def unit(name, elite=True):
            return Placement(self.ids[name], 0, 0, elite=elite)
        suzu, tin, shu = unit("铃兰"), unit("锡人"), unit("黍")
        before = {(0, 1): tin, (0, 2): shu}
        def report(board, layers=0, bench=None):
            return turn_stack_upper_bound(self.game, board, bench, context=RoundContext(investor=layers))["totals"]
        self.assertEqual(report(before), {})
        board = {(0, 0): suzu, **before}
        self.assertEqual(report(board, 100), {"炎": 16, "远见": 8})
        self.assertEqual(report({(0, 0): suzu, (0, 2): shu}), {"炎": 16, "远见": 8})
        reserve = [unit("山"), unit("老鲤")]
        self.assertEqual(report(board, 99, reserve), {"投资人": 16, "炎": 32, "远见": 16})
        for layers in (100, 128):
            self.assertEqual(report(board, layers, reserve), {"炎": 48, "远见": 24})
        suzu.elite = False
        self.assertEqual(report(board, 100, reserve), {})
        self.assertEqual(report({(0, 0): suzu, (0, 1): unit("截云")}), {"炎": 10})
        self.assertEqual(report({(0, 0): suzu, (0, 1): unit("诗怀雅")}), {})
        self.assertEqual(report(before, 100, [suzu]), {})

    def test_suzuran_uses_peak_without_history(self):
        board = {(0, 0): Placement(self.ids["铃兰"], 0, 0),
                 (0, 1): Placement(self.ids["角峰"], 0, 1)}
        reserve = [Placement(self.ids[n], -1, i, bench=True, slot=i)
                   for i, n in enumerate(["锡人", "山", "老鲤"])]
        for elite in (False, True):
            board[0, 1].elite = elite
            for bench, layers, times in [([], 100, 1), (reserve, 99, 2), (reserve, 100, 3)]:
                report = turn_stack_upper_bound(self.game, board, bench, context=RoundContext(investor=layers))
                self.assertEqual(report["totals"], {"谢拉格": 8 * times})
                self.assertIn(f"8 × {times}", report["details"][0]["source"])

    def test_hidden_map_suzuran_search(self):
        names = "塞雷娅 风絮 仇白 华法琳 阿米娅 Mon3tr 余 可露希尔 铃兰 锡人 老鲤".split()
        cells = [(1,4),(1,5),(1,6),(1,7),(2,6),(2,7),(3,7),(4,3),(-1,0),(-1,1),(-1,2)]
        units = [Placement(self.ids[n], r, c, elite=True, slot=c if r < 0 else 0,
                           bench=r < 0, dir={3:"left", 4:"up"}.get(i, "right"))
                 for i, (n, (r,c)) in enumerate(zip(names, cells))]
        self.assertEqual(turn_stack_upper_bound(self.game, dict(zip(cells, units[:8])), units[8:])["total"], 273)
        for layers, expected in [(99, 289), (100, 313)]:
            result = solve(self.game, "act3autochess_m09", units, context=RoundContext(investor=layers))
            self.assertGreaterEqual(result["score"], expected)
            self.assertIn((-1,0), [(m["fromRow"], m["fromCol"]) for m in result["moves"]])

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
