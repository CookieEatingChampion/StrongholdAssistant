"""源码和 PyInstaller 分发版的路径约定。"""
from __future__ import annotations

import os
import sys
from pathlib import Path


APP_NAME = "StrongholdAssistant"

# EXE 的资源位于 _internal，用户记录和阵容库可写在 EXE 旁。
APP_DIR = str(Path(__file__).resolve().parents[2])
FROZEN = getattr(sys, "frozen", False)
INSTALL_DIR = os.path.dirname(sys.executable) if FROZEN else APP_DIR
RESOURCE_DIR = getattr(sys, "_MEIPASS", INSTALL_DIR) if FROZEN else APP_DIR
DATA = os.path.join(RESOURCE_DIR, "data")
ASSETS = os.path.join(RESOURCE_DIR, "assets")
