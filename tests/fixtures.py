"""SQLite 测试库各自使用独立文件。"""
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from weishu_app.infrastructure.paths import APP_DIR


@contextmanager
def temporary_database():
    folder = Path(APP_DIR) / "debug"
    folder.mkdir(exist_ok=True)
    path = folder / f"test-recommendations-{uuid4().hex}.sqlite"
    try:
        yield str(path)
    finally:
        path.unlink(missing_ok=True)
