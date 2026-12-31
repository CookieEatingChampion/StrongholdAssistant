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
from weishu_app.infrastructure.shop_cards import RoundTracker, read_round, equipment_sources


def main(game) -> None:
    # Maa imports NumPy. Initialize on the Python main thread before Qt starts its pool.
    prepare_maa()
    import maa  # noqa: F401

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    owner = QWidget()

    class Channel(QObject):
        round_read = Signal(object, object)
        message = Signal(str)
        reply = Signal(object)
        closed = Signal()

        def __init__(self) -> None:
            super().__init__(owner)
            self.device = CaptureDevice.MUMU
            self.targets: frozenset[str] = frozenset()
            self.captures = QThreadPool(self)
            self.captures.setMaxThreadCount(1)
            names = {op.charId: op.name for op in game.operators.values()}
            names.update({"equip:" + e.name: e.name for e in game.equips})
            self.sources = equipment_sources(game)
            self.overlay = ShopHighlight(owner, lambda: self.device, lambda: self.targets, names)
            self.opening_id = None
            self.rounds = RoundTracker()
            self.round_busy = False
            self.latest_frame = None
            self.round_timer = QTimer(self, interval=600)
            self.round_timer.timeout.connect(self.poll_round)
            self.round_read.connect(self.accept_round)
            self.overlay.frame_ready.connect(self.remember_frame)
            self.overlay.status_changed.connect(self.report)
            self.overlay.shop_recognized.connect(
                lambda text: self.report({"event": "shop_recognized", "text": text}))
            self.overlay.stalled.connect(
                lambda: self.report({"fatal": "商店截图或文字识别 24 秒未返回"}))
            self.message.connect(self.receive)
            self.reply.connect(self.report)
            self.closed.connect(self.stop)

        def remember_frame(self, frame):
            self.latest_frame = frame

        def poll_round(self):
            if self.overlay.reverse_direct or self.overlay.preview or self.round_busy or self.captures.activeThreadCount():
                return
            device = self.device
            frame, self.latest_frame = self.latest_frame, None
            if not self.overlay.can_read_game():
                return
            if self.overlay.running and self.targets and frame is None:
                return
            self.round_busy = True

            def scan():
                number = None
                try:
                    image = frame if frame is not None else CAPTURE_SESSION.capture(device)
                    number = read_round(image)
                except (RuntimeError, OSError):
                    pass
                finally:
                    self.round_read.emit(device, number)

            self.captures.start(scan)

        def accept_round(self, device, number):
            self.round_busy = False
            previous = self.rounds.current
            if self.device == device and (current := self.rounds.observe(number)):
                self.report({"round": current})
                if previous:
                    self.overlay.shop_event("回合")

        def report(self, message) -> None:
            sys.stdout.buffer.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()

        @Slot(str)
        def receive(self, line: str) -> None:
            request = json.loads(line)
            if request.get("action") in ("reverseDirect", "reverseRelease", "reverseLocate"):
                self.overlay.reverse_direct = request["action"] == "reverseDirect"
            if request.get("action") == "shopChanged":
                self.overlay.sync_offers(request["offers"])
                return
            if request.get("action") == "cancelOpening":
                self.opening_id = None
                return
            if request.get("action") == "openingCapture":
                self.opening_id = request["id"]
                request["active"] = lambda: self.opening_id == request["id"]
            if request.get("action") == "resetRound":
                self.rounds = RoundTracker()
                self.latest_frame = None
                return
            method = request.get("pcMethod", CAPTURE_SESSION.pc_method)
            mode_changed = method != CAPTURE_SESSION.pc_method
            CAPTURE_SESSION.pc_method = method
            if mode_changed:
                self.latest_frame = None
            if request.get("action") == "warmup" and request.get("connect"):
                self.device = CaptureDevice(request["device"])
                self.round_timer.start()
            if request.get("action") in ("capture", "bountyCapture", "reverseLocate", "reverseExecute", "reverseRelease", "reverseDirect", "sceneCapture", "openingCapture", "recognize", "warmup"):
                self.captures.start(lambda: self.capture(request))
                return

            device = CaptureDevice(request["device"])
            changed = device != self.device or (device == CaptureDevice.PC and mode_changed)
            self.device = device
            if changed:
                self.latest_frame = None
                self.rounds = RoundTracker()
            if not self.round_timer.isActive():
                self.round_timer.start()
            self.overlay.set_fast(request.get("fastHighlight", False))
            targets = set(request["targets"])
            for key in request["targets"]:
                targets.update(self.sources.get(key, ()))
            self.targets = frozenset(targets)
            preview = request.get("preview", False)
            changed |= self.overlay.preview != preview
            self.overlay.preview = preview
            if request.get("enabled", True):
                self.overlay.geometry = (request.get("shopScale", 100) / 100,
                                         request.get("shopOffsetX", 0), request.get("shopOffsetY", 0))
                offers = [] if preview else request.get("offers")
                if changed or not self.overlay.running:
                    self.overlay.set_running(True, offers)
                elif offers is not None or self.overlay.direct:
                    self.overlay.sync_offers(offers)
                else:
                    self.overlay.targets_changed()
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
            self.round_timer.stop()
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
