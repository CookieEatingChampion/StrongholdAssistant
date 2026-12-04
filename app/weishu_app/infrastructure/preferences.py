"""本机用户的干员偏好。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4


def preferences_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "WeishuSimulator" / "preferences.json"


def load_preferred_ids(path: Path) -> frozenset[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return frozenset()
    ids = data.get("preferred_operator_ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or any(not isinstance(id_, str) for id_ in ids):
        raise ValueError("偏好文件的干员 ID 列表格式有误")
    return frozenset(ids)


def save_preferred_ids(path: Path, ids: frozenset[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        data = json.dumps({"preferred_operator_ids": sorted(ids)}, indent=2, ensure_ascii=False)
        temp.write_text(data + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
