# -*- coding: utf-8 -*-
"""无窗口自检：验证「放人 / 拒绝非法格 / 穿装备 / 盟约计数」这条主链路。

    cd weishu/app
    python -m tests.selftest
"""
from __future__ import annotations

import os
import sys
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from weishu_app.infrastructure.game_catalog import Game
from weishu_app.presentation import simulator_page
from weishu_app.presentation.widgets.board import BoardView
from weishu_app.presentation.widgets.drag_types import OP_MIME
from weishu_app.presentation.widgets.operator_pool import PoolWidget


def drop_at(board, r: int, c: int, mime) -> bool:
    """在棋盘 (r,c) 位置模拟一次拖放，返回是否被接受。"""
    f = board.field
    x = board.PAD + (c - f.col0 + 0.5) * board.cell
    y = board.PAD + (r - f.row0 + 0.5) * board.cell
    ev = QDropEvent(QPointF(x, y), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
    board.dropEvent(ev)
    return ev.isAccepted()


def drop_at_point(board, point, mime) -> bool:
    ev = QDropEvent(QPointF(point.x(), point.y()), Qt.MoveAction, mime,
                    Qt.LeftButton, Qt.NoModifier)
    board.dropEvent(ev)
    return ev.isAccepted()


def main() -> int:
    app = QApplication(sys.argv)
    game = Game()
    board = BoardView(game)

    stage = game.stage_order[0][0]
    field = game.fields[(stage, 1)]
    board.set_field(field)
    print(f"载入 {field.stage_name} 场地{field.index} {field.rows}x{field.cols}")

    shot = game.field_shot(field)
    assert shot and os.path.exists(shot), f"地图截图缺失：{shot}"
    print(f"地图截图：{os.path.basename(shot)} ✓")

    deploy = [(r, c) for r in range(field.rows) for c in range(field.cols)
              if field.legend.get(field.matrix[r][c], {}).get("可部署") == "是"]
    blocked = [(r, c) for r in range(field.rows) for c in range(field.cols)
               if field.legend.get(field.matrix[r][c], {}).get("可部署") != "是"]
    print(f"可部署格 {len(deploy)} 个")

    op = next(o for o in game.operators.values() if o.main)
    r, c = deploy[0]
    assert board.place(op.charId, r, c), "可部署格应当能放人"
    assert len(board.placements) == 1, "同一格只能保留一个干员"
    br, bc = blocked[0]
    assert not board.place(op.charId, br, bc), "障碍/门上不能放人"

    # 裁切：视窗应比整张场地小
    assert field.vrows <= field.rows and field.vcols <= field.cols, "裁切尺寸异常"
    print(f"裁切后视窗 {field.vrows}x{field.vcols}（原 {field.rows}x{field.cols}）")

    # 同名干员可以重复上场，但盟约只计一次
    r2, c2 = deploy[1]
    assert board.place(op.charId, r2, c2), "同一干员应能重复上场"
    assert len(board.placements) == 2
    for bname in op.bonds:
        assert game.bond_counts(board.placements).get(bname) == 1, "重复干员的盟约只计一次"
    board.remove(r2, c2)

    # 高台限制：近战不能上高台，远程可以
    highs = [(rr, cc) for rr, cc in deploy
             if field.legend.get(field.matrix[rr][cc], {}).get("高度") == "高台"]
    if highs:
        melee = next(o for o in game.operators.values() if o.is_melee)
        ranged = next(o for o in game.operators.values() if not o.is_melee)
        hr, hc = highs[0]
        assert not board.place(melee.charId, hr, hc), "近战位不应能站高台"
        assert board.place(ranged.charId, hr, hc), "远程位应当能站高台"
        board.remove(hr, hc)
        print("高台规则：近战拒绝 / 远程放行 ✓")

    # 移动：换位后装备跟着走
    eq1, eq2 = game.equips[0], game.equips[1]
    assert board.equip(eq1.name, r, c), "第一件装备应成功"
    assert board.equip(eq2.name, r, c), "第二件装备应成功"
    assert not board.equip(eq1.name, r, c), "第三件应被拒绝（最多 2 件）"
    assert board.move_op(("board", r, c), ("board", r2, c2)), "应当能移动到空格"
    assert (r, c) not in board.placements and (r2, c2) in board.placements
    assert len(board.placements[(r2, c2)].equips) == 2, "移动后装备应保留"
    print("移动：位置与装备都跟着走 ✓")

    # 盟约计数
    counts = game.bond_counts(board.placements)
    for b in op.bonds:
        assert counts.get(b) == 1, f"盟约 {b} 计数应为 1"
    active = [b.name for b in game.bonds if counts.get(b.name, 0) >= b.need and counts.get(b.name)]
    print(f"{op.name}：盟约 {op.bonds} -> 已激活 {active}")

    # 现在只保留场地1：场地3 不再加载
    assert (stage, 3) not in game.fields, "现在只应加载场地1"
    print("只保留场地1 ✓")

    # ---- 换人 / 交换 / 备战区 ----
    b = game.fields[(stage, 1)]
    board.set_field(b)
    cells = [(r, c) for r in range(b.rows) for c in range(b.cols)
             if b.legend.get(b.matrix[r][c], {}).get("可部署") == "是"]
    ops = [o for o in game.operators.values() if o.main][:3]
    assert board.place(ops[0].charId, *cells[0]), "第一人上场"
    assert board.place(ops[1].charId, *cells[1]), "第二人上场"
    # 换人：把 pool 里的第三人拖到已占格 -> 替换原干员
    assert board.place(ops[2].charId, *cells[0]), "占位格应允许换人"
    assert board.placements[cells[0]].charId == ops[2].charId, "换人后应是新干员"
    assert ops[0].charId not in {p.charId for p in board.placements.values()}, "旧干员下场"
    # 交换：场上两人对调
    a1, a2 = cells[1], cells[2]
    board.place(ops[0].charId, *a2)
    c1 = board.placements[a1].charId
    c2 = board.placements[a2].charId
    assert board.move_op(("board", *a1), ("board", *a2)), "两个已占格应能交换"
    assert board.placements[a2].charId == c1 and board.placements[a1].charId == c2, "交换后应互换"
    print("换人 / 交换 ✓")

    # 备战区：奇迹/远见/投资人 计入，其它盟约不计
    board.clear()
    bench_ok = next(o for o in game.operators.values() if "远见" in o.sub)
    bench_no = next(o for o in game.operators.values()
                    if not set(o.bonds) & {"奇迹", "远见", "投资人"})
    assert board.place_bench(bench_ok.charId, 0), "备战区第一位"
    assert board.place_bench(bench_no.charId, 1), "备战区第二位"
    cnt = game.bond_counts(board.placements, board.bench)
    assert cnt.get("远见") == 1, "备战区的远见应计入"
    for bname in bench_no.bonds:
        assert cnt.get(bname, 0) == 0, f"{bname} 不该由备战区计入"
    print(f"备战区：{bench_ok.name} 的远见计入，{bench_no.name} 的盟约不计 ✓")

    # ---- 拖拽链路：mime 必须是 bytes，drop 要真的能动 ----
    board.clear()
    p1, p2 = cells[0], cells[1]
    assert board.place(ops[0].charId, *p1)
    mime = BoardView.mime_move_board(*p1)
    assert bytes(mime.data("application/x-weishu-move")) == f"board,{p1[0]},{p1[1]}".encode(), \
        "移动 mime 数据不对"
    assert drop_at(board, *p2, mime), "场上拖拽到空格应被接受"
    assert p1 not in board.placements and p2 in board.placements, "拖拽后位置应更新"
    print("拖拽：场上换位 mime + drop ✓")

    # 备战区 -> 场上
    board.clear()
    assert board.place_bench(bench_ok.charId, 0)
    mime = BoardView.mime_move_bench(0)
    assert bytes(mime.data("application/x-weishu-bench")) == b"bench,0"
    assert drop_at(board, *cells[0], mime), "备战区拖到棋盘应被接受"
    assert board.placements and not board.bench, "应从备战区移到场上"
    print("拖拽：备战区 → 棋盘 ✓")

    # ---- 朝向：放置/移动都会进入选向，取消要能回滚 ----
    board.clear()
    mime = QMimeData()
    mime.setData("application/x-weishu-op", ops[0].charId.encode())
    assert drop_at(board, *cells[0], mime), "放下干员"
    assert board._facing == cells[0], "放置后应进入选向"
    chip = board._cancel_rect()
    ev = QMouseEvent(QEvent.MouseButtonPress,
                     QPointF(chip.center().x(), chip.center().y()),
                     QPointF(chip.center().x(), chip.center().y()),
                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    board.mousePressEvent(ev)
    assert board._facing is None and not board.placements, "点取消应撤销这次部署"
    print("朝向：放置 → 点取消 → 撤销部署 ✓")

    # 场上移动也会进入选向，取消回到原位
    board.clear()
    assert board.place(ops[0].charId, *cells[0])
    mime = BoardView.mime_move_board(*cells[0])
    assert drop_at(board, *cells[1], mime), "拖到新格"
    assert board._facing == cells[1], "移动后也应进入选向"
    board._cancel_facing()
    assert cells[0] in board.placements and cells[1] not in board.placements, "取消应回到原位"
    print("朝向：移动 → 取消 → 回到原位 ✓")

    # 交换：被交换的朝向不变，取消可换回
    board.clear()
    board.place(ops[0].charId, *cells[0])
    board.place(ops[1].charId, *cells[1])
    board.placements[cells[1]].dir = "left"
    mime = BoardView.mime_move_board(*cells[0])
    assert drop_at(board, *cells[1], mime), "拖到已占格应交换"
    other_dir = board.placements[cells[0]].dir
    assert other_dir == "left", "被交换的干员朝向应保持"
    board._cancel_facing()
    assert board.placements[cells[0]].charId == ops[0].charId, "取消后应换回"
    print("朝向：交换 → 对方朝向不变 / 取消可回滚 ✓")

    # 拖到备战区不进入选向
    board.clear()
    mime = QMimeData()
    mime.setData("application/x-weishu-op", ops[0].charId.encode())
    bench_hit = board.hit(board._bench_center(0))
    assert bench_hit and bench_hit[0] == "bench"
    assert drop_at_point(board, board._bench_center(0), mime), "放进备战区"
    assert board._facing is None, "备战区不需要选向"
    print("朝向：备战区不触发 ✓")

    # 拖回干员池 = 移除
    pool = PoolWidget(game)
    got = []
    pool.remove_drop.connect(lambda r, c: got.append((r, c)))
    mime = BoardView.mime_move_board(2, 3)
    ev = QDropEvent(QPointF(10, 10), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
    pool.dropEvent(ev)
    assert got == [(2, 3)], f"池子应收到移除请求，实际 {got}"
    print("拖回干员池 → 通知移除 ✓")

    # 显示干员名称：开关必须真的改变棋盘绘制
    board.clear()
    board.set_field(game.fields[(stage, 1)])
    assert board.place(ops[0].charId, *cells[0]), "名称测试需要先放一个人"
    board.set_show_names(False)
    off = board.grab().toImage()
    board.set_show_names(True)
    on = board.grab().toImage()
    assert off != on, "「显示干员名称」开关没有改变棋盘绘制"
    board.set_show_names(False)
    print("显示干员名称：开关改变棋盘绘制 ✓")

    page = simulator_page.SimulatorPage(game)
    page.show()
    full_board = page.board
    assert full_board.place(op.charId, *cells[0])
    page.chk_names.setChecked(True)
    with patch.object(simulator_page, "turn_stack_upper_bound", wraps=simulator_page.turn_stack_upper_bound) as stack:
        page.btn_simple.click()
        app.processEvents()
        simple = page.board
        assert (simple.field.vrows, simple.field.vcols) == (2, 5)
        assert page.scroll.widget() is simple and page.stack_summary.isHidden() and page.cb_stage.isHidden()
        assert simple.show_names
        mime = QMimeData()
        mime.setData(OP_MIME, op.charId.encode())
        for r in range(2):
            for c in range(5):
                assert drop_at(simple, r, c, mime)
        assert len(simple.placements) == 10 and simple._facing is None
        assert not simple.place(op.charId, 2, 0)
        assert simple.equip(eq1.name, 1, 4)
        assert page.bonds.rows[op.main[0]].count == 1
        stack.assert_not_called()
        page.btn_full_map.click()
        assert page.board is full_board and full_board.placements[cells[0]].charId == op.charId
        assert not page.stack_summary.isHidden() and not page.cb_stage.isHidden()
        stack.assert_called_once()
        page.btn_simple.click()
        assert simple.placements[(1, 4)].equips == [eq1.name]
        page.pool.remove_drop.emit(1, 4)
        assert (1, 4) not in simple.placements
        page.btn_clear.click()
        assert not simple.placements and full_board.placements
        stack.assert_called_once()
    page.close()
    print("简易模式：10 格可部署、盟约计数、跳过叠层、切换保留布阵 ✓")

    single_lane = game.fields[("act3autochess_m03", 1)]
    board.set_field(single_lane)
    melee = next(unit for unit in game.operators.values() if unit.is_melee)
    ranged = next(unit for unit in game.operators.values() if not unit.is_melee)
    for row, col in ((3, 2), (3, 3), (2, 6), (2, 7)):
        assert single_lane.view[row - 1][col - 1] == "^"
        cell = (single_lane.row0 + row - 1, single_lane.col0 + col - 1)
        assert not board.place(melee.charId, *cell)
        assert board.place(ranged.charId, *cell)
    for row, col in ((4, 2), (2, 4)):
        assert single_lane.view[row - 1][col - 1] == "o"
        assert not board.place(ranged.charId, single_lane.row0 + row - 1, single_lane.col0 + col - 1)
    print("单路图：四处高台与两处禁放格 ✓")

    print("自检通过 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
