# StrongholdAssistant 项目开发准则

本文供参与本仓库开发的人员和自动化代理使用。以下路径均相对于仓库根目录。修改前先核对实际代码；当本文与实现不一致时，以当前实现为准，并在同一次修改中更新本文。

## 项目定位与基本原则

- 项目名和默认工作目录是 `StrongholdAssistant`。默认桌面程序是 `desktop/` 中的 Avalonia 应用；不要重新引入 `app/` 目录。`agent/legacy_desktop.py` 是旧版 PySide6 工作台，`assets/` 是 MaaFramework 资源和运行时数据。
- 以用户可见的完整行为为修改单位：界面交互、Python 规则、C# ↔ Python 数据契约和持久化格式如有联动，应一起检查。
- 游戏规则只保留一处权威实现。盟约、禁用、叠层、推荐等计算优先放在 `agent/weishu_app/domain/` 或 `application/`；Avalonia 负责交互与展示，通过 `desktop/GameBridge.cs` 调用 Python，避免在两端复制公式。
- 保留用户数据。`config/` 保存设置、偏好、阵容和模板，默认被 Git 忽略；不要把本机配置、截图、调试输出或打包产物作为源码提交，也不要在构建、测试、迁移时清空它们。分发版可通过 `STRONGHOLD_CONFIG_DIR` 指向共用配置目录。
- 修改范围保持聚焦。先检查 `git status`，保留与当前任务无关的改动；不要借功能修改批量重排文件或覆盖生成资产。

## 功能与代码位置

