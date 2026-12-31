"""Local-contract check with the actual AlphaArk 0.3.2 network and adapter."""
import unittest

from weishu_app.infrastructure.alpha_env import BIN, NET
from weishu_app.infrastructure.alpha_policy import infer
from weishu_app.application.live_advisor import report
from weishu_app.infrastructure.game_catalog import Game


@unittest.skipUnless((BIN/"alpha_snapshot.exe").is_file() and NET.is_file(),"local engine not installed")
class SnapshotTests(unittest.TestCase):
    def test_native_snapshot(self):
        game = Game()
        positions = [dict(col=2,name="维式重锤",upgraded=True)]
        roster = [dict(name="空弦",row=-1,col=4,elite=False,instance=7,equipment=[]),
                  dict(name="角峰",row=1,col=3,elite=False,instance=9,equipment=["坚守盾牌"])]
        offers = [dict(slot=1,item=False,name="灰喉",price=1,locked=False)]
        shop = dict(level=3,gold=8,upgrade=4,offers=offers)
        req = dict(action="liveAdvice",coach=True,turn=5,stage="act3autochess_m11",units=roster,
                   loosePositions=positions,loose=["维式重锤"],shop=shop)

        def actions():
            return [row["action"] for row in infer(req,[])]
        first = actions()
        self.assertTrue({"sell","field","bench","freeze","equip","buy","level","refresh","end"}
                        <= {a["kind"] for a in first}, first)
        self.assertEqual({a["uid"] for a in first if a["kind"]=="sell"},{0,1})
        self.assertTrue(any(a["kind"]=="equip" and a["item"]==0 and a["target"]==0 for a in first))
        self.assertIsNotNone(report(game,req)["cards"][0].get("weight"))
        req["history"] = dict(benched=[7],fielded=[9],froze=True)
        shop.update(gold=0,offers=[])
        zero = actions()
        self.assertFalse(any(a["kind"] in ("field","bench","freeze") for a in zero))
        self.assertIn("equip",[a["kind"] for a in zero])
        self.assertTrue(report(game,req)["cards"][0].get("weight") is not None)
        shop["rewards"] = [dict(offers[0],price=0)]
        self.assertEqual(actions(),[dict(kind="offer",idx=0)])
        self.assertEqual(report(game,req)["cards"][0]["kind"],"offer")
