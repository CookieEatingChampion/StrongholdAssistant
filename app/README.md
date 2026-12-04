# StrongholdAssistant

自包含的 PySide6 应用：只读本目录的 `data/`（运行时 json）和 `assets/`（头像 / 装备图标 / 场地1 截图 / OCR 模型），
不依赖外层 `tools/` 或 `data/`。完整地图固定使用各战场的场地 1。
「开局分析」页把横向截图等比缩放至 720 像素高。MaaFramework + PP-OCRv5 在局部区域定位
「核心盟约」「附加盟约」「敌方领袖」，再按 `data/opening_ocr.json` 的偏移读取名称与特训。
盟约名称按游戏词库校验，禁用状态由图标亮灭决定。识别不全时会提高名称行的对比度再试一次。

在「设置」选择快捷截图设备，默认使用 MuMu。MuMu 和雷电模拟器需要开启 ADB 本地连接。
设置页的「截图测试」会直接预览当前安卓画面，连接或截图失败的原因会显示在按钮后。
开局分析时先在游戏里展开本局禁用盟约列表，再点击「开局分析 → 快捷截图」。
使用 PC 客户端时，若后台截图不可用，点击截图后切回游戏窗口。也可以选择或拖入截图文件。
识别到有效的禁用名单后，阵容模拟会标记并限制本局禁用的干员；可信的地图匹配会同步到完整地图。
在开局分析用「清空勾选」可解除当前的禁用限制。

「阵容模拟」顶栏的「隐藏禁用」会折叠干员池里的禁用卡片。「高亮干员」会用 Maa OCR 读取
商店卡片的名称，把当前模式的上阵、备战干员和偏好干员作为目标。打开开关后把游戏切到前台，
匹配的干员会在游戏窗口上显示黄框，鼠标操作可以穿过悬浮层。关闭开关即可停止。
资金不足时变暗的干员卡仍会参与识别，装备和已购买的空槽会跳过。

最小化工作台默认会隐藏到系统托盘，点托盘图标恢复窗口。托盘右键菜单可打开设置、
重启或退出，窗口右上角关闭也会正常退出。截图设备和托盘选项保存在
`%LOCALAPPDATA%\WeishuSimulator\settings.ini`。

## 盟约筛选与偏好干员

「阵容模拟」默认打开完整地图。点击标题旁的「简易模式」可在两行五列的通用棋盘上摆阵，
只统计盟约激活，跳过回合叠层估算。两个模式各自保留当前布阵，切换后可以继续编辑。

- 在「阵容模拟」双击左侧已出现的盟约，下方干员池按该盟约筛选。主、副盟约可同时生效，双击同一盟约或点击对应分类的「重置」即可清除这一类筛选。
- 在「阵容模拟」干员池或「开局分析」第 ③ 节点击「管理偏好」，搜索干员名或盟约，勾选或取消表格中的「偏好干员」并保存。「仅看偏好」可快速查看和取消已有偏好。
- 干员赛季资料从 `data/operators.json` 加载。Windows 偏好保存在 `%LOCALAPPDATA%\WeishuSimulator\preferences.json`，按 `charId` 保存，同一电脑上的源码版与 EXE 共用。

## 一、重建环境

### 推荐：uv（自动装 Python + 锁依赖）

```bash
cd weishu/app
uv sync --python 3.13        # 生成 app/.venv 和 uv.lock
uv run python main.py
```

直接在 IDE 终端执行 `python main.py` 时，入口也会自动转到本目录的
`.venv/Scripts/python.exe`，避免终端仍使用缺少 maafw 的系统 Python。

### 或者：venv + pip

```powershell
cd weishu\app
python -m venv .venv
.\.venv\Scripts\python -m pip install -U pip
.\.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.\.venv\Scripts\python main.py
```

> 打包时用同一个 venv 里的 PyInstaller，别用系统里装的那份。

## 二、日常命令

