import json
import os
import unittest
from unittest.mock import patch, MagicMock

from weishu_app.application.live_advisor import advise
from weishu_app.infrastructure.game_catalog import Game


class AdvisorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()
        cls.op = next(o for o in cls.game.operators.values() if o.name=="空弦")

    def setUp(self):
        self.offer = dict(slot=2,item=False,name="空弦",price=3,locked=False)
        self.shop = dict(level=6,gold=7,offers=[self.offer],freeRefreshes=None)
        self.req = dict(turn=5,shop=self.shop,stage="act3autochess_m11",units=[],
                        preferred=[self.op.charId],bonds=[])

    def test_planner_cards(self):
        from weishu_app.application.live_advisor import planner_advice
        request = dict(self.req,level=6,gold=7,free=0,cards=["空弦"],excluded=[],context={})
        self.assertIn("模拟第 5 回合",planner_advice(self.game,request))
        self.assertIn("已禁用",planner_advice(self.game,dict(request,excluded=["空弦"])))
        self.assertIn("未找到",planner_advice(self.game,dict(request,cards=["未知干员"])))

    def test_pool_and_slots(self):
        import random
        from weishu_app.infrastructure.alpha_policy import pool,roll
        rng = random.Random(42)
        roster = [dict(name=self.op.name,elite=True)]
        full = pool(self.game,6,[],[])
        self.assertEqual(full[self.op.name]-pool(self.game,6,[],roster)[self.op.name],3)
        self.assertNotIn("盟约·辅助干员",full)
        for level,n in enumerate([3,4,4,5,5,5],1):
            eligible = pool(self.game,level,[self.op.name],roster)
            self.assertNotIn(self.op.name,eligible)
            names = roll(self.game,dict(level=level,excluded=[self.op.name],units=roster),rng)
            self.assertEqual(len(names),n)
            self.assertTrue(set(names)<=eligible.keys())
        one = next(iter(full))
        self.assertEqual(roll(self.game,dict(level=6,excluded=set(full)-{one},units=[]),rng),[one]*5)

    @patch("weishu_app.infrastructure.alpha_policy.infer")
    @patch("weishu_app.infrastructure.advisor_model.explain")
    def test_policy_controls_order(self,explain,infer):
        from weishu_app.application.live_advisor import report
        infer.return_value = [dict(action=dict(kind="buy",idx=0),logit=2),
                              dict(action=dict(kind="end"),logit=5)]
        explain.return_value = "倾向节省开支，代价是错过目标。"
        data = report(self.game,dict(self.req,action="liveAdvice",useModel=True))
        self.assertEqual([x["kind"] for x in data["cards"]],["end","buy"])
        self.assertAlmostEqual(sum(x["weight"] for x in data["cards"]),100)
        self.assertIn("倾向",data["explanation"])
        local = report(self.game,dict(self.req,action="liveAdvice"))
        self.assertEqual(data["cards"],local["cards"])
        self.assertEqual(data["plan"],local["plan"])
        self.assertEqual(data["cards"][0]["intents"],["保留资源"])
        explain.assert_called_once()
        infer.side_effect = FileNotFoundError()
        fallback = report(self.game,dict(self.req,action="liveAdvice"))
        self.assertIn("本地规则",fallback["text"])
        self.assertNotIn("weight",fallback["cards"][0])

    @patch("weishu_app.infrastructure.alpha_policy.infer",side_effect=FileNotFoundError)
    def test_plan_lifetime_and_evidence(self,_):
        from weishu_app.application.live_advisor import report
        request = dict(self.req,action="liveAdvice")
        first = report(self.game,request)
        self.assertEqual(first["plan"]["target"],"空弦")
        self.assertIn("推进规划",first["cards"][0]["intents"])
        request.update(previousPlan=first["plan"],turn=6)
        self.assertIn("延续第 5 回合",report(self.game,request)["plan"]["detail"])
        request["bans"] = dict(exclusions={"示例":["空弦"]})
        self.assertNotEqual(report(self.game,request)["plan"]["target"],"空弦")
        request.pop("bans")
        request["units"] = [dict(name="空弦",row=-1,col=i,elite=False) for i in range(2)]
        purchase = report(self.game,request)["cards"][0]
        self.assertEqual(purchase["intents"][0],"精锐合成")
        self.assertIn("已有 2 张",purchase["reason"])
        request.update(units=[dict(name="空弦",row=-1,col=0,elite=True)])
        self.assertNotEqual(report(self.game,request)["plan"]["target"],"空弦")
        request.update(previousPlan=None,units=[])
        self.assertEqual(report(self.game,request)["plan"]["start"],6)

    @patch("weishu_app.infrastructure.alpha_policy.infer")
    def test_coach_sequence(self,infer):
        from weishu_app.application.live_advisor import report
        infer.return_value = [dict(action=dict(kind="buy",idx=0),logit=1),
                              dict(action=dict(kind="end"),logit=10)]
        def step():
            return report(self.game,dict(self.req,action="liveAdvice",coach=True))
        self.assertEqual(step()["coachPhase"],"spend")
        self.assertEqual([c["kind"] for c in step()["cards"]],["buy"])
        self.shop.update(gold=0)
        self.assertEqual(step()["coachPhase"],"formation")
        self.shop.update(rewards=[dict(self.offer,price=0)])
        self.assertEqual(step()["coachPhase"],"reward")
        self.shop.update(rewards=[],gold=1)
        self.assertEqual(step()["coachPhase"],"formation")
        self.shop.update(level=4,upgrade=1)
        self.assertEqual(step()["cards"][0]["kind"],"level")
        self.shop.update(offers=[],gold=6,upgrade=9)
        self.assertEqual(step()["cards"][0]["kind"],"refresh")
        self.shop.update(offers=[dict(self.offer,price=-1)])
        self.assertEqual(step()["coachPhase"],"sync")

    def test_purchase(self):
        text = advise(self.game,self.req)
        self.assertIn("买右起第2格 空弦，花 3，至少余 4",text)
        self.assertIn("理论层差",text)
        self.shop["gold"] = 2
        self.assertNotIn("买右起",advise(self.game,self.req))
        self.shop["gold"] = 7
        self.req["units"] = [dict(name="空弦",row=-1,col=i,elite=False) for i in range(10)]
        self.assertIn("备战已满",advise(self.game,self.req))

    def test_refresh(self):
        self.offer.update(item=True,name="装备")
        self.req["units"] = [dict(name="华法琳",row=1,col=4,elite=False)]
        text = advise(self.game,self.req)
        self.assertIn("依次找 1. 空弦",text)
        self.assertIn("未命中停刷",text)
        self.req["bans"] = dict(exclusions={"禁用":["空弦"]})
        self.assertNotIn("空弦",advise(self.game,self.req))
        self.offer["locked"] = True
        self.assertNotIn("后刷一次",advise(self.game,self.req))

    def test_early_contact_with_warfarin(self):
        self.req["units"] = [dict(name="华法琳",row=1,col=4,elite=False,direction="down")]
        text = advise(self.game,self.req)
        self.assertIn("3行5列 →",text)
        self.assertIn("可接华法琳增幅",text)

    def test_follow_up_budget(self):
        other = next(o for o in self.game.operators.values() if o.name=="华法琳")
        self.req["preferred"].append(other.charId)
        self.shop["offers"].append(dict(self.offer,slot=1,name=other.name,price=4))
        self.assertIn("余 0，两张到手",advise(self.game,self.req))
        self.shop["gold"] = 6
        self.assertNotIn("两张到手",advise(self.game,self.req))

    def test_rewards_and_missing(self):
        self.shop["rewards"] = [dict(self.offer,price=0)]
        self.assertIn("奖励选取",advise(self.game,self.req))
        self.req["shop"] = None
        self.assertIn("暂停消费",advise(self.game,self.req))

    @patch.dict(os.environ, STRONGHOLD_ADVISOR_URL="http://127.0.0.1:8000/v1/chat/completions",
                STRONGHOLD_ADVISOR_MODEL="local",STRONGHOLD_ADVISOR_KEY="secret")
    @patch("weishu_app.infrastructure.advisor_model.build_opener")
    def test_model(self,build):
        self.req.update(useModel=True,session="private-session")
        self.shop.update(level=5,upgrade=2)
        def reply(req,timeout):
            self.assertNotIn(b"secret",req.data)
            self.assertNotIn(b"private-session",req.data)
            plans = json.loads(json.loads(req.data)["messages"][1]["content"])["plans"]
            order = list(reversed(range(len(plans))))
            content = json.dumps(dict(explanation="优先补齐阵容，代价是减少刷新空间。"))
            response = MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(dict(choices=[dict(message=dict(content=content))])).encode()
            return response
        build.return_value.open.side_effect = reply
        text = advise(self.game,self.req)
        self.assertIn("大模型解读",text)
        self.assertNotIn("spend",text)
        def invalid(req,timeout):
            response = reply(req,timeout)
            raw = dict(order=[999],focus="经济")
            response.__enter__.return_value.read.return_value = json.dumps(
                dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode()
            return response
        build.return_value.open.side_effect = invalid
        self.assertIn("保留原始决策",advise(self.game,self.req))
        build.return_value.open.side_effect = TimeoutError("secret")
        text = advise(self.game,self.req)
        self.assertIn("保留原始决策",text)
        self.assertNotIn("secret",text)
