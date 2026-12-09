# -*- coding: utf-8 -*-
r"""StrongholdAssistant · 卫戍协议阵容工作台

桌面入口：选择解释器、处理诊断参数并启动 PySide6 主窗口。

运行：
    cd StrongholdAssistant
    .\.venv\Scripts\python agent/legacy_desktop.py

截图（无窗口，用于自检，默认存到 debug/pic/）：
    .\.venv\Scripts\python agent/legacy_desktop.py --shot --demo
    .\.venv\Scripts\python agent/legacy_desktop.py --shot debug/pic/shot_custom.png --demo
"""
from __future__ import annotations

import json
import os
import sys

# IDE 终端中的 `python` 可能仍指向系统解释器，即使状态栏选中了 .venv。
# 源码入口统一使用项目环境；打包后的程序不走此分支。
if __name__ == "__main__" and not getattr(sys, "frozen", False):
    venv_python = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               ".venv", "Scripts", "python.exe")
    if (os.path.isfile(venv_python) and
            os.path.normcase(os.path.abspath(sys.executable)) !=
            os.path.normcase(os.path.abspath(venv_python))):
        import subprocess
        raise SystemExit(subprocess.call([venv_python, os.path.abspath(__file__),
                                          *sys.argv[1:]]))

if "--shot" in sys.argv:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from weishu_app.infrastructure.paths import APP_NAME
from weishu_app.presentation.main_window import APP_QSS, MainWindow


def main() -> int:
    # 开发/打包自检：不打开窗口，直接跑一张图的 OCR，把结果写成 JSON
    if "--ocr-test" in sys.argv:
        i = sys.argv.index("--ocr-test")
        src = sys.argv[i + 1] if len(sys.argv) > i + 1 else ""
        out = sys.argv[i + 2] if len(sys.argv) > i + 2 else os.path.join(
            "debug", "pic", "ocr_test.json")
        folder = os.path.dirname(out)
        if folder:
            os.makedirs(folder, exist_ok=True)
        try:
            from weishu_app.infrastructure.ocr import ocr_image
            lines = ocr_image(src)
            payload = {"ok": True, "lines": lines}
            code = 0
        except Exception as e:
            payload = {"ok": False, "error": str(e)}
            code = 1
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os._exit(code)

    # 开发/打包自检：禁用界面截图 -> 亮/灭判定
    if "--ban-test" in sys.argv:
        i = sys.argv.index("--ban-test")
        src = sys.argv[i + 1] if len(sys.argv) > i + 1 else ""
        out = sys.argv[i + 2] if len(sys.argv) > i + 2 else os.path.join(
            "debug", "pic", "ban_test.json")
        folder = os.path.dirname(out)
        if folder:
            os.makedirs(folder, exist_ok=True)
        try:
            from weishu_app.infrastructure.ban_image import detect_ban_view
            payload = detect_ban_view(src)
        except Exception as e:
            payload = {"ok": False, "error": str(e)}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os._exit(0 if payload.get("ok") else 1)

    if sys.platform == "win32":
        import ctypes

        set_app_id = ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = (ctypes.c_wchar_p,)
        set_app_id(APP_NAME)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    for f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
              "C:/Windows/Fonts/simhei.ttf"):
        if os.path.exists(f):
            QFontDatabase.addApplicationFont(f)
    app.setStyleSheet(APP_QSS)
    app.setFont(QFont("Microsoft YaHei", 9))
    win = MainWindow()
    app.setWindowIcon(win.windowIcon())
    win.exit_requested.connect(app.quit)
    win.show()
    page = win.sim

    if "--demo" in sys.argv:
        page.demo()
    if "--fmain" in sys.argv:
        name = sys.argv[sys.argv.index("--fmain") + 1]
        i = page.cb_main.findText(name)
        if i >= 0:
            page.cb_main.setCurrentIndex(i)
    if "--ftier" in sys.argv:
        t = int(sys.argv[sys.argv.index("--ftier") + 1])
        i = page.cb_tier.findData(t)
        if i >= 0:
            page.cb_tier.setCurrentIndex(i)
    if "--facing" in sys.argv:
        app.processEvents()
        if page.board.placements:
            cell = next(iter(page.board.placements))
            page.board._enter_facing(cell[0], cell[1], "right")
            page.board._facing_dir = "up"
    if "--names" in sys.argv:
        page.chk_names.setChecked(True)
    if "--zoom" in sys.argv:
        page.board.set_zoom(float(sys.argv[sys.argv.index("--zoom") + 1]))
    if "--page" in sys.argv:
        idx = int(sys.argv[sys.argv.index("--page") + 1])
        win.sidebar.set_index(idx)
        win._switch(idx)

    if "--shot" in sys.argv:
        i = sys.argv.index("--shot")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 and not sys.argv[i + 1].startswith("-") \
            else os.path.join("debug", "pic", "shot.png")
        folder = os.path.dirname(out)
        if folder:
            os.makedirs(folder, exist_ok=True)
        import time
        win.setMinimumSize(1100, 700)
        win.resize(1600, 900)
        for _ in range(6):
            app.processEvents()
            time.sleep(0.03)
        win.setGeometry(0, 0, 1600, 900)
        app.processEvents()
        # 截图前强制重建一次，保证布局与当前窗口尺寸一致
        page.apply_filter()
        page.equips._rebuild()
        page.board.set_zoom(page.board.cell)
        for _ in range(6):
            app.processEvents()
            time.sleep(0.03)
        win.grab().save(out)
        print("saved", out)
        if sys.stdout:
            sys.stdout.flush()
        os._exit(0)          # 截图模式直接退出，跳过 Qt 析构（frozen 下会偶发 0xC0000005）

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
