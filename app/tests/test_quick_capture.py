"""无头验证开局分析的快捷截图流程。"""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog

from uuid import uuid4

from weishu_app.infrastructure import adb_capture, capture_devices, ocr, opening_ocr
from weishu_app.infrastructure.ban_image import failed_bans
from weishu_app.infrastructure.paths import APP_DIR
from weishu_app.infrastructure.workbench_settings import WorkbenchSettings
from weishu_app.presentation.main_window import APP_QSS, MainWindow


def wait_for(predicate) -> None:
    if predicate():
        return
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    timeout = QTimer(singleShot=True)
    timeout.timeout.connect(loop.quit)
    poll.start(20)
    timeout.start(15000)
    loop.exec()
    assert predicate(), "等待后台截图或识别结果超时"


def main() -> None:
    in_foreground = adb_capture._arknights_in_foreground
    arknights = "mResumedActivity: ActivityRecord{abc u0 com.hypergryph.arknights.bilibili/.MainActivity t5}"
    launcher = "topResumedActivity=ActivityRecord{abc u0 app.lawnchair/.LawnchairLauncher t6}"
    assert in_foreground(arknights)
    assert not in_foreground(f"{launcher}\n{arknights}")

    app = QApplication([])
    app.setStyleSheet(APP_QSS)
    test_path = Path(APP_DIR) / "debug" / f"test-workbench-{uuid4().hex}.ini"
    window = MainWindow(settings=WorkbenchSettings(test_path))
    window.show()
    window._switch(1)
    app.processEvents()
    assert window.size() == window.minimumSize()
    page = window.analysis

    fixture = str(Path(APP_DIR) / "debug" / "screenshot" / "ban_view2.jpg")
    with patch.object(capture_devices, "capture_arknights", side_effect=RuntimeError("明日方舟未在前台")) as capture:
        page.btn_capture.click()
        assert not page.btn_capture.isEnabled()
        wait_for(page.btn_capture.isEnabled)
        assert "明日方舟未在前台" in page.status.text()
        capture.assert_called_once_with(capture_devices.CaptureDevice.MUMU, wait_for_foreground=True)

    frame = QImage(fixture)
    assert not frame.isNull()
    settings_page = window.settings_page
    with patch.object(capture_devices, "capture_arknights", side_effect=RuntimeError("无法连接测试设备")):
        settings_page.test_capture.click()
        wait_for(settings_page.test_capture.isEnabled)
        assert "无法连接测试设备" in settings_page.capture_status.text()
    with patch.object(capture_devices, "capture_arknights", return_value=frame) as capture:
        settings_page.test_capture.click()
        wait_for(settings_page.test_capture.isEnabled)
        capture.assert_called_once_with(capture_devices.CaptureDevice.MUMU, require_game=False,
                                        wait_for_foreground=True)
        previews = settings_page.findChildren(QDialog)
        assert "截图成功" in settings_page.capture_status.text() and previews[-1].isVisible()
        previews[-1].close()

    ready, reason = ocr.models_ready()
    if ready:
        with patch.object(capture_devices, "capture_arknights", return_value=frame):
            page.btn_capture.click()
            wait_for(lambda: page.btn_ocr.isEnabled())
            assert page.lbl_shot.text() == "MuMu ADB 截图"
            assert "识别失败" not in page.status.text(), page.status.text()
            assert page.banned_bonds() == {
                "炎", "谢拉格", "阿戈尔", "卡西米尔", "莱塔尼亚",
                "精准", "迅捷", "奇迹", "突袭", "聚合",
            }
            assert page._selected_boss()["name"] == "假想敌：铳"
            sim = window.sim
            assert sim.cb_stage.currentData() == "act3autochess_m03"
            banned = next(op for op in page.result["banned"] if op.main and len(op.main) == 1)
            banned_card = sim.pool.cards[banned.charId]
            assert banned_card.banned_reason
            sim.btn_simple.click()
            assert not sim.board.place(banned.charId, 0, 0)
            assert not sim.board.place_bench(banned.charId, 0)
            still_usable = next(op for group in page.result["by_bond"].values() for op in group)
            assert sim.board.place(still_usable.charId, 0, 0)
            sim.btn_full_map.click()
            assert sim.board.field.stage_id == "act3autochess_m03"
            assert banned.charId in sim.board.banned_ids
            page.clear_bonds()
            assert not sim.board.banned_ids and not banned_card.banned_reason
    else:
        print(f"跳过真实 OCR 联动：{reason}")

    # 手动选图可以覆盖上一项尚未完成的快捷截图。
    with patch.object(capture_devices, "capture_arknights", return_value=frame), patch.object(
        opening_ocr, "recognize_opening",
        return_value=opening_ocr.OpeningRecognition(failed_bans("测试"), [], []),
    ):
        page.btn_capture.click()
        page.set_shot(fixture)
        wait_for(lambda: page.btn_ocr.isEnabled())
        assert page.shot_path == fixture
    assert page._ocr_pool.waitForDone(5000)
    window.close()
    print("最小启动尺寸、快捷截图和手动截图切换测试通过")


if __name__ == "__main__":
    main()
