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

重大更新验证通过后，同步提升 `desktop/StrongholdAssistant.Desktop.csproj`、`assets/interface.json` 和 `pyproject.toml` 的版本并推送到 main。桌面项目中的三段式版本号必须高于推送前版本和现有最高稳定标签。普通提交和拉取请求不会自动创建正式版。

`.github/workflows/install.yml` 构建六种 Maa 平台包及 Windows x64 桌面版，成功后签署更新清单并在本次提交创建对应的 v 标签和 GitHub Release。不要同时手动推送相同标签。失败时检查 Actions 日志，修复后重试原工作流或发布更高版本。仍支持单独推送版本标签的手动发版方式。
