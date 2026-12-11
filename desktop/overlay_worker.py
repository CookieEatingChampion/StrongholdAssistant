"""Keep screenshots and the game-window overlay in one worker process."""
from __future__ import annotations

import json
import sys
from threading import Thread

from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QWidget

from runtime_services import handle_runtime
from weishu_app.infrastructure.capture_devices import CAPTURE_SESSION, CaptureDevice
from weishu_app.infrastructure.maa_runtime import prepare_maa
from weishu_app.presentation.shop_highlight import ShopHighlight


def main(game) -> None:
    # Maa imports NumPy. Initialize on the Python main thread before Qt starts its pool.
    prepare_maa()
    import maa  # noqa: F401

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    owner = QWidget()

    class Channel(QObject):
        message = Signal(str)
        reply = Signal(object)
        closed = Signal()

        def __init__(self) -> None:
            super().__init__(owner)
            self.device = CaptureDevice.MUMU
            self.targets: frozenset[str] = frozenset()
            self.captures = QThreadPool(self)
            self.captures.setMaxThreadCount(1)
            self.overlay = ShopHighlight(owner, lambda: self.device, lambda: self.targets,
                                         {op.charId: op.name for op in game.operators.values()})
            self.overlay.status_changed.connect(self.report)
            self.overlay.shop_recognized.connect(
                lambda text: self.report({"event": "shop_recognized", "text": text}))
            self.overlay.stalled.connect(
                lambda: self.report({"fatal": "商店截图或文字识别 24 秒未返回"}))
            self.message.connect(self.receive)
            self.reply.connect(self.report)
            self.closed.connect(self.stop)

        def report(self, message) -> None:
            sys.stdout.buffer.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()

        @Slot(str)
        def receive(self, line: str) -> None:
            request = json.loads(line)
            if request.get("action") in ("capture", "recognize", "warmup"):
                self.captures.start(lambda: self.capture(request))
                return

            device = CaptureDevice(request["device"])
            changed = device != self.device
            self.device = device
            self.targets = frozenset(request["targets"])
            if request.get("enabled", True):
                if changed or not self.overlay.running:
                    self.overlay.set_running(True)
            elif self.overlay.running:
                self.overlay.set_running(False)

        def capture(self, request: dict) -> None:
            response = {"id": request["id"]}
            try:
                if request["action"] == "warmup":
                    response["result"] = self.warmup(request)
                else:
                    response["result"] = handle_runtime(game, request)
            except Exception as error:
                response["error"] = str(error)
            self.reply.emit(response)

        def warmup(self, request: dict) -> dict:
            from weishu_app.infrastructure.capture_devices import capture_arknights
            from weishu_app.infrastructure.ocr import _engine

            device_error = ""
            if request.get("connect"):
                try:
                    capture_arknights(CaptureDevice(request["device"]), require_game=False)
                except Exception as error:
                    device_error = str(error)
            ocr_error = ""
            try:
                _engine()
            except Exception as error:
                ocr_error = str(error)
            return {"connected": bool(request.get("connect")) and not device_error,
                    "deviceError": device_error, "ocrReady": not ocr_error,
                    "ocrError": ocr_error}

        @Slot()
        def stop(self) -> None:
            if self.overlay.running:
                self.overlay.set_running(False)
            if self.overlay.background_active() or self.captures.activeThreadCount():
                QTimer.singleShot(100, self.stop)
            else:
                CAPTURE_SESSION.close("截图服务退出")
                app.quit()

    channel = Channel()

    def listen() -> None:
        try:
            for line in sys.stdin.buffer:
                channel.message.emit(line.decode("utf-8"))
        finally:
            channel.closed.emit()

    Thread(target=listen, daemon=True).start()
    app.exec()
