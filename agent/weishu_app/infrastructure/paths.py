"""源码和 PyInstaller 分发版的路径约定。"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from shutil import copyfile
from uuid import uuid4


APP_NAME = "StrongholdAssistant"

# EXE 的资源位于 _internal，用户记录和阵容库可写在 EXE 旁。
APP_DIR = str(Path(__file__).resolve().parents[3])
FROZEN = getattr(sys, "frozen", False)
INSTALL_DIR = os.path.dirname(sys.executable) if FROZEN else APP_DIR
RESOURCE_DIR = getattr(sys, "_MEIPASS", INSTALL_DIR) if FROZEN else APP_DIR
DATA = os.path.join(RESOURCE_DIR, "assets", "data")
ASSETS = os.path.join(RESOURCE_DIR, "assets")


def config_dir() -> Path:
    if override := os.environ.get("STRONGHOLD_CONFIG_DIR"):
        return Path(override).expanduser().resolve()
    if not FROZEN:
        return Path(APP_DIR) / "config"
    install = Path(INSTALL_DIR)
    # Avalonia 的 Python 后端位于主程序下的 backend 文件夹。
    if Path(sys.executable).stem.casefold() == "strongholdworker" and install.name == "backend":
        install = install.parent
    return install / "config"


def legacy_config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "WeishuSimulator"


def config_file(name: str, *, legacy: Path | None = None) -> Path:
    target = config_dir() / name
    legacy = legacy if legacy is not None else legacy_config_dir() / name
    if target.exists() or not legacy.is_file():
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        copyfile(legacy, temp)
        if not target.exists():
            try:
                temp.rename(target)
            except FileExistsError:
                pass
    finally:
        temp.unlink(missing_ok=True)
    return target
