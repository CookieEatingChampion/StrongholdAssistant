# -*- coding: utf-8 -*-
"""开局分析规则 / OCR 文本匹配的无窗口测试。

    cd weishu/app
    python -m tests.test_analysis
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from weishu_app.application import opening_analysis as analysis
from weishu_app.domain import ban_rules
from weishu_app.infrastructure.game_catalog import Game


def main() -> int:
    game = Game()
    ops = list(game.operators.values())

    # 主盟约全禁 -> 禁用；去掉一个 -> 可用
    main_op = next(o for o in ops if o.main)
    banned = set(main_op.main)
    assert ban_rules.is_operator_banned(main_op, banned), "主盟约全禁应禁用"
    banned2 = set(main_op.main[1:])
    assert not ban_rules.is_operator_banned(main_op, banned2), "还有主盟约可用时不应禁用"
    print(f"主盟约规则：{main_op.name} ✓")

    # 只有副盟约：全禁 -> 禁用；留一个 -> 可用
    sub_op = next(o for o in ops if not o.main and len(o.sub) >= 1)
    assert ban_rules.is_operator_banned(sub_op, set(sub_op.sub)), "副盟约全禁应禁用"
    if len(sub_op.sub) > 1:
        assert not ban_rules.is_operator_banned(sub_op, set(sub_op.sub[1:])), "还有副盟约可用时不应禁用"
    print(f"副盟约规则：{sub_op.name} ✓")

    # 结果集：禁用 + 可用 = 总数
    res = ban_rules.analyze(game, banned)
    assert len(res["banned"]) + len(res["usable"]) == len(game.operators)
    print(f"结果集：禁用 {len(res['banned'])} / 可用 {len(res['usable'])} ✓")

    # OCR 文本匹配：一行里塞多个盟约 + Boss + 特训敌人
    main, sub = analysis.match_bonds(["禁用盟约：炎 精准 迅捷"], game.bonds)
    assert "炎" in main and "精准" in sub and "迅捷" in sub
    print("盟约匹配：", main, sub, "✓")

    boss = analysis.match_boss(["BOSS 萨米的意志"], game.analysis["bosses"])
    assert boss and "萨米" in boss["name"], boss
    assert analysis.match_boss(["假想敌：虫"], game.analysis["bosses"]) is None
    print("Boss 匹配：", boss["name"], "✓")

    hits = analysis.match_training(["特训敌人：妖怪 寒霜 御4"],
                                   game.analysis["training_groups"])
    assert "飞行" in hits and "妖怪" in hits["飞行"], hits
    boxes = [
        {"text": text, "box": box, "score": .98} for text, box in (
            ("假想敌：胄", [210, 330, 100, 26]),
            ("敌方领袖", [930, 310, 92, 26]),
            ("阿利斯泰尔，帝国余", [910, 348, 240, 27]),
            ("晖", [910, 380, 26, 27]),
            ("特训敌人·持续", [922, 447, 173, 27]),
            ("特训敌人", [926, 504, 104, 27]),
            ("频次", [1038, 506, 54, 27]),
            ("隐匿", [350, 505, 48, 27]),
        )
    ]
    boss, hits = analysis.match_boss_panel(boxes, game.analysis["bosses"],
                                          game.analysis["training_groups"])
    assert boss and boss["name"] == "阿利斯泰尔，帝国余晖", boss
    assert hits == {"持续": [], "频次": []}, hits
    print("特训匹配：", hits, "✓")

    # 真实截图：图标颜色识别（亮绿=可用，灰=禁用）
    from weishu_app.infrastructure.ocr import models_ready

    shot = os.path.join("assets", "samples", "ban_view.jpg")
    shot2 = os.path.join("assets", "samples", "ban_view2.jpg")
    ready, reason = models_ready()
    if ready and os.path.exists(shot) and os.path.exists(shot2):
        from PySide6.QtGui import QColor, QImage, QPainter
        from weishu_app.infrastructure.ban_image import detect_ban_view
        from weishu_app.infrastructure.opening_ocr import recognize_opening

        det = detect_ban_view(shot)
        assert det["ok"], det
        assert set(det["main"]) == {"萨尔贡", "维多利亚", "叙拉古", "乌萨斯", "伊比利亚"}, det
        assert set(det["sub"]) == {"迅捷", "灵巧", "坚守", "不屈", "聚合"}, det

        # 第二场实际对局会挪动干员盟约图标，不可用预设顺序读取。
        opening = recognize_opening(QImage(shot2))
        other = opening.bans
        assert other["ok"], other
        assert set(other["main"]) == {"炎", "谢拉格", "阿戈尔", "卡西米尔", "莱塔尼亚"}, other
        assert set(other["sub"]) == {"精准", "迅捷", "奇迹", "突袭", "聚合"}, other
        boss, groups = analysis.match_boss_panel(opening.boss_lines, game.analysis["bosses"],
                                                game.analysis["training_groups"])
        assert boss and boss["name"] == "假想敌：铳", boss
        assert set(groups) == {"复苏", "隐匿", "持续"}, groups

        # 快捷截图可能把鼠标一起截进来，遮住任意一个盟约标题。
        for y, title in ((214, "核心盟约"), (478, "附加盟约")):
            covered = QImage(shot2)
            painter = QPainter(covered)
            painter.fillRect(122, y - 22, 64, 44, QColor("#404040"))
            painter.end()
            recovered = recognize_opening(covered, include_boss=False)
            assert not any(title in line["text"] for line in recovered.lines)
            assert recovered.bans["ok"], recovered.bans
            assert recovered.bans["main"] == other["main"]
            assert recovered.bans["sub"] == other["sub"]

        # 缺少对应提示时，不可把另一栏同一行的提示误用作标题。
        incomplete = QImage(shot2)
        painter = QPainter(incomplete)
        painter.fillRect(80, 186, 540, 58, QColor("#404040"))
        painter.end()
        failed = detect_ban_view(incomplete)
        assert not failed["ok"] and "核心盟约" in failed["reason"] and "附加盟约" not in failed["reason"], failed

        # 交换实拍图标亮灭，覆盖原样本未出现的第一排副盟约被禁的情况。
        source = QImage(shot)
        modified = source.copy()
        painter = QPainter(modified)
        for y1, col1, y2, col2 in ((313, 0, 313, 6), (577, 0, 757, 1), (577, 3, 757, 2)):
            x1, x2 = 74 + 108 * col1, 74 + 108 * col2
            painter.drawImage(x1-46, y1-46, source.copy(x2-46, y2-46, 92, 92))
            painter.drawImage(x2-46, y2-46, source.copy(x1-46, y1-46, 92, 92))
        painter.end()
        modified = modified.scaledToWidth(960)
        padded = QImage(1152, 690, QImage.Format_RGB888)
        padded.fill("#111111")
        painter = QPainter(padded)
        painter.drawImage(96, 65, modified)
        painter.end()
        varied = detect_ban_view(padded)
        assert varied["ok"], varied
        assert set(varied["main"]) == {"炎", "萨尔贡", "叙拉古", "乌萨斯", "伊比利亚"}, varied
        assert set(varied["sub"]) == {"精准", "奇迹", "坚守", "不屈", "聚合"}, varied
        assert not detect_ban_view(source.copy(0, 0, 1600, 680))["ok"]
        print("两张实拍、标题遮挡、缩放平移和截断样本的区域识别 ✓")
    else:
        print(f"（跳过实拍 OCR：{reason or '缺少测试截图'}）")

    print("分析模块测试通过 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
