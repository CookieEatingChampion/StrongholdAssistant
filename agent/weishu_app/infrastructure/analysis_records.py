"""本局分析记录的 JSON 读写。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .paths import APP_DIR, FROZEN, INSTALL_DIR, config_file


def records_file() -> str:
    old_base = Path(INSTALL_DIR) if FROZEN else Path(APP_DIR) / "debug"
    path = config_file("analysis_records.json", legacy=old_base / "analysis_records.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def load_records() -> list[dict]:
    path = records_file()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_record(record: dict) -> None:
    records = load_records()
    records.append(record)
    records.sort(key=lambda r: r.get("time", ""), reverse=True)
    with open(records_file(), "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=1)
