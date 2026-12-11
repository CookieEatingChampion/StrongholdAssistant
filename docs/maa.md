# MaaFramework 运行说明

项目接口位于 `assets/interface.json`，任务流水线位于 `assets/resource/pipeline/opening.json`。本地启动脚本 `tools/launch.py` 将配置复制到 MFAAvalonia 目录，并为开局识别任务填入当前虚拟环境的 Python 路径。

在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools/launch.py
```

在通用 UI 中选择「模拟器 ADB」或「明日方舟 PC」，添加并勾选「识别开局」任务，再启动。报告保存在运行目录的 `preview-output/latest-opening.html` 和 `latest-opening.json`。

本地样例验证：`.\.venv\Scripts\python.exe tools/launch.py --sample`。样例截图需要预先存放在 `assets/samples/ban_view2.jpg`。

## GitHub 发版

`v1.0.0` 已存在；修复后的工作流从 `v1.0.1` 开始使用。先将版本号同步到 `assets/interface.json`、`pyproject.toml` 和 `desktop/StrongholdAssistant.Desktop.csproj`，提交并推送 `main`，再在同一提交创建并推送新 tag：

```powershell
git tag -a v1.0.1 -m "StrongholdAssistant v1.0.1"
git push origin v1.0.1
```

`.github/workflows/install.yml` 会构建六种 Maa 平台/架构组合（Windows、macOS、Linux × x64、arm64），另构建独立桌面版 Windows x64。所有任务成功后才创建同一个 GitHub Release，标题为 `StrongholdAssistant v1.0.1`，并上传七个 ZIP。单纯推送 `main` 不会重新运行旧 tag 的发版工作流；旧版 `v1.0.0` 的失败可在 Actions 中单独重试。
