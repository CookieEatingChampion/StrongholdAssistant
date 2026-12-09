# -*- coding: utf-8 -*-
"""生成《卫戍协议·阵容工作台 —— 代码结构与界面实现说明》docx。"""
from __future__ import annotations

import os

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "卫戍协议_代码结构与界面实现说明.docx")

ACCENT = RGBColor(0x1F, 0x4E, 0x79)
DIM = RGBColor(0x59, 0x59, 0x59)


def cn(run, name="微软雅黑"):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)


def setup(doc: Document) -> None:
    from docx.shared import Mm
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)     # A4
    sec.left_margin = sec.right_margin = Mm(20)
    sec.top_margin = sec.bottom_margin = Mm(18)

    st = doc.styles["Normal"]
    st.font.name = "微软雅黑"
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    st.paragraph_format.space_after = Pt(4)
    st.paragraph_format.line_spacing = 1.25
    for lvl, size in ((1, 15), (2, 12.5), (3, 11)):
        h = doc.styles[f"Heading {lvl}"]
        h.font.name = "微软雅黑"
        h.font.size = Pt(size)
        h.font.color.rgb = ACCENT
        h.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        h.paragraph_format.space_before = Pt(10 if lvl == 1 else 8)
        h.paragraph_format.space_after = Pt(4)
        h.paragraph_format.keep_with_next = True


def para(doc, text, size=10.5, bold=False, color=None, align=None, space_after=4):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.bold = bold
    if color is not None:
        r.font.color.rgb = color
    cn(r)
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    return p


def bullet(doc, text, size=10.5):
    p = doc.add_paragraph(style="List Bullet")
    r = p.add_run(text)
    r.font.size = Pt(size)
    cn(r)
    p.paragraph_format.space_after = Pt(2)
    return p