```powershell
# 跑起来
.\.venv\Scripts\python main.py

# 自检（不需要显示器）
.\.venv\Scripts\python -m tests.selftest
.\.venv\Scripts\python -m tests.test_stacking
.\.venv\Scripts\python -m tests.test_analysis
.\.venv\Scripts\python -m tests.test_quick_capture
.\.venv\Scripts\python -m tests.test_workbench_settings
.\.venv\Scripts\python -m tests.test_preferences
.\.venv\Scripts\python -m tests.test_recommend
.\.venv\Scripts\python -m tests.test_video_research

# 无头截图，自查布局（默认存到 debug/pic/shot.png）
.\.venv\Scripts\python main.py --shot --demo
.\.venv\Scripts\python main.py --shot debug/pic/shot_names.png --demo --names

# 只测 OCR（不开窗口，结果写 JSON）
.\.venv\Scripts\python main.py --ocr-test debug/pic/test_ban.png debug/pic/ocr.json
# 只测禁用盟约图标判定
.\.venv\Scripts\python main.py --ban-test debug\screenshot\ban_view.jpg debug/pic/ban.json

# 打包
.\build.ps1
# 等价于 .\.venv\Scripts\python -m PyInstaller --noconfirm --clean app.spec
# 产物：app\dist\StrongholdAssistant\StrongholdAssistant.exe（整个文件夹一起分发）；成功后清理 build/
```

## 三、目录

```text
app/
├─ main.py           启动、解释器选择、截图和识别诊断参数
├─ weishu_app/
│  ├─ presentation/ 窗口、导航、阵容模拟、开局分析、阵容推荐
│  │  └─ widgets/   棋盘、干员池、装备栏、盟约栏、地图预览
│  ├─ application/  开局文本匹配与记录组装、阵容筛选与排序
│  ├─ domain/       干员、盟约、棋盘、装备模型；禁用和叠层规则
│  └─ infrastructure/  赛季 JSON、SQLite、历史记录、OCR 和图标识别
├─ tests/           棋盘交互、叠层、开局识别、推荐、采集入库回归
├─ data/             运行时数据：operators / bonds / equipment / maps / analysis
├─ assets/avatar/    干员头像
├─ assets/equip/     70 件装备图标
├─ assets/ref/       10 张场地1 截图（「查看游戏内地图」悬浮预览）
├─ assets/ocr/       PP-OCRv5 模型（det.onnx / rec.onnx / keys.txt）
├─ debug/pic/        测试截图输出目录
├─ debug/log/        tools/logger.py 写出的日志
├─ app.spec          PyInstaller 配置（onedir + 瘦身）
├─ build.ps1         一键打包
├─ pyproject.toml    uv 项目配置
└─ requirements.txt  pip 依赖（PySide6 + maafw）
```

界面负责显示和交互，应用层负责匹配与排序，领域层可以脱离 Qt、OCR 和数据库计算，
基础设施层负责文件与引擎。比如推荐页调用应用层，应用层从阵容库读取候选，
再用领域层的禁用规则筛选。改叠层规则去 `domain/stacking.py`，导入新赛季数据继续走
`tools/`，阵容和历史记录的位置与发布版的资源路径由基础设施层管理。

## 四、数据从哪来

`data/` 里的文件由上级目录的 `tools/` 生成：

```bash
python tools/build_dataset.py     # 干员 + 盟约
python tools/build_grids.py       # 场地矩阵
python tools/build_equipment.py   # 装备
python tools/fetch_refs.py        # 场地图截图 -> data/ref
python tools/build_analysis_data.py  # Boss + 特训敌人 -> data/analysis.json
python tools/fetch_ocr_model.py   # PP-OCRv5 模型 -> app/assets/ocr
python tools/sync_app_data.py     # 同步到 app/data + app/assets/ref（只带场地1）
```

改完数据记得跑 `sync_app_data.py`，否则 exe 里还是旧数据。

跨电脑使用请发送 `app/dist/StrongholdAssistant-Windows.zip`，在目标电脑完整解压，
再运行其中 `StrongholdAssistant/StrongholdAssistant.exe`。PyInstaller 已把 Python 运行库和依赖
放在 exe 旁的 `_internal` 中；单独复制 exe 会出现缺少运行环境或模块的错误。
脚本日志由 `tools/logger.py` 的 `Logger` 同时写到 `app/debug/log/<name>.log`。

## 视频阵容采集与推荐

视频搜索与提取在 `tools/video_research.py` 中独立运行，推荐页读取本地
`data/recommendations.sqlite`，并使用开局分析页当前的禁用盟约筛选。