| 功能块 | 主要位置 | 职责与注意点 |
| --- | --- | --- |
| 桌面入口、导航与日志 | `desktop/Program.cs`、`App.axaml.cs`、`MainWindow.axaml*`、`MainWindow.Logs.cs`、`DesktopUpdate.cs` | 默认窗口、页面切换、运行日志、托盘、Release 定时检查和安装见 SettingsView.Updates.cs、DesktopInstaller.cs。桌面包更新用 GitHub 资产 SHA-256 校验，安装时保留 config，修改后运行 dotnet run --project tests/DesktopUpdateTests。XAML 与同名后台代码要同步。 |
| 阵容模拟、棋盘与装备 | `desktop/SimulatorViewModel*.cs`、`BoardModels.cs`、`MainWindow.BoardInteraction.cs`、`DragGhostGuide.cs`、`DeploymentGuide.cs` | 简易模式与完整地图、放置/换位、朝向、精锐、装备、盟约筛选和叠层结果。完整地图默认选择「无限制站位」；部署仍需检查地块、占用及干员的地面/高台条件。场上的悬停提示展示当前精锐状态对应的特质；拖动干员时由 `DragGhostGuide` 绘制跟随指针的虚影。 |
| 阵容和地图模板 | `desktop/SavedLineupStore.cs`、`SavedMapTemplateStore.cs`、`SimulatorViewModel.Lineups.cs`、`SimulatorViewModel.MapTemplates.cs` | 简易阵容与完整地图模板分别存放。地图模板记录相对位置、朝向和精锐状态；预览以鼠标所在格为模板中心，放置前支持 Ctrl+R 顺时针旋转、Ctrl+F 左右翻转并同步干员朝向；预览虚影与实际一键放置应使用同一套合法性判断。 |
| 坚雷分队特性 | `desktop/SimulatorViewModel.Jianlei.cs`、`JianleiDragGuide.cs`、`agent/weishu_app/domain/stacking.py` | 默认回合数为 10，拖放后只作用于一个目标；重新指定目标时替换旧目标。数值计算以 Python 规则为准。 |
| 开局分析与截图 | `desktop/OpeningView.axaml*`、`OpeningModels.cs`、`CaptureWorker.cs`、`desktop/runtime_services.py`、`agent/weishu_app/application/opening_analysis.py`、`infrastructure/{opening_ocr,ban_image,map_recognition,capture_devices}.py` | 导入、拖入或采集截图，识别禁用、Boss、特训和地图，支持人工调整及历史记录；「应用并推荐」在当前页给出五条按终端、中期过渡、前期与盟约相似度聚类的代表阵容，禁用盟约用于硬筛选，Boss、特训和地图只作可见参考。截图失败要给出可理解的状态。 |
| 推荐与偏好 | `desktop/RecommendationTemplate.axaml*`、`agent/weishu_app/application/recommendations.py`、`infrastructure/{lineup_store,preferences}.py` | 推荐页和开局分析共用 RecommendationCardView，收起显示成型头像、装备和盟约，按可用宽度重排；展开按阶段显示干员、备选和可折叠攻略。推荐读取本地审核阵容库与阵容广场公开在线接口；禁用规则与审核状态在 Python 侧判定，在线内容经 `infrastructure/plaza_client.py` 只读获取、标注作者和来源链接，网络失败保留本地结果。偏好与推荐结果要保持一致。 |
| 设置与游戏高亮 | `desktop/SettingsView.axaml*`、`overlay_worker.py`、`agent/weishu_app/presentation/shop_highlight.py`、`infrastructure/{shop_cards,workbench_settings}.py` | 设备、字体和字号、托盘、高亮范围和游戏窗口覆盖层。装备目标使用 equip: 前缀，按获得时特质补充来源干员。回合识别复用高亮截图，连续确认后通知 SimulatorViewModel.RoundLineup.cs，按阶段切换阵容并跳过禁用干员。PC 商店对比标准与 90% 紧凑布局，OCR、黄框与鼠标坐标共用右下角锚点。商店在游戏窗口前台按左键按下及释放位置识别购买、刷新、升级和开合，短时加速截图，空闲低频兜底。逐槽灰度 OCR 异步执行，单帧流光遮挡保留已确认高亮，点击刷新立即撤框，等待新画面或超时后整排重读，禁止跨刷新复用槽位身份，迟到结果按操作代次和卡片对象身份丢弃，日志按稳定槽位和干员 ID 判重；战斗击杀数用于区分战斗阶段。启动/停止后台进程时要清理资源，避免残留窗口或重复进程。 |
| 共用 Python 业务层 | `agent/weishu_app/domain/`、`application/`、`infrastructure/` | `domain` 放模型与纯规则，`application` 放用例，`infrastructure` 放文件、设备、OCR、数据库与外部资源。`presentation/` 是旧 PySide6 界面；共用规则变更需检查其调用方。 |
| C# ↔ Python 桥接 | `desktop/GameBridge.cs`、`game_bridge.py`、`runtime_services.py` | 通过 UTF-8 JSON 请求/响应；新增字段或动作时同时修改两侧，并覆盖缺省值、错误和超时处理。后台诊断走 stderr，结构化结果走 stdout。 |
| MaaFramework 入口 | `assets/interface.json`、`assets/resource/pipeline/opening.json`、`agent/main.py`、`agent/opening_report.py`、`tools/launch.py` | 与独立桌面窗口并存。保持 Maa 模板目录结构及资源引用有效；修改后跑 Maa 校验。 |
| 数据与素材生产 | `tools/build_*.py`、`tools/fetch_*.py`、`tools/sync_app_data.py`、`assets/data/`、`assets/avatar/`、`assets/equip/`、`assets/ref/` | 构建脚本生成赛季数据与素材，运行时从 `assets/` 读取。变更字段或地图含义时核对生产脚本、消费者和样例。 |
| 电表倒转单步与自动赚钱 | `desktop/MainWindow.Reverse.cs`、`desktop/ReverseCycle*.cs`、`desktop/ReverseGeometry.cs`、`agent/weishu_app/infrastructure/reverse_control.py` | 读取 RosterMonitor 休整期快照。默认网络极速用客户区尺寸、监听槽位和用户布局直接计算坐标，单次 reverseDirect 请求通过 reverse_native.py 发送 Win32 客户区消息或前台鼠标，AFA 默认关闭，仅勾选并手动输入有效按键后用于出售和销毁，未勾选始终拖动，不探测进程或读取配置。暂停后台回合截图与商店截图，不调用 CV，不自动切换模式。手动选择图像兼容时才用 reverse_points.py 与 Maa 截图定位和一次性票据。两种模式都需监听，发送前复核状态，检查前台、Esc、尺寸和权限。刷新不校验费用或结果，只写入详情。买卖和装备等待网络确认。购买及三选一双击后 200 ms 无变化补一次单击，再过 250 ms 无变化才做最后一次双击，之后最多等待 1500 ms。任一部分回执或监听中断即取消后续补点，出售和销毁不补点。拖币无变化时等待 600 ms 后再暂停 100 ms 核对并降速重试至多两次。开局清币、清理诗怀雅，保护终端和可直接拟态的对子。单币可留到合成。远见满后停止攒逻各斯、黍。满 10 金按十项盟约与禁用买卖候选，奇迹超过 328 跳过奥斯塔。最后一格按买入后的对子优先、同组诗怀雅＞逻各斯＞黍＞格雷伊留牌，能改善手牌则腾出最弱的一格，否则即买即卖。低于 10 金只为诗怀雅和逻各斯的收益对子购买拟态。格雷伊、拟态和终端分别可选。格雷伊只保留一个身份牌目标，手套和狙击镜给常驻备战干员，满栏仅销毁本次新增装备。拟态仅用于诗怀雅、逻各斯、黍对子，确认物品消失、精锐和奖励后再处理，非终端精锐与奖励按实例出售。终端使用规划器上场和备战名单，按全精锐缺口补牌，最多上场八人。50 金模式独立清理所有诗怀雅。修改后运行 tests.test_reverse_points、tests.test_reverse_control 和 PlacementPreviewTests --current-roster。 |

