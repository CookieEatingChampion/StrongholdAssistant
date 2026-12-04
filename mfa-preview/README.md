# StrongholdAssistant · MFAAvalonia 试用

试用入口沿用现有开局识别逻辑。MFAAvalonia 负责选择设备、截取画面和执行任务，Python 输出禁用盟约、Boss、地图和特训结果。现有工作台从 `app/main.py` 或原 EXE 启动。

在 `weishu` 目录执行以下命令。首次运行会从官方 Releases 下载并校验 MFAAvalonia Windows x64 包。本机需要 .NET 10 Runtime 和现有的 `app/.venv`。

```powershell
.\app\.venv\Scripts\python.exe .\mfa-preview\launch.py --sample
```

也可以双击 `start-preview.cmd` 直接打开试用版。

- 在 MFAAvalonia 里选择「模拟器 ADB」或「明日方舟 PC」，再选择对应设备。先勾选「截图测试」，启动后到 `debug/screencap` 看截到的画面。
- 在游戏中打开禁用盟约页面，再运行「识别开局」。到 `.tools/StrongholdAssistant-MFAA-v2.16.6` 的试用程序目录下打开 `preview-output/latest-opening.html`。同目录下的 JSON 可以供其他工具读取。
- `--sample` 会在打开窗口前，用仓库现有的截图生成一份同格式报告，方便离线比较。

配置和日志存放在独立的试用目录。试用任务仅截取并识别画面，棋盘和阵容操作入口仍在现有工作台。
