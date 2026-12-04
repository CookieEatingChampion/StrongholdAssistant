# 卫戍协议·规程 —— 基础数据（干员 / 盟约 / 地图 / 二维场地）

**结论：都能拿到，不用爬网页。** 官方把模式数据和关卡一起以 JSON 下发，PRTS 的 AKAS 镜像做了公开、免登录、可直接 GET 的目录。
干员名单、主副盟约、携带技能、特质、地图元数据、**每张地图的格子矩阵**（含红门蓝门、障碍、特殊地块）全部是结构化字段。

当前结果（2026-12-02 重新拉取，数据源 Last-Modified 2026-12-02，对应 V3_1_1）：

- **144 名干员**（V3_1 的 143 人基础上 +镜匠/截云/诗怀雅，−矩/乌有）
- **26 个盟约** = 10 主盟约 + 16 副盟约（「绝技」本期 0 人）
- **12 张地图 × 3 个场地 = 36 张格子矩阵**；其中 m07「卡西米尔图」、m08「水图」在关卡资源里已下发，
  但 `stageDatasDict` / `stage_table` 未登记，标记为 `"启用": false`（用 `tools/build_extra_maps.py` 生成）
- 已启用的仍是 **10 张 × 3 场地 = 30 张**，PNG/SVG 俯视图已生成

## 一、数据来自哪

| 源 | 地址 | 能拿到什么 |
| --- | --- | --- |
| **PRTS 解包镜像** | `https://torappu.prts.wiki/gamedata/latest/excel/activity_table.json` | `activity.AUTOCHESS.act3autochess.V3_1`：盟约、卡池+默认技能、特质、地图元数据、模式表 |
| 同上 | `.../excel/character_table.json`、`skill_table.json`、`stage_table.json` | 干员名/职业/技能；技能中文名；关卡元数据 |
| 同上 | `.../excel/enemy_handbook_table.json` | 敌人 / Boss 的中文名（开局分析页用） |
| **AKAS 关卡目录** | `https://torappu.prts.wiki/gamedata/latest/levels/activities/act3autochess/` | `level_act3autochess_m01/level_act3autochess_m01_sub_01.json` 等：**`mapData.map` 格子矩阵 + `mapData.tiles` 地块定义 + 红蓝门 + 波次** |
| 目录检索 API | `https://torappu.prts.wiki/api/v1/files?path=<关键词>&prefix=gamedata/latest/&limit=100` | 按名字搜文件（AKAS 前端用的就是它），用来定位关卡文件 |
| **PRTS Wiki API** | `api.php?action=parse&prop=wikitext&page=…` | 盟约数值版效果（`+(23+0.9×层数)%`）、地图说明/装置/场地图 |
| 社区工具（校验） | `https://github.com/cccgshovel/Arknights_weishu_bantool` | 143 人 CSV，交叉验证 |
| OCR 模型 | `https://github.com/MaaXYZ/MaaCommonAssets/tree/main/OCR/ppocr_v5/zh_cn` | PP-OCRv5 中文 det/rec/keys（开局分析页用） |

两个坑：`curl` 直连两个域名都 403（TLS 指纹），Python `urllib` 带完整浏览器头即可；`torappu.prts.wiki` 的目录列表要走 `/api/v1/files`，不是静态目录页。

## 二、目录与产物

