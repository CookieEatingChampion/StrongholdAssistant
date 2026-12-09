# StrongholdAssistant 桌面前端

双击 start-desktop.cmd 从源码启动。开发版需要 .NET 10 SDK、.venv 和现有赛季数据。发布版请完整解压 StrongholdAssistant-Windows.zip，再打开 StrongholdAssistant.exe。压缩包内含 .NET、Python、OCR 与 MaaFramework 运行文件。

## 使用

- 阵容模拟的左侧是盟约，中间是棋盘，右侧是装备，下方是干员池。
- 简易模式双击干员上场，也支持点击选中后放置或直接拖入。点击已上场的干员或右键棋位可编辑，精锐显示金边。
- 双击盟约筛选干员池，切换主、副盟约会清除另一类筛选。点击干员头像旁的星标可管理偏好。
- 完整地图拖放后进入朝向预览，拖动选择方向并松开确认。拖出中心后再拖回中心可取消，右键和 Esc 也可取消。装备按等阶分组，可拖到干员身上，或选中干员后点击装备。干员名和装备名默认隐藏，可分别显示。叠层明细沿用原 Python 规则。
- 开局分析可导入截图、拖入截图或使用设置里的截图设备。识别成功会应用禁用和地图，手动调整后可以重新应用。历史记录沿用原格式。
- 高亮干员使用当前阵容和偏好名单，仍在游戏窗上显示框。推荐页提供模板，后续可单独重构。

## 本机配置

源码版在项目根目录的 `config` 保存设置、偏好干员、自定义阵容和开局历史。Windows 分发版使用 `StrongholdAssistant.exe` 旁边的 `config`。更新分发版时可把此目录复制到新版本，或将环境变量 `STRONGHOLD_CONFIG_DIR` 指向共用目录。旧版设置和阵容会在首次读取时复制过来。

## 构建

在 PowerShell 运行 desktop/build.ps1。新分发包按时间戳写到 desktop/dist 下。旧 PySide6 工作台可从 agent/legacy_desktop.py 运行。
