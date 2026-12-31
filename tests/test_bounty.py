import unittest

from weishu_app.application.bounty import pool, recognize, recommend
from weishu_app.infrastructure.alpha_env import BIN, NET
from weishu_app.infrastructure.game_catalog import Game


class BountyTests(unittest.TestCase):
    def test_order_and_ambiguity(self):
        for turn, count in [(3,47),(9,22),(11,25)]:
            cards = pool(turn)
            self.assertEqual(len(cards),count)
            for i in range(0,count,3):
                selected = (cards+cards)[i:i+3]
                lines = [dict(text="添加1只"+c["enemy"]+"，将其击倒者获得资金",box=[x*200,40,170,20])
                         for x,c in enumerate(selected)]
                self.assertEqual(recognize(turn,lines[::-1]),[c["effectId"] for c in selected])
                self.assertEqual(recognize(turn,lines[:2]),[])
        self.assertEqual(recognize(3,[dict(text="悬赏·飞行II",box=[0,0,100,20])]),[])

    def test_validation(self):
        ids=[c["effectId"] for c in pool(3)[:3]]
        for invalid in [ids[:2],ids[:2]+ids[:1],ids[:2]+[pool(9)[1]["effectId"]]]:
            with self.assertRaises(ValueError):
                recommend(None,dict(turn=3,ids=invalid))
        self.assertIn("本地",recommend(Game(),dict(turn=3,ids=ids))["source"])

    @unittest.skipUnless((BIN/"alpha_snapshot.exe").is_file() and NET.is_file(),"local engine not installed")
    def test_live_model(self):
        game = Game()
        for turn in (3,9,11):
            cards=pool(turn)[:3]
            request=dict(turn=turn,stage="act3autochess_m11",ids=[c["effectId"] for c in cards],
                         units=[dict(name="空弦",row=1,col=3,elite=False,equipment=[])],
                         shop=dict(level=3,gold=4,upgrade=4,offers=[]))
            result=recommend(game,request)
            self.assertIn("AlphaArk",result["source"])
            self.assertIn(result["index"],range(3))