```
weishu/
├─ tools/                      数据生产线（不进 exe）
│  ├─ build_dataset.py         干员表 + 盟约 + 地图元数据
│  ├─ build_grids.py           30 个场地关卡 JSON → 二维矩阵
│  ├─ build_equipment.py       装备表 → equipment.json
│  ├─ fetch_avatars.py         143 张头像 → app/assets/avatar/
│  ├─ fetch_refs.py            30 张官方场地图 → data/ref/（场地1 再同步进 app）
│  ├─ fetch_equip_icons.py     70 件装备图标 → app/assets/equip/
│  ├─ build_ranges.py          攻击范围 → operators.json
│  ├─ build_analysis_data.py   Boss / 特训敌人 → analysis.json
│  ├─ fetch_ocr_model.py       PP-OCRv5 中文模型 → app/assets/ocr/
│  ├─ render_maps.py           PNG/SVG/对照页 → data/preview/
│  ├─ sync_app_data.py         data/ 的运行时文件 → app/data/，场地1 截图 → app/assets/ref/
│  ├─ logger.py                工具脚本共用 Logger（控制台 + debug/log 文件）
│  ├─ sync_map_names.py        地图名以 index.json 为准，同步到各图 JSON
│  ├─ build_extra_maps.py      解析未启用的 m07 卡西米尔图 / m08 水图（启用:false）
│  ├─ video_research.py         B 站视频 → 字幕/帧 → 本地模型 → 阵容库（含 query --bond）
│  ├─ check_reference.py       与社区 CSV 对账
│  ├─ query.py                 命令行查卡池
│  └─ inspect_cell.py          查某格的真实 tileKey
│
├─ data/                       数据产物 + 开发缓存（不进 exe）
│  ├─ operators.csv / .json    143 名干员（含「盟约效果」悬停列）
│  ├─ bonds.json               26 个盟约：类别/激活人数/数值效果/成员
│  ├─ equipment.json           70 件装备（等级/价格/效果/精锐/转职）
│  ├─ analysis.json            Boss 名 + 战术特训敌人分组
│  ├─ maps/                    10 张地图，含 3 个场地的矩阵
│  ├─ ref/                     30 张官方场地图（核对用）
│  ├─ preview/                 俯视图、拼图、compare.html
│  └─ cache/                   原始解包 + 关卡 JSON + wiki 原文
│
├─ app/                        ★ 自包含的模拟器：整个目录拷走就能跑/打包
│  ├─ main.py                  桌面入口和诊断命令
│  ├─ weishu_app/
│  │  ├─ presentation/         窗口、页面和控件
│  │  ├─ application/          开局分析与阵容推荐
│  │  ├─ domain/               游戏模型、禁用规则和叠层规则
│  │  └─ infrastructure/       JSON、SQLite、资源路径和 OCR
│  ├─ tests/                   交互、识别与业务回归测试
│  ├─ data/                    运行时数据（operators/bonds/equipment/maps/analysis）
│  ├─ assets/avatar/           干员头像
│  ├─ assets/equip/            70 件装备图标
│  ├─ assets/ref/              10 张场地1 截图（6.6 MB，悬浮预览用）
│  ├─ assets/ocr/              PP-OCRv5 det/rec/keys（20.4 MB）
│  ├─ app.spec  build.ps1      打包配置与脚本
│  └─ dist/                    打包产物（app/dist/StrongholdAssistant/）
│
└─ pyproject.toml  requirements.txt
```

**职责划分**：`tools/` + `data/` 只是数据生产线，跑完就与程序无关；`app/` 只读自己目录下的
`data/` 和 `assets/`，所以**打包在 `app/` 里做**，外面的脚本一个都不会进包。

### 地图 JSON 里的「场地」

```json
"场地": [{
  "场地": 1, "行": 7, "列": 20,
  "矩阵": ["####################",
           "###f.....oR#Roooooo#",
           "…"],
  "图例键": ["#", ".", "B", "R", "f", "h", "o"],
  "统计": {"禁地 / 障碍": 65, "可部署地面": 8, "红门（敌方出生点）": 4, "蓝门（防守目标）": 1, "…": 0},
  "红门": [[1, 9], [1, 11], [4, 9], [4, 11]],
  "蓝门": [[4, 2]],
  "可部署格数": 11,
  "特殊地块": [{"行": 2, "列": 5, "地块": "泥沼", "tileKey": "tile_mire", "参数": null}],
  "地图装置": [{"名称": "阻隔工事", "…": null}]
}]
```

矩阵一格一个字符，**判定完全由属性驱动**（`buildableType` 决定能否部署，`heightType` 决定地面/高台），
不是按 `tileKey` 硬编码：

| 字符 | 含义 | 颜色 | 判定条件 |
| --- | --- | --- | --- |
| `R` | 红门（敌方出生点） | 红 | `tileKey == tile_start` |
| `B` | 蓝门（防守目标） | 深蓝 | `tileKey == tile_end` |
| `.` | 可部署地面 | 浅蓝 | `buildableType != NONE` 且 LOWLAND |
| `^` | 可部署高台 | 橙 | `buildableType != NONE` 且 HIGHLAND |
| `f` | 围栏（可部署·地面，斜纹） | 蓝 + 斜纹 | `tile_fence_bound`，LOWLAND |
| `F` | 围栏（可部署·高台，斜纹） | 橙 + 斜纹 | `tile_fence_bound`，HIGHLAND |
| `*` | 特殊地块（泥沼/感染/加速/草地） | 青绿 | `tile_mire` 等，可部署 |
| `o` | 地面（不可部署，多为整备区） | 近白 | `buildableType == NONE` 且 LOWLAND |
| `#` | 障碍（不可部署高台） | 近黑 | `buildableType == NONE` 且 HIGHLAND |
| `i` / `u` | 传送入口 / 出口 | 紫 | `tile_telin` / `tile_telout` |
| `h` / `g` | 手牌区 / 背包区 | 暖黄 | `tile_achand` / `tile_acbag` |
| ` ` | 空（不属于场地） | 背景 | `tile_acempty` |