def table(doc, headers, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Light Grid Accent 1"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ""
        r = cell.paragraphs[0].add_run(h)
        r.bold = True
        r.font.size = Pt(9.5)
        cn(r)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            r = cells[i].paragraphs[0].add_run(str(v))
            r.font.size = Pt(9)
            cn(r)
    for row in t.rows:                     # 行不跨页
        trPr = row._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
    head_tr = t.rows[0]._tr.get_or_add_trPr()
    head_tr.append(OxmlElement("w:tblHeader"))   # 跨页时重复表头
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def code(doc, text):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.name = "Consolas"
    r._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    p.paragraph_format.left_indent = Cm(0.6)
    p.paragraph_format.space_after = Pt(4)
    return p


def build() -> None:
    doc = Document()
    setup(doc)
    doc.styles["Normal"].paragraph_format.space_after = Pt(4)

    # ---------------- 封面 ----------------
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = t.add_run("卫戍协议 · 阵容工作台")
    r.bold = True
    r.font.size = Pt(24)
    r.font.color.rgb = ACCENT
    cn(r)

    s = doc.add_paragraph()
    s.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = s.add_run("代码结构与界面实现说明")
    r.font.size = Pt(14)
    r.font.color.rgb = DIM
    cn(r)

    m = doc.add_paragraph()
    m.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = m.add_run("版本 v0.1 · 2026-11-18")
    r.font.size = Pt(10)
    r.font.color.rgb = DIM
    cn(r)

    doc.add_paragraph()
    para(doc,
         "本文档说明「卫戍协议 · 阵容工作台」的代码组织方式与界面实现细节。"
         "项目是一个 PySide6 桌面应用：左侧导航、右侧页面栈，当前包含「阵容模拟」「开局分析」与「阵容推荐（占位）」三页；"
         "数据由独立的 Python 脚本从游戏解包镜像抓取并整理成本地 JSON。",
         size=10.5)

    # ---------------- 1 总览 ----------------
    doc.add_heading("1. 项目总览", level=1)
    para(doc, "整体分三层，互相之间只通过文件与模块接口耦合：")
    bullet(doc, "数据生产线（tools/）：从 PRTS 解包镜像拉数据，产出 data/ 下的 JSON 与图片资源。")
    bullet(doc, "数据产物（data/、assets/data/）：干员、盟约、地图矩阵、装备、头像、装备图标。")
    bullet(doc, "界面层（app/）：PySide6 应用，只读 assets/data 与 assets，不依赖外部目录。")

    para(doc, "目录结构：", bold=True, space_after=2)
    code(doc, """weishu/
├─ tools/                 数据生产线（不进 exe）
│  ├─ build_dataset.py    干员 / 盟约 / 地图元数据
│  ├─ build_grids.py      关卡矩阵 → maps/*.json
│  ├─ build_equipment.py  装备表 → equipment.json
│  ├─ build_ranges.py     攻击范围 → operators.json
│  ├─ sync_app_data.py    同步运行时数据到 assets/data
│  └─ （其余为抓头像/图标/场地图、渲染、校验脚本）
├─ data/                  数据产物 + 开发缓存（ref / preview / cache）
└─ app/                   ★ 自包含应用
   ├─ main.py             入口：主窗口 + 导航 + 页面栈
   ├─ ui_sidebar.py       左侧导航栏
   ├─ ui_simulator.py     「阵容模拟」页
   ├─ ui_analysis.py      「开局分析」页（截图 OCR）
   ├─ analysis.py         禁盟约规则 + OCR 匹配 + 记录
   ├─ ban_view.py         禁用截图图标亮/灭识别
   ├─ ocr.py              maafw OCR 封装
   ├─ ui_recommend.py     「阵容推荐」占位页
   ├─ widgets.py          全部自绘控件
   ├─ data.py             数据模型与加载
   ├─ selftest.py         无窗口自检
   └─ data/ assets/       运行时数据、头像、OCR 模型""")

    # ---------------- 2 数据层 ----------------
    doc.add_heading("2. 数据层：tools/ 各脚本职责", level=1)
    para(doc, "所有脚本都可以独立运行，产物落在 data/，再通过 sync_app_data.py 同步进 assets/data/。")
    table(doc,
          ["脚本", "作用", "产物"],
          [("build_dataset.py", "拉 activity_table / character_table / skill_table / stage_table，"
                                "生成干员表、盟约表、地图元数据", "operators.json / .csv、bonds.json、maps/*.json"),
           ("build_grids.py", "下载 30 个场地关卡 JSON，把 mapData.map（下标矩阵）翻译成字符矩阵",
            "maps/*.json 的「场地」字段"),
           ("build_equipment.py", "把研究站的装备表转成 JSON", "equipment.json（70 件，含等级/效果/精锐/转职）"),
           ("build_ranges.py", "读 character_table 的 phases[].rangeId + range_table，算出每个干员的攻击范围",
            "operators.json 的「攻击范围」"),
           ("fetch_avatars.py", "按「文件:头像 <干员名>.png」批量取 96px 缩略图", "assets/avatar/*.png（143）"),
           ("fetch_equip_icons.py", "取「文件:卫戍协议 道具 <装备名>.png」", "assets/equip/*.png（70）"),
           ("fetch_refs.py", "下载 30 张官方场地图", "data/ref/*.png"),
           ("render_maps.py", "把矩阵画成俯视图", "data/preview/*.png|svg、compare.html"),
           ("inspect_cell.py", "查任意一格的 tileKey 与属性", "终端输出"),
           ("query.py", "命令行按禁用盟约筛卡池", "终端输出"),
           ("check_reference.py", "和社区工具 bantool 的 CSV 对账", "一致性报告"),
           ("sync_app_data.py", "把运行时用的 4 类文件复制进 assets/data", "assets/data/**")],
          widths=[3.4, 8.0, 5.4])

    # ---------------- 3 应用层 ----------------
    doc.add_heading("3. 应用层：app/ 各文件职责", level=1)
    table(doc,
          ["文件", "定位", "主要内容"],
          [("main.py", "程序入口 + 主窗口", "加载字体与全局 QSS；左导航 + QStackedWidget；"
                                          "命令行参数（--shot/--demo/--page/--facing 等）"),
           ("ui_sidebar.py", "左侧导航栏", "Sidebar 控件；ITEMS 列表决定有哪些页面；"
                                        "按钮互斥、选中高亮，点击发 current_changed"),
           ("ui_simulator.py", "「阵容模拟」页", "SimulatorPage：顶栏（地图/清空/缩放/显示干员名称）、"
                                             "盟约面板、棋盘、装备面板、干员池；含 reload_field / apply_filter / "
                                             "fit_zoom / refresh / demo"),
           ("ui_recommend.py", "「阵容推荐」页（占位）", "RecommendPage：五张规划卡片，说明后续接入步骤"),
           ("ui_analysis.py / analysis.py", "「开局分析」页与规则",
            "AnalysisPage：截图 OCR、禁盟约勾选、禁用/剩余干员、Boss/特训敌人、历史记录；"
            "analysis.py 负责规则、文本匹配与 JSON 记录"),
           ("ocr.py", "OCR 封装", "maafw + PP-OCRv5，把单张截图识别成文字框；模型缺失时手动兜底"),
           ("ban_view.py", "禁用盟约识别", "按 26 个盟约图标的亮绿/灰色判断禁用项，避免 OCR 把全部名字都选中"),
           ("widgets.py", "全部自绘控件", "BoardView、OpCard、PoolWidget、EquipCard、EquipPanel、"
                                      "BondRow、BondPanel 以及 tooltip/图形辅助函数"),
           ("data.py", "数据模型与加载", "Operator / Bond / Field / Equip / Placement；Game 负责读取 JSON、"
                                     "裁剪场地、统计盟约"),
           ("selftest.py", "无窗口自检", "12 条断言：放人、拒绝非法格、换人、交换、备战区规则、"
                                     "拖拽 mime、朝向回滚"),
           ("app.spec / build.ps1", "打包", "PyInstaller onedir 配置与一键脚本")],
          widths=[3.8, 3.8, 9.2])

    # ---------------- 4 widgets ----------------
    doc.add_heading("4. widgets.py 内部结构", level=1)
    para(doc, "界面几乎所有绘制都是 QPainter 手绘，QWidget 只负责交互状态。")
    table(doc,
          ["类 / 函数", "职责", "关键实现"],
          [("BoardView", "棋盘：画格子、单位、装备槽、射程、朝向；处理拖放与右键",
            "paintEvent 分层绘制；cell_at 做坐标换算；place / move_op / equip 三个动作"),
           ("OpCard", "干员池里的一张卡", "圆形头像 + 阶数色环；已上场显示绿色 ✓ 角标；mouseMove 起 QDrag"),
           ("PoolWidget", "干员卡容器", "未筛选按阶分组、筛选后平铺成行；每行固定高度，宽度变化自动重排；"
                                     "接收「拖回池子」的 MOVE_MIME 并发出 remove_drop"),
           ("EquipCard", "装备卡", "30px 图标 + 可选名字；拖拽携带 EQ_MIME"),
           ("EquipPanel", "装备容器", "按 1–6 级分组，默认只显示图标，横向堆放自动换行"),
           ("BondRow / BondPanel", "盟约行与面板", "按在场人数显隐；达到激活人数整行变绿；空场只显示一行小字"),
           ("circle_pixmap / equip_pixmap", "图形辅助", "把头像裁成圆、生成装备占位图标"),
           ("rotate_cells", "射程旋转", "把基准朝向（右）的偏移按 90° 旋到当前朝向")],
          widths=[4.0, 5.8, 7.0])

    doc.add_page_break()

    # ---------------- 5 实现要点 ----------------
    doc.add_heading("5. 界面实现要点", level=1)

    doc.add_heading("5.1 布局骨架", level=2)
    code(doc, """MainWindow(QMainWindow)
└─ Root(QWidget)
   └─ QHBoxLayout
      ├─ Sidebar(176px)                 左侧导航
      └─ QStackedWidget
         ├─ SimulatorPage             「阵容模拟」
         │  └─ QVBoxLayout
         │     ├─ 顶栏 QHBoxLayout     地图 / 清空 / 缩放 / 显示干员名称 / 统计
         │     ├─ 主体 QHBoxLayout     盟约(232) | 棋盘(QScrollArea) | 装备(280, 带滚动)
         │     └─ 干员池 QFrame         筛选栏 + 固定 214px 的滚动区
         ├─ AnalysisPage              「开局分析」
         │  ├─ 左：截图预览 + OCR 原文
         │  └─ 右：禁盟约 / 禁用与剩余干员 / BOSS+特训 / 历史
         └─ RecommendPage             「阵容推荐」（占位）""")

    doc.add_heading("5.2 棋盘绘制流程", level=2)
    for i, s in enumerate([
        "铺底色，按「场地.view」逐格画圆角矩形，颜色取自每张图的 legend（字符 → 名称/颜色/可部署/高度）；",
        "红门/蓝门叠一个「红 / 蓝」字；",
        "若悬停或选中了某个干员，先画它的射程斜线（按当前朝向旋转后的格子）；",
        "画悬停高亮框；",
        "画所有干员：圆形头像 + 阶数色环 + 朝向小三角 + 名字（可选）+ 底部两个装备槽；",
        "画备战区：一排虚线槽位 + 放入的干员头像；",
        "若处于选向模式，最后叠白色菱形 + 四向箭头 + 左上角「× 取消部署」。",
    ], 1):
        para(doc, f"{i}. {s}", space_after=2)

    doc.add_heading("5.3 坐标系与场地裁剪", level=2)
    bullet(doc, "场地原始矩阵是 13×21 级别的，含大片外围障碍；Game 加载时按「可部署格 + 最近的一列红门」"
                "裁出 view，并记录 row0/col0 偏移。")
    bullet(doc, "placements 一律用**绝对坐标**（矩阵里的行列），只在绘制与命中测试时减去偏移，"
                "这样换场地/重裁切不会打乱已放单位。")
    bullet(doc, "cell_at() 负责「鼠标坐标 → 绝对行列」，同时兼容备战区的槽位命中。")

    doc.add_heading("5.4 拖放协议", level=2)
    table(doc,
          ["MIME", "来源 → 目标", "载荷", "含义"],
          [("x-weishu-op", "干员池 → 棋盘/备战区", "charId", "上阵或放入备战区"),
           ("x-weishu-eq", "装备面板 → 场上干员", "装备名", "穿戴（每人 2 格）"),
           ("x-weishu-move", "棋盘 → 棋盘/备战区", "board,r,c", "换位 / 交换 / 下场"),
           ("x-weishu-bench", "备战区 → 棋盘/备战区", "bench,slot", "备战区内部调整或上场")],
          widths=[3.6, 5.4, 3.2, 4.6])
    para(doc, "注意：QMimeData.setData 的第二个参数必须是 bytes，传 str 会直接抛 TypeError，"
              "导致 QDrag 根本创建不出来（表现为「拖不动」）。", size=9.5, color=DIM)

    doc.add_heading("5.5 朝向选择状态机", level=2)
    bullet(doc, "放置或拖动后进入 _facing 状态，记录 (r,c)、当前方向、以及 undo 回调；")
    bullet(doc, "mouseMove 时用「鼠标相对格心的主轴向」更新方向并重绘菱形；")
    bullet(doc, "左键点确认（写入 pl.dir），点左上角取消按钮 / 右键 / Esc 则执行 undo："
                "新放的移除、移动的回原位、交换的换回；")
    bullet(doc, "备战区不进入该状态。")

    doc.add_heading("5.6 射程计算", level=2)
    para(doc, "每个干员的「攻击范围」是构建时算好写进 operators.json 的偏移列表（相对自身、朝向为右）。"
              "渲染时按当前朝向做 90° 整数次旋转：")
    code(doc, """k = {"right":0, "down":1, "left":2, "up":3}[dir]
for _ in range(k):
    dr, dc = dc, -dr        # 顺时针 90°""")

    doc.add_heading("5.7 盟约计数", level=2)
    para(doc, "Game.bond_counts(placements, bench)：场上干员的所有盟约都计入；"
              "备战区只计「奇迹 / 远见 / 投资人」三条（游戏里整备区也生效的那三个）。"
              "面板只显示计数 > 0 的行，达到激活人数（主 3 / 副 2 / 调和·独行 1）时整行变绿。")

    doc.add_heading("5.8 自适应与重排", level=2)
    bullet(doc, "棋盘：窗口尺寸变化时 fit_zoom 立即算一次、120ms 后再算一次（等布局稳定），"
                "格子边长 = min(可用宽/列数, 可用高/(行数+1.7), 96)。")
    bullet(doc, "干员池 / 装备栏：宽度变化时按「每行能放几个」重建行容器（QHBoxLayout），"
                "每行固定高度，避免 QGridLayout 把行距撑开。")

    doc.add_page_break()

    # ---------------- 6 数据流 ----------------
    doc.add_heading("6. 一次拖拽的完整数据流", level=1)
    for i, s in enumerate([
        "OpCard.mouseMoveEvent → 组装 QMimeData(x-weishu-op, charId) → QDrag.exec",
        "BoardView.dropEvent → hit() 定位格子 → place() 校验（可部署 / 高度 / 重名）",
        "place() 写入 placements[(r,c)] 并 emit changed",
        "SimulatorPage.refresh → bond_counts → BondPanel 显隐变绿 + PoolWidget.set_placed + 顶部统计",
        "dropEvent 接着 _enter_facing → 用户滑动鼠标 → 确认写 dir / 取消执行 undo",
    ], 1):
        para(doc, f"{i}. {s}", space_after=2)

    # ---------------- 7 运行与打包 ----------------
    doc.add_heading("7. 运行与打包", level=1)
    code(doc, """# 开发运行
cd StrongholdAssistant
.\\.venv\\Scripts\\python main.py

# 自检（不需要显示器）
.\\.venv\\Scripts\\python selftest.py

# 打包（onedir，产物在 dist\\卫戍模拟器）
.\\build.ps1""")
    para(doc, "打包结果约 65 MB；数据只带运行时需要的 4 类 JSON 和头像/装备图标，"
              "cache / ref / preview 这些开发产物不会进包。", size=9.5, color=DIM)

    # ---------------- 8 后续 ----------------
    doc.add_heading("8. 后续：阵容推荐页的技术路线", level=1)
    para(doc, "推荐页已留出入口（左侧导航第二项），建议按四层实现：")
    table(doc,
          ["层", "做什么", "用到的技术"],
          [("规则召回", "按禁用盟约过滤卡池、按阶数分层、按特质类型加权，产出候选干员表",
            "纯 Python 计算，复用现有 JSON"),
           ("LLM 生成", "把候选表 + 盟约效果 + 站位规则作为上下文，输出结构化 JSON 阵容",
            "函数调用 / 结构化输出（JSON Schema）、少样本示例"),
           ("校验回喂", "用 BoardView 的规则试放，失败把错误信息回喂模型重试",
            "工具调用 + 反思循环（ReAct / self-correction）"),
           ("知识增强", "检索攻略文本补充「谁配谁」的经验", "RAG：切块 + 向量检索或 BM25")],
          widths=[3.0, 8.6, 5.2])
    para(doc, "其中「校验回喂」是关键：模型很容易给出摆不下的阵容（高台/近战限制、格子冲突），"
              "把本项目的 place() 规则包成工具函数交给模型调用，就能把错误挡在展示之前。", size=9.5)

    # ---------------- 9 附录 ----------------
    doc.add_heading("9. 附录：踩过的坑", level=1)
    for s in [
        "QSS 不生效：页面级样式表要给到具体控件或对象名；不确定时直接给控件设 styleSheet。",
        "PySide6 在无显示器环境找不到字体：启动时手动 addApplicationFont(msyh.ttc)。",
        "QMimeData.setData 必须是 bytes，str 会抛 TypeError 并让拖拽完全失效。",
        "QGridLayout 会按行拉伸，卡片间距异常；改成「每行一个 QHBoxLayout + 固定行高」。",
        "Windows 文件锁：operators.csv 被 Excel 打开时写入失败，脚本会降级写 .new 文件。",
        "打包后 --shot 截图模式退出码偶发 0xC0000005（Qt offscreen 卸载），正常开关窗口是干净的。",
    ]:
        bullet(doc, s, size=10)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    doc.save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    build()
