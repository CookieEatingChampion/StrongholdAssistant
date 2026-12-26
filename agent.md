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
| 电表倒转单步与自动赚钱 | `desktop/MainWindow.Reverse.cs`、`desktop/ReverseCycle.cs`、`ReverseInput.cs`、`agent/weishu_app/infrastructure/reverse_points.py` | 用户启动后逐步读取 RosterMonitor 休整期快照。商品从右起编号，备战区先按整排阶数确定左右，再核对目标格；奖励过渡帧缺标或镜像不明确时每隔 100 ms 最多重取六帧，不重复出售。按动作裁切阶数牌扫描区，六种商店模板共用归一化窗口。所有散装装备共用 _equipment_cell 定位，起点按监听槽位和客户区尺寸计算，利用当帧已有的装备栏阶数标记校准格子，同阶混排方向不明确时才用非钱币图标辅助区分，身份牌被遮挡时可核对上沿，穿戴与销毁按实例选槽，替换弹窗另行核验，不识别钱币图标、不根据 0 号槽推测左右、不缓存上次方向。开局无空装备栏时先找诗怀雅再清币，新买的保留。定位时若商店尚未展开，间隔 100 ms 最多重取三帧，不重发输入。倒转默认 PostMessageWithCursorPos，本局展示超过 100 层的盟约。仅可勾选 ReverseCycle.TargetBonds 中的十项盟约，默认全选。刷新记录只进入详情，单步收进折叠区。奇迹超过 328 层跳过奥斯塔。格雷伊、拟态物质和终端分别可选，默认关闭，单步及 50 金独立。启动倒转首刷后清币，勾选炎时售出全部初始诗怀雅（含场上、带装备及精锐）。循环首张诗怀雅留下单枚普通币等待合成，低于 3 金或已进阶则直接用。预留一个备战空位，远见未满时按对子优先、诗怀雅 > 逻各斯 > 黍留牌至三合一，远见满后只攒诗怀雅，领取三选一后清币，按实例编号卖出本次精锐和奖励。满 10 金时按禁用、获得时效果及 999 层过滤买卖候选。承曦格雷伊也优先三合一，低于 10 金可补齐对子。只余一格且不宜拆对时可临时买入诗怀雅，用币后按实例卖出。ReverseCycle.Greyy.cs 只保留一名按实际增层与价格挑选的身份牌目标；手套和狙击镜给启动时常驻备战干员，常驻干员全部满栏时直接销毁本次新增的手套或狙击镜，不替换原装备。ReverseCycle.Terminal.cs 读取规划器上场和备战名单，按每人三张扣除场上和备战已持有份数，优先保留终端精锐，单独处理奖励。按同步地图、地形和场上阶数定位空格，最多自动上场八人。拟态物质只购买不使用。装备区定位失败只重取画面，倒转模式可在待售完成后刷新一次同步。层数奖励仅销毁本次新增且定位明确的特殊维式重锤和谢拉格不融冰，按装备实例消失确认。50 金模式优先消耗盟约之币、出售全部诗怀雅，再购买或刷新，清理完成且达到 50 金时停止。截图服务用 Maa Win32Controller 计算原始客户区坐标，桌面端重新核对局内状态后凭一次性编号请求同一控制器点击或拖动，每次一个动作。仅拖币未确认且快照未变时，等待 600 ms 后再暂停 100 ms 核对，重新定位降速重试至多两次。购买、装备和出售等待监听确认；刷新不检查费用，也不校验商店是否变化，按整体速度调节间隔后直接按最新快照继续（未收到新快照就继续刷新）。自动模式发送下一动作前若快照已变化，会放弃本次定位并按新快照重新决策。卖牌与销毁支持读取 AFA 的 Hotkeys.OneClickSell 或手动指定 X，未启用时使用拖动。拖币默认 3 倍，整体速度默认 1.5 倍，最高 25 倍，刷新间隔和确认后等待最短 17 ms。自动模式复用同一 Maa 控制器，每步重新截图，退出时释放。Maa 独立节点在 assets/resource/pipeline/reverse.json。修改后运行 tests.test_reverse_points 和 PlacementPreviewTests --current-roster。 |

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

## 正式发版

用户要求以后较大更新完成后自动发版。新增主要功能、核心流程重构、识别或策略能力大幅调整时，验证通过后将桌面项目、assets/interface.json 和 pyproject.toml 的版本同步提升到下一个未使用的稳定版本，提交并推送 main，跟踪 install 工作流直至核对正式 Release 和更新清单。无需再询问发版。小修、文档和纯测试调整默认不提升版本。用户另有要求时以当次要求为准。

## 修改与验证流程

1. 在仓库根目录运行 `git status --short`，确定本次改动边界；阅读相关模块与现有测试。
2. 按功能修改对应层。涉及 C# ↔ Python 通信、模板/设置格式或 Maa 资源时，检查完整读写链路。
3. 运行与改动相关的验证：
   - Python 规则：在 PowerShell 设置 `$env:PYTHONPATH = (Resolve-Path agent).Path`，再用 `.\.venv\Scripts\python.exe -m tests.test_stacking`、`-m tests.test_jianlei_squad` 等对应脚本；棋盘交互可用 `-m tests.selftest`。部分测试是 `main()` 自检脚本，不依赖统一的 pytest 收集。
   - Avalonia：`desktop/start-desktop.cmd` 手工检查交互；构建用 `dotnet build desktop/StrongholdAssistant.Desktop.csproj`，本机也可使用 `.tools/dotnet/dotnet.exe`。
   - Maa 资源：`npm ci` 后运行 `npx @nekosu/maa-tools check`，并运行 `python tools/validate_schema.py --schema-dir deps/tools --resource-dirs assets/resource --exclude-dirs assets/resource/announcement --interface-files assets/interface.json`。CI 对相关 Python 与资源改动执行这些检查。
4. 用 `git diff --check` 和定向 diff 复核内容。按任务要求提交或推送，只纳入本次任务文件；构建产物、个人配置和其他未提交改动留在本地。

进一步背景参见 `README.md`、`desktop/README.md`、`docs/maa.md` 和 `docs/data.md`。这些说明可能包含旧赛季数量或旧版界面描述，涉及具体规则和数据时以当前代码及 `assets/data/` 为准。