配色原则：**蓝=可部署地面、橙=可部署高台、近白=不可部署地面、近黑=障碍**，围栏用同色系加斜纹，
门用高饱和红/蓝——这样「能不能放、放哪种」一眼能分开，不必逐个看颜色。

场地尺寸固定三套：**场地1 = 7×20、场地2 = 6×21、场地3 = 13×21**。场地3 明显左右镜像（两端各一个蓝门），
偏双人/联防布局；具体哪套出现在哪个模式，以游戏内随机结果为准。

> 注意：`地图装置`（如战场06 的「沼泽控制」）是**场地级**机制，和矩阵里的 `*`（泥沼格）是配套的——
> 战场06 的三个场地里正好各有一片 `tile_mire`，可以互相印证。

## 三、矩阵是怎么解出来的

关卡 JSON 的结构（`level_act3autochess_m01_sub_01.json`）：

```
mapData.map    [[3,3,3,…],[3,4,5,…]]      ← 每格是下标，不是地块类型
mapData.tiles  [{"tileKey":"tile_forbidden","heightType":"HIGHLAND",
                 "buildableType":"NONE","passableMask":"FLY_ONLY", …}, …]
```

所以取 `tiles[map[r][c]].tileKey` 就得到语义；再按 `heightType / buildableType / passableMask`
区分「可部署地面 / 高台 / 禁地」。红蓝门不是单独字段，而是 `tile_start` / `tile_end` 两种地块。

## 四、怎么跑

全部在项目根的 `tools/` 下跑：

```bash
python tools/build_dataset.py     # 干员表 + 盟约 + 地图元数据（约 25MB，首次）
python tools/build_equipment.py   # 70 件装备 -> data/equipment.json
python tools/build_grids.py       # 30 个场地关卡 JSON -> 二维矩阵写回 maps/*.json
python tools/fetch_avatars.py     # 143 张头像 -> app/assets/avatar/
python tools/fetch_refs.py        # 30 张官方场地图 -> data/ref/（对照用）
python tools/build_analysis_data.py  # Boss + 特训敌人 -> data/analysis.json
python tools/fetch_ocr_model.py   # PP-OCRv5 中文模型 -> app/assets/ocr/
python tools/render_maps.py       # PNG + SVG + compare.html
python tools/render_maps.py --contact 3   # 10 张「场地3」拼一张
python tools/sync_app_data.py     # ★ 同步 app/data + app/assets/ref（只带场地1）
python tools/inspect_cell.py m03 1 2 5    # 查某格的真实 tileKey 与属性
python tools/check_reference.py   # 与社区工具对账：143/143 一致
python tools/query.py --name 锏 --cov
```

只依赖标准库 + Pillow（`render_maps.py` 用；不装 Pillow 也能跑前三个）。

### 工具日志（`tools/logger.py`）

`tools/` 里的脚本统一用 `Logger`，同时写控制台和 `app/debug/log/<name>.log`：

```python
from logger import Logger

log = Logger("build_dataset")
log.step("开始构建")
log.info("载入 143 名干员")
log.warning("技能缺失 2 条")
log.error("关卡文件下载失败")
```

级别 `DEBUG / INFO / WARN / ERROR`，构造函数可传 `level`、`log_dir`、`console`；
Windows GBK 控制台下也不会因为 ✓ 之类字符而中断。

> Windows 文件锁：如果 `operators.csv` 正被 Excel 打开，脚本不会中断，会写到 `operators.new.csv`
> 并打印提示；关掉 Excel 后把 `.new` 改名覆盖即可（`check_reference.py` 会自动改用 `.new`）。

### 怎么核对矩阵对不对

1. 打开 `data/preview/compare.html`：左官方截图、右矩阵，逐张对。
2. 发现可疑格子，用坐标查真值：
   ```bash
   python tools/inspect_cell.py m03 1 2 5
   # -> tile_fence_bound / LOWLAND / buildableType=ALL / passableMask=FLY_ONLY
   ```
   判定规则写在 `build_grids.classify()`，改一行就能全量重算。

