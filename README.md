<div align="center">

<img src="assets/chibi-portrait-icon.png" alt="StrongholdAssistant 图标" width="156">

# StrongholdAssistant

**《明日方舟》卫戍协议小助手**

开局禁用统计、阵容过渡推荐、站位叠层计算，换张地图也能接着摆。

[![正式版](https://img.shields.io/github/v/release/CookieEatingChampion/StrongholdAssistant?label=Release)](https://github.com/CookieEatingChampion/StrongholdAssistant/releases/latest)
![桌面版](https://img.shields.io/badge/Windows-x64-0078D4)
[![许可](https://img.shields.io/github/license/CookieEatingChampion/StrongholdAssistant)](LICENSE)

[下载最新版](https://github.com/CookieEatingChampion/StrongholdAssistant/releases/latest) · [桌面使用指南](desktop/README.md) · [站位与叠层](docs/tactics.md) · [问题反馈](https://github.com/CookieEatingChampion/StrongholdAssistant/issues)

</div>

## 下载与安装

1. 在 [Releases](https://github.com/CookieEatingChampion/StrongholdAssistant/releases/latest) 下载文件名以 `StrongholdAssistant-Desktop-win-x86_64-` 开头的 ZIP。
2. 将压缩包完整解压到可写目录，打开 `StrongholdAssistant.exe`。
3. 在「设置」里选择明日方舟 PC 客户端、MuMu 或雷电模拟器，点击「截图测试」。确认画面正常后保存设置。

打开「局内辅助 → 启动进程」。助手先展示收到的候选禁用，游戏确认后自动应用本局禁用名单和地图并生成推荐。缺少开局数据时，助手会在准备阶段尝试截取盟约面板。可在「阵容库 → 本局推荐」选择目标，也可以直接进入「小队规划器」离线试阵容。

「上一阶段」和「下一阶段」用于界面测试，点「恢复自动」继续跟随对局。

## 亮点功能

- **AI 教练**　在独立页面启动进程，从开局禁用开始，每次提示一个操作。Windows v1.3.11 起内置 AlphaArk 经济与站位模型，可离线指导出售、装备分配、上场、撤回、锁店和奖励选择，由模型决定何时结束消费，第 1–13 回合优先用 AlphaArk 原生生成器和模拟器生成站位、试战并展示冻结清单。满备战时给出具体上场或出售对象。支持按实例保留叠层核心、跳过建议、预览连续购买、比较三张或六张悬赏及查看升本排名。悬赏优先读同步数据，可手动填写或主动截图。默认使用本地推演，在「设置 → AI 教练」保存个人 DeepSeek 密钥后可选逐步混合决策。详见[教练配置与发送范围](docs/live-advisor.md)。

- **开局选阵容**　截取开局画面，核对禁用盟约、地图、Boss 和特训。直接展示被禁用盟约剩余哪些干员；点击「应用并推荐」，助手会排除包含禁用盟约的阵容，通过聚类算法推荐代表方案。
- **看懂每一步过渡**　从本地阵容库和 [PRTS 阵容广场](https://plaza.prts325.top) 搜索打法，按回合查看上场干员、备战席、技能、装备和精锐需求。
- **小队规划器与高亮**　参考云顶，在简易棋盘试搭盟约，切到完整地图调整站位和朝向。保存的阵形可以整队移动、旋转和翻转，换图时不用逐个重摆。
- **预览叠层**　选定波次，查看不同站位的预计层数和接敌机会。离线即可计算极限叠层，满意后再把方案应用到棋盘。
- **商店高亮**　在「设置 → 高亮响应」选择常规或快速（0.1 秒巡检）。收到本人商店数据后按右起卡位直接画框，空槽保留。监听不可用时使用截图识别。在「设置 → 监听高亮校准」勾选「常显六个卡位框」，再选择紧凑 90% 或标准 100%。切换预设会清零偏移。对齐后取消常显，点击「保存设置」记住参数。
- **自动同步阵容**　在 Windows 上安装 Npcap 后，在「局内辅助 → 实况棋盘」勾选「自动同步阵容」。休整期自动显示本人的棋盘、朝向、精锐、装备和备战区。中途进入可能只收到站位，身份同步后自动补全。感谢 [Arknights Live](https://github.com/c-x-b/arknights-live) 提供实现参考。
- **实况棋盘**　准备阶段使用「截取棋盘」，助手会先记录已展开的商店，再收起商店识别棋盘。实况模式可查看叠层统计，在「战术顾问」中点击「生成建议」读取本人阵容、金币、商店等级和在售卡牌。免费刷新次数暂未确认。

<details>
<summary>展开查看阵容模拟与模板管理</summary>

### 完整地图

同一张棋盘上查看干员朝向、已激活的盟约和本回合叠层上限。

![阵容模拟界面，左侧为盟约与叠层，中间为棋盘和备战区，右侧为装备](docs/readme-board.png)

### 模板管理

场上干员按棋盘顺序排列，头像边框表示阶数。备战干员随模板保存，列表只展示上场成员。

![管理模板窗口，按场上干员头像和阵容名称区分模板](docs/readme-templates.png)

</details>

## 实况与推荐

局内辅助左侧显示开局分析，右侧依次显示场面分析和本局推荐。「叠层统计」可展开查看各盟约的层数、人数和激活状态，以及已穿戴与未穿戴装备。最终结算和手动停止都会清空本局实况、禁用、推荐与目标，小队规划器草稿会保留。

休整期在已确认地图、身份和回合后，助手将场上和备战区干员一并纳入叠层站位计算。下拉框可选择无额外优先、投资人优先、远见优先或奇迹优先。点击「叠层推荐」对照实况。默认开启「智能均衡」，按本回合敌人预览估计接敌情况和可获得层数，并考虑调整人数。没有预览时标明普通回合模板估算。取消勾选可优先追求理论叠层上限。自动同步需要 Windows 和 Npcap。没有监听条件时仍可使用截图和手动模拟。

## 常用操作

| 想做什么 | 怎么操作 |
| --- | --- |
| 只看某个盟约的干员 | 双击盟约，筛选干员池 |
| 保存或修改阵容 | 在棋盘按 `Ctrl + S`，首次保存时命名 |
| 在另一张地图复用阵形 | 选择模板，悬浮预览时按 `Ctrl + R` 旋转、`Ctrl + F` 翻转，单击放置 |
| 取消放置 | 右键或按 `Esc` |
| 找回之前的阵容 | 打开「设置 → 管理模板」，按场上干员头像和名称查找 |

## 可选功能

- [场面识别配置](docs/scene.md)　可在本机接入流形终端。流形程序与模型需单独准备，未配置时使用助手自带的本地识别流程。
- [AlphaArk 站位评分](docs/tactics.md#本地站位服务)　均衡站位和 AlphaArk 复选需要额外启动本地服务。模型权重仅限非商业用途。

桌面版会在程序目录的 `config` 中保存设置、模板和本地记录。新版通过文件索引核对变更，支持跳过中间版本更新。手动迁移时请保留 `config` 目录。

## 开发与致谢

[从源码运行与构建](desktop/README.md) · [MaaFramework 入口](docs/maa.md) · [游戏数据说明](docs/data.md)

项目基于 [MaaPracticeBoilerplate](https://github.com/MaaXYZ/MaaPracticeBoilerplate) 构建。感谢 [MaaFramework](https://github.com/MaaXYZ/MaaFramework)、[Avalonia](https://github.com/AvaloniaUI/Avalonia)、[AlphaArk](https://github.com/Archettto/alpha-ark)、流形终端、PRTS 阵容广场以及分享阵容的玩家。

本项目是玩家制作的非官方工具。项目代码采用 [MIT 许可](LICENSE)，游戏素材与第三方资源的权利归各自权利人所有。