```powershell
cd weishu
.\app\.venv\Scripts\python -m pip install -r requirements-tools.txt
# 在 weishu/.env 写入 TAVILY_API_KEY=...；本地视频提取无需模型 API Key
# 先安装并启动 Ollama，再下载视觉模型：ollama pull qwen3-vl:4b-instruct
.\app\.venv\Scripts\python tools\video_research.py discover
.\app\.venv\Scripts\python tools\video_research.py discover-bili --limit 20
.\app\.venv\Scripts\python tools\video_research.py queue --limit 30
.\app\.venv\Scripts\python tools\video_research.py register "指定的 B 站视频 URL"
.\app\.venv\Scripts\python tools\video_research.py enrich
.\app\.venv\Scripts\python tools\video_research.py note "视频 URL" --time 70 --source speech --kind strategy --text "带时间点的策略摘记"
.\app\.venv\Scripts\python tools\video_research.py notes "视频 URL"
.\app\.venv\Scripts\python tools\video_research.py list
.\app\.venv\Scripts\python tools\video_research.py ingest "视频 URL"
# 模型无法读清名单时，核对视频后可人工补录（参数可重复写）：
.\app\.venv\Scripts\python tools\video_research.py add "视频 URL" --title "阵容名" --operator "干员名" --core "干员名" --evidence "120:frame:画面显示上场名单"
# 结构化阵容：各参数均可重复；前置盟约缺省时沿用 --bond
.\app\.venv\Scripts\python tools\video_research.py add "视频 URL" --title "阵容名" --operator "干员名" --required-bond "不可禁用盟约" --stacking-bond "叠层盟约" --stacker "核心叠层干员" --finisher "终端干员" --evidence "120:frame:画面显示阵容"
.\app\.venv\Scripts\python tools\video_research.py show 1
.\app\.venv\Scripts\python tools\video_research.py batch --search --limit 5
# DLC 发布后处理分界之后发布的新视频
.\app\.venv\Scripts\python tools\video_research.py batch --search --since "2026-11-30T16:00:00+08:00" --limit 10
.\app\.venv\Scripts\python tools\video_research.py rate 1 --reviewer "玩家标识" --score 4
.\app\.venv\Scripts\python tools\video_research.py publish
```

`ingest` 优先读取视频字幕；没有字幕则用 faster-whisper 的 small 模型在 CPU
本地转写。明确口述的最终阵容直接按时间点提取，其余视频交给 Ollama，
字幕和语音不足时才下载画面、抽取关键帧。
首次使用会下载约 3.3 GB 的视觉模型及语音模型；模型下载后无需付费 API。
可在 `.env` 设置 `WEISHU_OLLAMA_MODEL`、`WEISHU_OLLAMA_URL` 和
`WEISHU_WHISPER_MODEL`。默认 Ollama 地址为 `http://127.0.0.1:11434`。
若旧显卡的 CUDA 驱动无法运行模型，可在 `.env` 设置
`WEISHU_OLLAMA_NUM_GPU=0`，让 Ollama 用 CPU 推理。
对已有字幕/转写/关键帧，可传 `--transcript 文件.vtt`、`--transcript 片段.json`
和 `--frames 图片目录`。JSON 片段格式为 `[{"time": 12.3, "text": "..."}]`。
成员、盟约和时间点通过校验后直接入库，无需审批。补录也可以直接入库。
公开评论作为辅助证据保留原链接。名单不完整的内容作为攻略参考。
`ingest` 会复用已保存的转写；需要重新下载并提取时加 `--force`。
`discover` 会保存搜索来源并补全作者、播放和公开粉丝数；`enrich` 补全旧来源。
`discover-bili` 使用 yt-dlp 的 B 站搜索入口批量收集链接，只保存元数据，
不下载视频；若 B 站搜索返回 412，可继续使用 `discover` 的 Tavily 搜索。
`queue` 按标题中的“一图流”、阵容说明和作者热度排列待核查视频。
这些数据用于安排采集顺序，推荐以完整名单、证据及本局禁用条件为准。
阵容库分别保存不可禁用的前置盟约、主要叠层盟约、核心叠层干员、
最终终端干员、成员、目标盟约和视频证据。旧阵容的前置盟约从目标盟约迁移；
未经核实的叠层与终端字段保持空值。前置条件和核心成员会直接参与禁用筛选。
推荐卡片用头像展示分工，并保存画面预览、视频跳转时间点和来源说明。
北京时间 2026 年 11 月 30 日 16:00 前的资料标记为「DLC 前仅供参考」，
旧视频在 DLC 后重新处理仍保留标记。
打包版可按玩家标识对已入库阵容评 1～5 分，同一标识再次评分会更新记录；
排序使用收缩后的评分，少量高分不会压过充分验证的阵容。
`note` 把没有固定阵容的攻略结论及时间点留在本地，后续可用 `notes` 查阅。
`.env` 不进包，`publish` 同步 SQLite 到 `dist` 前会合并打包版的本机玩家评分，
后续更新候选库不必重新打包。不同电脑的评分目前不会自动汇总。