## 五、前端怎么用（悬停/交互）

SVG 每格是一个带 `data-*` 的 `<rect>`，原生 `<title>` 就能出 tooltip：

```html
<rect data-row="1" data-col="9" data-code="R" data-kind="红门（敌方出生点）"
      data-cat="门" data-deployable="0" …>
  <title>红门（敌方出生点）（第1行 第9列）</title>
</rect>
```

`data-cat` 直接给到「可部署·地面 / 可部署·高台 / 可部署·围栏 / 不可部署·障碍 …」，
`data-deployable` 是 0/1，前端不用再查表。

要接自己的 UI，直接读 `场地.矩阵` 画格子、读 `场地.图例`（字符→名称/颜色/可部署/高度）、
读 `场地.红门/蓝门` 放图标、读 `场地.特殊地块` 挂详情；`统计` 用来做「这张图有几个可部署位」的摘要。

## 六、还没解的部分

- **敌人路线**：场地关卡里 `routes` 是空的，波次/敌人挂在 `level_act3autochess_01` 这类**战斗关卡**上（5×9 的小图，带 `waves.fragments[].actions[].routeIndex`）。
  要画「敌人从哪个红门走到哪个蓝门」，得再把战斗关卡的 `routes[].checkpoints` 和场地的门做坐标对齐，这一步没做。
- **格子朝向 / 高低差**：`heightType` 已拿到（LOWLAND/HIGHLAND），但贴图层面的立体感不做。

## 七、关于「推荐携带技能」

