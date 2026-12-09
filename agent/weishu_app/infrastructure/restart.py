"""用原解释器或分发 EXE 重新启动桌面程序。"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment

from .paths import APP_DIR, FROZEN


def start_workbench() -> bool:
    process = QProcess()
    process.setProgram(sys.executable)
    if FROZEN:
        env = QProcessEnvironment.systemEnvironment()
        # PyInstaller 要把重启的 EXE 当成新实例，而不是旧实例的子进程。
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        process.setProcessEnvironment(env)
    else:
        process.setArguments([str(Path(APP_DIR) / "agent" / "legacy_desktop.py")])
    result = process.startDetached()
    return result[0] if isinstance(result, tuple) else result
