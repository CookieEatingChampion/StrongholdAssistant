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