## 关键数据流与约定

- 局内辅助由 MainWindow.Companion.cs 控制。RosterMonitor.cs 分离房间和战斗连接，RosterState.Bonds.cs 处理候选、最终禁用和本人盟约。仅最终同步可自动应用，空名单和缺失名单含义不同。按地图与种子区分新局，普通战斗和断流保留界面。装备按实例排除已穿戴件。修改后运行 PlacementPreviewTests --current-roster 和 tests.test_recommend、tests.test_plaza_client、tests.test_tactics。

1. `tools/` 生成并同步 `assets/data/`；`agent/weishu_app/infrastructure/game_catalog.py` 读取干员、盟约、装备及地图，建立共用游戏目录。
2. Avalonia 通过 `GameBridge.cs` 启动 `game_bridge.py` 或打包后的 `StrongholdWorker.exe`。Python 返回目录和规则计算结果；C# 维护窗口内的选中、拖放、缩放等临时交互状态。
3. 简易阵容、完整地图模板和偏好设置写入 `config/`。详细运行日志写入 `config/logs/YYYY-MM-DD/log.txt`，界面日志只显示连接、OCR 和有效商店识别等关键事件。新增持久化字段时考虑旧文件兼容、首次迁移和写入中断；不要把用户文件当成测试夹具覆盖。
4. 地图部署依据地块数据中的可部署/高度信息判定。地图预览图仅供视觉参考，不能代替地块矩阵；红门、蓝门和障碍不得被当成普通部署格。
5. 干员与装备原始图像通常为小尺寸素材。展示时从原图加载并只做必要的单次缩放；不要先放大生成缓存再缩小。新增图像时检查源码尺寸、显示尺寸和高 DPI 下的效果。

## 开发规范

- 仅场面快捷截图和置顶顾问主动请求 `sceneCapture` 时，`scene_capture.py` 可在确认准备阶段商店展开后保存原图并收起一次。普通截图、导入与重试不发送输入。收起画面由 `liuxing_scene.py` 裁剪并适配已校验的本地流形程序，驱动依赖锁在 `tools/liuxing-driver`。修改后运行 `tests.test_scene_capture` 并检查归档配对和失败回退。

- 场面定位由 `scene_geometry.py` 搜索阶数牌并估计棋盘位置，`battle_units.py` 复核格子、主体与身份。修改投影或补检规则时运行 `tests.test_scene_geometry`，并对照同一批整图的站位、误检与自动填名变化。

- 场面识别的可选本地 ONNX 推理由 `scene_classifier.py` 加载配对权重与类别表。模型文件保留在用户本地，分发包只携带运行库和原有内置索引。类型判定与身份复核见 `battle_units.py`，修改后覆盖 `tests.test_scene_classifier`、`tests.test_battle_units`、`tests.test_scene` 和 `tests.test_tactics`。

- 独立场面分析页的快捷截图归档在 config/agnet-analysis/，不进入版本库。场面识别由 `desktop/runtime_services.py` 调用 `agent/weishu_app/application/scene_analysis.py`，读取 `assets/resource/pipeline/scene.json`。对外只提供受控纯文本。战斗小人素材及派生索引保留在 `debug/spine/`，校正样本保留在 config/scene/。battle_units.py 负责站位和候选，低置信度保留待确认。scene_advisor.py 只读本地阵容库，不转发原图、路径或 OCR 原文。生成方法和验证范围见 `docs/scene.md`。
- 商店根据刷新图标自动区分卫戍协议终端、乌萨斯齐心团和可露希尔。新主题的 Maa 特征放在 `assets/resource/image/shop_themes/<主题>/`，识别节点放在 `assets/resource/pipeline/shop_themes.json`。桌面端由 `shop_themes.py` 在 720 高的画面上匹配，商品 ROI 相对参考槽位平移。调试原图和测试切片只能留在 `debug/`。
- Python 使用 UTF-8、现有类型标注与模块分层；C# 沿用可空引用类型、异步调用和 ViewModel 的属性通知方式。新增命名和 JSON 字段遵循相邻代码风格，避免无关格式化。
- 规则逻辑尽量写成可独立验证的函数；UI 事件只负责输入、状态和调用。异步任务不得阻塞 UI，窗口关闭后应释放图片、进程、截图连接和事件订阅。
- 路径通过 `infrastructure/paths.py`、`GameBridge` 或项目根定位，兼容源码运行与 Windows 分发包。不要写死开发者机器的绝对路径。
- 改数据结构时同步检查 `assets/data/`、`tools/`、桥接契约、旧版调用方和保存格式。赛季资料与推荐证据应有可追溯来源；不要把猜测写成确定的游戏规则。
- 对用户操作失败给出明确提示，日志保留排查信息；不要吞掉异常或把后台调试信息直接写入 UI 文案。
- 增加依赖前检查现有 `.venv`、`pyproject.toml`、`requirements.txt`、`.csproj` 与打包脚本是否已有能力；新依赖要同时覆盖源码和分发构建。

