"""Local-contract check with the actual AlphaArk 0.3.2 network and adapter."""
import unittest

from weishu_app.infrastructure.alpha_env import BIN, NET
from weishu_app.infrastructure.alpha_policy import infer
from weishu_app.application.live_advisor import report
from weishu_app.infrastructure.game_catalog import Game


@unittest.skipUnless((BIN/"alpha_snapshot.exe").is_file() and NET.is_file(),"local engine not installed")
class SnapshotTests(unittest.TestCase):
    def test_full_reward_sale(self):
        roster = [dict(name=n,row=-1,col=i,elite=False,instance=i+1,equipment=[])
                  for i,n in enumerate("空弦 角峰 灰喉 慕斯 泡泡 星源 摆渡人 拜松 铃兰 夏栎".split())]
        roster += [dict(name=n,row=i//4,col=1+i%4,elite=True,instance=i+30,equipment=[],direction="right")
                   for i,n in enumerate("星源 铃兰 空弦 角峰 拜松 灰喉 慕斯 泡泡".split())]
        reward = dict(slot=1,item=False,name="空弦",price=0,locked=False)
        req = dict(action="liveAdvice",coach=True,turn=5,stage="act3autochess_m11",units=roster,
                   shop=dict(level=4,gold=8,upgrade=4,offers=[],rewards=[reward]))
        game = Game()
        card=report(game,req)["cards"][0]
        self.assertEqual(card["kind"],"sell")
        self.assertIsNotNone(card.get("weight"))
        sold=roster.pop(card["unitIndex"])
        self.assertEqual(sold["row"],-1)
        self.assertIn(sold["name"],card["action"])
        req["shop"]["gold"]=card["left"]
        self.assertEqual(report(game,req)["cards"][0]["kind"],"offer")

    def test_native_plan(self):
        from weishu_app.domain.models import Placement
        from weishu_app.domain.stacking import RoundContext
        from weishu_app.application.native_formation import native_plan
        game=Game()
        ids={o.name:o.charId for o in game.operators.values()}
        names=["空弦","华法琳","渡桥"]
        units=[Placement(ids[n],1,i+3,elite=True) for i,n in enumerate(names)]
        live=[dict(name=n,row=0,col=i+1,elite=True,direction="right",equipment=[])
              for i,n in enumerate(names)]
        for stage in ["act3autochess_m11","act3autochess_m10"]:
            plan=native_plan(game,stage,units,8,RoundContext(turn=10),dict(coachRoster=live))
            self.assertEqual(plan["strategy"],"AlphaArk 原生站位")
            self.assertIn("试战漏敌",plan["battleNote"])
            self.assertEqual(len(plan["trace"]),len(plan["steps"]))
            self.assertEqual(len({(m["row"],m["col"]) for m in plan["moves"]}),3)
            self.assertEqual({m["fromCol"] for m in plan["moves"]},{3,4,5})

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
