# StrongholdAssistant

基于 [MaaPracticeBoilerplate](https://github.com/MaaXYZ/MaaPracticeBoilerplate) 的卫戍协议辅助项目。默认桌面程序位于 `desktop/`，MaaFramework 配置位于 `assets/`，共用 Python 业务逻辑位于 `agent/weishu_app/`。

## 站位与叠层

极限叠层可离线使用。AlphaArk 与均衡站位使用 [Archettto 的 AlphaArk](https://github.com/Archettto/alpha-ark)。发行包附带站位映射数据。新电脑安装 64 位 Python 3.11–3.13 后，双击 `tools/AlphaArk.cmd` 同步并启动本地服务。模型权重仅限非商业用途，详见[安装与署名](docs/tactics.md#本地站位服务)。

## 目录

```text
agent/                 Python 业务逻辑与 Maa 入口
assets/interface.json  Maa 通用界面配置
assets/resource/       Maa 流水线
assets/data/           运行时数据
desktop/               Avalonia 桌面程序与打包脚本
deps/tools/            模板 Schema
tests/                 Python 回归测试
tools/                 数据生产、模板校验与安装脚本
```

源码运行 Avalonia 桌面程序：`desktop/start-desktop.cmd`。构建 Windows 分发版：`desktop/build.ps1`。本地 Maa 通用界面：`.\.venv\Scripts\python.exe tools/launch.py`。

详见 [桌面说明](desktop/README.md)、[Maa 说明](docs/maa.md)和[数据说明](docs/data.md)。