局内监听静默 12 秒时暂停自动操作，保留本局上下文，等待有效棋盘恢复；连续 3 分钟无数据释放旧连接。网卡异常 3 秒后重试，手动退出必须取消重连和顾问请求。

## 正式发版

用户要求以后较大更新完成后自动发版。新增主要功能、核心流程重构、识别或策略能力大幅调整时，验证通过后将桌面项目、assets/interface.json 和 pyproject.toml 的版本同步提升到下一个未使用的稳定版本，提交并推送 main，跟踪 install 工作流直至核对正式 Release 和更新清单。无需再询问发版。小修、文档和纯测试调整默认不提升版本。用户另有要求时以当次要求为准。

实况推荐由 SceneView.Planning.cs 传递当前休整期敌人预览和投资人层数。不要解析未来出怪计划。liveWave 缺省用于模拟器，空数组代表实况无预览。修改时联测 tests.test_battle_rank、tests.test_stack_solver 和 PlacementPreviewTests --current-roster。

站位预览默认使用深度实战优先，极限叠层保留原目标。双路首接与分路对空的回归样本见 test_m02_h03_first_contact。AlphaArkService 在程序启动时复用本地服务或启动已安装的模型，退出只清理自身子进程。运行 PlacementPreviewTests 可验证启动和模型复选。

## 修改与验证流程

1. 在仓库根目录运行 `git status --short`，确定本次改动边界；阅读相关模块与现有测试。
2. 按功能修改对应层。涉及 C# ↔ Python 通信、模板/设置格式或 Maa 资源时，检查完整读写链路。
3. 运行与改动相关的验证：
   - Python 规则：在 PowerShell 设置 `$env:PYTHONPATH = (Resolve-Path agent).Path`，再用 `.\.venv\Scripts\python.exe -m tests.test_stacking`、`-m tests.test_jianlei_squad` 等对应脚本；棋盘交互可用 `-m tests.selftest`。部分测试是 `main()` 自检脚本，不依赖统一的 pytest 收集。
   - Avalonia：`desktop/start-desktop.cmd` 手工检查交互；构建用 `dotnet build desktop/StrongholdAssistant.Desktop.csproj`，本机也可使用 `.tools/dotnet/dotnet.exe`。
   - Maa 资源：`npm ci` 后运行 `npx @nekosu/maa-tools check`，并运行 `python tools/validate_schema.py --schema-dir deps/tools --resource-dirs assets/resource --exclude-dirs assets/resource/announcement --interface-files assets/interface.json`。CI 对相关 Python 与资源改动执行这些检查。
4. 用 `git diff --check` 和定向 diff 复核内容。按任务要求提交或推送，只纳入本次任务文件；构建产物、个人配置和其他未提交改动留在本地。

进一步背景参见 `README.md`、`desktop/README.md`、`docs/maa.md` 和 `docs/data.md`。这些说明可能包含旧赛季数量或旧版界面描述，涉及具体规则和数据时以当前代码及 `assets/data/` 为准。

战术顾问使用 AdviceReport，AlphaArk 本地单步策略排序，语言模型只解释。完整模型评测与桌面能力边界见 docs/live-advisor.md。
小队规划器通过 MainWindow.PlannerAdvice.cs 和 plannerAdvice 复用本地顾问，使用 PlacementPreviewTests --planner-advisor 离线验证。

局内站位使用深度预算。变更移动规则时同步运行 tests.test_placement_steps 穷举校验，保留 liveWave 和过期检查。
