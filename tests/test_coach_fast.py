import unittest
import time

from weishu_app.application.bounty import pool, recommend, recognize
from weishu_app.application.coach_intent import filter_cards
from weishu_app.application.live_advisor import report
from weishu_app.application.native_formation import native_plan
from weishu_app.domain.models import Placement
from weishu_app.domain.stacking import RoundContext
from weishu_app.infrastructure import alpha_policy
from weishu_app.infrastructure.alpha_env import BIN
from weishu_app.infrastructure.game_catalog import Game


def setup():
    return dict(action="liveAdvice", turn=11, coach=True, stage="act3autochess_m11",
                history=dict(intent=dict(mode=1, keep=[22], protect=[22], prefer=[22], skip=[], freeze=False)),
                units=[dict(name="空弦",row=0,col=2,instance=11,elite=True,equipment=[],direction="right"),
                       dict(name="阿米娅",row=-1,col=0,instance=22,elite=False,equipment=[],direction="right")],
                shop=dict(level=4,gold=6,upgrade=3,offers=[
                    dict(name=name,slot=i+1,locked=False,price=1,item=False) for i,name in enumerate(["泡泡","角峰"])]))


class FastTests(unittest.TestCase):
    def test_constraints(self):
        req=setup()
        cards=[dict(kind=k,action=k,unitIndex=1,names=[]) for k in ("field","bench","sell","freeze","refresh","end")]
        self.assertEqual([c["kind"] for c in filter_cards(cards,req)],["freeze","refresh","end"])
        req["history"]["intent"].update(freeze=True,skip=["refresh"])
        self.assertEqual(filter_cards(cards,req),cards[-1:])
        req["history"]["intent"]["mode"]=0
        self.assertIn(cards[0],filter_cards(cards,req))

    def test_six(self):
        game=Game()
        ids=["enemyeffect_"+v for v in ("11_7","14_7","16_9","13_8","16_3","15_7")]
        enemies={c["effectId"]:c["enemy"] for c in pool(11)}
        lines=[dict(text=enemies[k],box=[230+i%3*305,240+i//3*260,220,30]) for i,k in enumerate(ids)]
        self.assertEqual(recognize(11,lines[::-1]),ids)
        self.assertEqual(recommend(game,dict(turn=11,ids=ids,occupied=[0,1,2,3,4]))["index"],5)
        with self.assertRaises(ValueError):
            recommend(game,dict(turn=11,ids=ids,occupied=list(range(6))))
        if (BIN/"alpha_snapshot.exe").exists():
            for occupied in ([],[2]):
                pick=recommend(game,dict(setup(),ids=ids,occupied=occupied))
                self.assertIn("AlphaArk",pick["source"])
                self.assertNotIn(pick["index"],occupied)

    @unittest.skipUnless((BIN/"serve-v1").exists(),"needs updated model pack")
    def test_resident(self):
        game=Game()
        req=setup()
        ids={o.name:o.charId for o in game.operators.values()}
        alpha_policy.resident=True
        try:
            times=[]
            for i in range(5):
                start=time.perf_counter()
                advice=report(game,req)
                times.append(round((time.perf_counter()-start)*1000,1))
                self.assertTrue(advice["cards"])
                self.assertIsNotNone(advice["cards"][0].get("weight"))
                if i==0:
                    first=alpha_policy._engine.pid
                self.assertEqual(first,alpha_policy._engine.pid)
            print("Coach ms",times)
            units=[Placement(ids["空弦"],1,4,elite=True),Placement(ids["阿米娅"],-1,0,bench=True,slot=0)]
            plan=native_plan(game,req["stage"],units,8,RoundContext(turn=11),
                             dict(coachRoster=req["units"],intent=req["history"]["intent"]))
            self.assertIn((-1,0),[(m["fromRow"],m["fromCol"]) for m in plan["moves"]])
            self.assertEqual(len(plan["steps"]),len(plan["trace"]))
            self.assertEqual(first,alpha_policy._engine.pid)
        finally:
            alpha_policy.close_engine()
            alpha_policy.resident=False