## 五、OCR / 禁用盟约识别（开局分析页）

- 选择或拖入截图后自动识别禁用盟约、Boss 和特训。同一张图复用一次 OCR，顶部按钮可单独重试。
- 禁用盟约：展开三排盟约图标再截图。`ban_view.py` 将 OCR 读到的名称和图标位置对应，
  再由亮绿（可用）和灰色（禁用）判断状态。匹配不可靠时保留当前勾选。
- 投资人、协防干员、绝技、调和不属于可禁用副盟约，分析页不提供勾选。
  调和干员在场时，已有主盟约的激活人数各加 1；该加成为唯一效果，不随调和干员数量重复。
- 分析结果只展示被禁用盟约下仍可用的干员；5 个禁用副盟约各占一行，禁用主盟约合并一行，默认六行直接显示。行内按等阶从高到低显示头像，可切换显示干员所属盟约。
- Boss / 特训敌人：`ocr.py` 调 maafw + PP-OCRv5 识别右侧面板文字；只写“特训敌人·持续”这种分组名也能选中分组。
- 依赖：`pip install maafw`（已写进 requirements.txt）。
- 模型：`python tools/fetch_ocr_model.py`，放到 `app/assets/ocr/`；打包会一起带上。
- 没有模型 / 没装 maafw 时，可以手动勾选盟约、Boss 和特训分组。

## 阵容模拟：装备盟约与单回合叠层

变形同构体与一件带 `grantAlliance` 映射的装备同时佩戴时，携带者获得该装备
对应的盟约；若本身已有该盟约，则不重复计算。右键场上或备战区干员可切换精锐，
当前副本会使用其精锐特质。左侧显示准备阶段开始、结束及战斗中的单回合
叠层上限，鼠标悬停可看各干员贡献。

“自身及身前一格干员”的固定叠层效果会按场上坐标和朝向计算。
同一特质同时写有休整期开始与结束时，两次触发分别计入同一回合。
“身后一格”同样按朝向定位；周围八格的叠层上限加成按相邻八格处理。
位置判定以棋盘格坐标为准，叠层明细会显示实际命中的干员与坐标。
薇薇安娜按共享盟约增加其他干员的战斗上限，凛御银灰和 Mon3tr
提供百分比上限增益。凛御银灰的效果覆盖符合条件的自身及身前一格。
华法琳为身前干员添加叠层特质，同一目标上的同数值
特质只生效一次，普通与精锐的特质可各生效一次；阿米娅按该干员
每次叠层额外加算。上限先加算固定值，再合并百分比乘算，最后加入
不受上限影响的额外层数。悬停叠层结果可查看逐项算式。

旅骨根据各受益干员的预计售出价计算；右键干员可手动设置，未填写时跳过该对象。
棘刺使用全场的预计售出价总和；缺少售价且已知总和未达上限时暂不估算。
镜匠按数据中指定的副盟约分别叠层，精锐时在备战区也生效。
获得、售出和刷新时单独触发的效果不计入；同一特质中的战斗及准备阶段效果仍计算。
“每获得过干员”“每刷新”“每消耗”等条件有明确上限时按可达到上限估算；
没有上限且未输入触发次数时跳过。计算不处理复杂触发先后顺序。

## 六、不入库的东西

`.venv/`、`dist/`、`build/`、`__pycache__/`、`shot*.png`（见 `.gitignore`）。