1. 解包给的是**默认技能**（`defaultSkillIndex`）：本期一技能 21 / 二技能 69 / 三技能 53。模式内可换技能，换完不落字段。
2. **推荐**属攻略层，来源：[NGA 技能选择推荐帖](https://ngabbs.com/read.php?tid=45673832)、
   [攻略站](https://m.gamedog.cn/games/a/3416177.html)、B 站、森空岛、[盟约与阵容研究站](https://wakingseasons.github.io/garrison-tool/)。
   落地方式：整理成 `推荐表.json`（`default_skill` / `recommended_skill` / `reason`），LLM 从攻略文本补缺 + 人工抽检。

## 八、阵容模拟器（GUI，PySide6）

界面是「左侧导航 + 右侧页面栈」：左边现在有 **阵容模拟** 和 **阵容推荐（占位）** 两页，
以后加页面只要在 `ui_sidebar.ITEMS` 里加一条、再往 `MainWindow` 的 stack 里 addWidget 一个页面。

模仿 TFT 阵容模拟器：中间棋盘、下方干员池、左侧盟约激活、右侧按等级分组的装备，全部拖拽操作。

```powershell
cd weishu\app
python -m venv .venv                                  # 首次：建环境
.\.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.\.venv\Scripts\python main.py                       # 之后每次这样跑
```

（依赖只有 PySide6；`app/` 自带 `data/` 与 `assets/`，不依赖外层目录。细节见 `app/README.md`。）

- **地图**：顶栏切「战场01–12」，场地固定为 **场地1**（已去掉场地切换）。棋盘自动裁到「可部署区 + 最近的那对红蓝门」
  （被墙隔开的远门会一起裁掉，战场01 场地1 从 7×20 收到 4×9），格子因此大了一倍多；
  `Ctrl+滚轮` / `＋－` 可再缩放。
- **备战区**：棋盘下面单独一行 10 个位置，放进去的干员只计 **奇迹 / 远见 / 投资人** 三条盟约（其它不计）。
  已上场的干员卡右上角是一个绿色 ✓ 角标，不遮挡头像；把它拖回干员池就等于下场移除。
- **放人**：从干员池拖到可部署格；障碍、门、不可部署地面会被拒绝；同一干员可重复上场，但激活盟约时只计一次；
  拖到已有干员的格子是**换人**（新人上场、旧人下场地），场上两人对拖是**交换**（装备跟着走）。
- **朝向**：放下干员 / 拖动场上干员后都会进入**选向模式**——格子上浮出白色菱形和四个箭头，
  鼠标往哪滑高亮哪个；左键点任意处确认，棋盘左上角的「× 取消部署」按钮（或右键 / Esc）取消。
  取消会**回滚这一次操作**：新放的收回池子、移动的回原位、交换的换回来。
  交换时对方朝向保持不变，只给你拖动的这个选向；备战区里的干员不参与选向。
  确认后格内画白色小三角，右键菜单「朝向」仍可随时改。
- **站位规则**：`近战位`（先锋/近卫/重装/特种）不能站高台，`远程位`（狙击/术师/医疗/辅助）不受限。
- **射程**：悬停或选中场上干员时，按「干员基础射程 × 当前朝向」把范围内格子打上白色斜线；
  射程数据来自 `character_table[].phases[].rangeId` → `range_table.json`，143 人全部是真实数据。
- **装备**：右侧按 1–6 级分组、**横向堆放自动换行**，图标是游戏内道具图（`app/assets/equip/`），默认只显示图标，
  勾选顶栏「装备名称」才显示名字；拖到干员身上即穿戴，每人 2 格。
- **游戏内地图截图**：顶栏「装备名称」后面的 **查看游戏内地图** 悬浮按钮，鼠标悬停会弹出当前战场的
  官方游戏内截图（`app/assets/ref/`，场地1），切地图时自动换图；没有截图的地图会提示「暂无」。
- **盟约**：左侧默认是空的，只有上了场的干员才会把对应盟约逐条加进来；达到激活人数（主 3 / 副 2 / 调和·独行 1）整行变绿。
- **干员池**：未筛选时按 Ⅰ–Ⅵ 阶分组、每行人数随窗口宽度自适应；一旦用了「阶数 / 主盟约 / 副盟约 / 名字」
  任一筛选，结果就直接平铺成行（不再分阶分组），人在少的时候更省地方。
- **显示干员名称**：棋盘和备战区默认只显示头像，勾选顶栏「显示干员名称」才在干员下面挂名字；
  名字用像素字号绘制，棋盘缩放 / 高 DPI 下也不会被裁掉。
- **悬停**：干员 → 阶数/职业/站位/资金/盟约/特质（不再列技能）；盟约行 → 数值版效果全文；装备 → 效果与精锐版；空格 → 地块类型与坐标。
- **窗口**：可自由缩放（最小 1080×680），棋盘跟着窗口自适应缩放；装备栏和干员池各自带滚动条。
- **其它**：右键干员可移除 / 改朝向 / 卸装备；`清空棋盘` 一键重置。

### 开局分析页（截图 OCR）

左侧导航「开局分析」，按游戏第一步的截图算禁用名单：

1. 选择截图或拖进左侧预览后，会自动识别禁用盟约、Boss 和特训。
2. 将识别到的盟约名称和图标逐格对应，再按 **亮绿色 = 本局可用，灰色 = 禁用** 判断。
   截图需包含展开后的三排图标，匹配不可靠时保留当前勾选。
3. 规则：**主盟约全禁 → 该干员禁用；只有副盟约且副盟约全禁 → 禁用**；
   页面只展示已禁用盟约下仍可用的干员：5 个副盟约各占一行，主盟约合并一行，行内按等阶从高到低排列。
4. 如果分开截图，可继续导入含右侧 Boss 面板的截图。识别会填入 Boss 和特训，
   没识别到的项目保留原勾选。顶部按钮可以单独重试。
5. **保存本局记录** → 源码运行写 `app/debug/analysis_records.json`，exe 运行写在 exe 同目录；双击历史行可回填。

OCR 依赖：`pip install maafw`，模型用 `python tools/fetch_ocr_model.py` 下到 `app/assets/ocr/`；
模型缺失或没装 maafw 时页面会自动退化成**纯手动勾选**，不影响规则计算。

```
app/
├─ weishu_app/presentation/ # 三个页面、导航和自绘控件
├─ weishu_app/application/  # 开局匹配、记录组装和推荐排序
├─ weishu_app/domain/       # 游戏模型、禁盟约规则和叠层规则
├─ weishu_app/infrastructure/ # JSON、SQLite、OCR 和资源路径
├─ main.py        # 桌面入口；--shot/--demo/--zoom 用于无头截图
├─ tests/         # 无窗口自检和各模块回归
├─ data/          # 运行时数据（operators/bonds/equipment/maps/analysis，只使用场地1）
├─ assets/avatar/ # 干员头像
├─ assets/ref/    # 10 张场地1 截图（悬浮预览）
├─ assets/ocr/    # PP-OCRv5 模型（det.onnx / rec.onnx / keys.txt）
└─ debug/pic/     # 开发/测试截图（--shot 默认输出到这里）
```

自检（不需要显示器）：

```bash
cd app && python -m tests.selftest
# 载入 战场01 场地1 7x20 → 可部署格 22 个 → 放人/拒绝/装备上限/盟约计数 → 自检通过 ✓
```

无头截图（开发时用来自查配色与布局，默认存到 `app/debug/pic/shot.png`）：

```bash
python main.py --shot --demo
# 需要指定文件名时：
python main.py --shot debug/pic/shot_names.png --demo --names
```

> 环境管理：推荐 **uv**（见下节），跑 exe 打包最省事。

## 九、打包 exe 与环境管理

### 推荐：uv + 项目内 `.venv` + `pyproject.toml`

```bash
# 装 uv（一次）
python -m pip install uv          # 或 winget install astral-sh.uv

cd weishu
uv sync --python 3.13             # 自动下 3.13、建 .venv、按 pyproject 装依赖
uv run python app/main.py         # 开发运行
uv run pyinstaller --noconfirm --clean app.spec   # 打包
```

为什么是 uv 而不是裸 venv / conda：

| 方案 | 适合度 | 说明 |
| --- | --- | --- |
| **uv**（推荐） | ★★★★ | 一条命令搞定「装 Python 版本 + 建 venv + 锁依赖」；`uv.lock` 可复现；不污染系统 Python |
| venv + pip | ★★★ | 零安装、最通用；但**管不了 Python 版本**，打包器兼容性只能靠手装对应版本 |
| conda | ★★ | 你机器上已有（`E:\miniconda3`），能管版本；但环境大、DLL 布局杂，PyInstaller 偶尔会多收/漏收，PySide6 场景不划算 |
| Poetry / PDM | ★★★ | 能用，比 uv 慢，配置更重 |

不管用哪个，**构建环境必须是干净的专用 venv**——当前这台机器的 PySide6 装在
`AppData\Roaming\Python\Python314\site-packages`（用户级），打包时会把无关包一起扫进来。

### 打包结果（已实测）

`app.spec` 是 onedir 配置，已针对 PySide6 瘦身：

- 关掉 `opengl32sw.dll`（19.7 MB，Widgets 用不到）
- 去掉 Qt 自带翻译（6.7 MB）
- 排掉 QtNetwork / QtQml / QtQuick / WebEngine / 3D / Multimedia 等
- **只带运行时要的 4 个数据文件 + maps + assets**（整包 `data/` 会把 cache 35 MB、ref 18 MB、preview 10 MB 全塞进去）

实测：**165 MB → 64.3 MB**，冷启动 1.1 s；用 `app/data` 后打包不再依赖外层 `data/`。
（场地1 的 10 张截图 +6.6 MB；开局分析的 OCR 模型 +20.4 MB、maafw DLL 约 +44 MB，
最终约 **166.8 MB**。）

```powershell
cd weishu\app
.\build.ps1            # = 清 build/dist + pyinstaller app.spec
# 产物：app\dist\StrongholdAssistant\StrongholdAssistant.exe（整个文件夹一起分发）
```

### 踩过的坑

1. **onedir 别用 onefile**：PySide6 单文件每次启动都要解压 ~60 MB 到临时目录，慢且更容易被杀软误杀。
2. **数据路径**：`app/weishu_app/infrastructure/paths.py` 统一解析资源路径。打包后从 `sys._MEIPASS` 下读取，源码运行读取 `app/data` 和 `app/assets`。
3. **`console=False`** 时看不到报错；排查崩溃先临时改 `True`，或者用 `--shot` 跑一遍看是否出图。
4. 打包前 `--clean`，否则改过的 spec/数据不会生效。
5. **改完数据要同步**：`app/data/` 是运行时副本，重跑 `build_*` 后必须执行
   `python tools/sync_app_data.py`，否则 exe 里还是旧数据。

## 十、维护

- **刷新**：删 `data/cache/` → 跑 `tools/` 里的 build_* → `python tools/sync_app_data.py` → 重新打包。
  活动期间建议每天跑一次，比对 `operators.json` 的 `count` 与 charId 集合。
- **换季**：脚本取 `activity.AUTOCHESS` 最新 season；关卡目录按 `act3autochess` 前缀搜。
- **合规**：公开解包镜像，非官方授权；自用没问题，公开发布请注明来源、避开官方美术资源（场地图直接链 PRTS `Special:FilePath`）。
