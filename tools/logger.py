# -*- coding: utf-8 -*-
"""工具脚本共用的轻量日志。

同时输出到控制台和 ``app/debug/log/<name>.log``，带时间戳与级别；
不依赖第三方库，也不会因为 Windows 控制台是 GBK 而在打印 ✓ / 中文时中断。

用法::

    from logger import Logger

    log = Logger("fetch_refs")
    log.step("开始下载")
    log.info("已下载 3 张")
    log.warning("跳过已存在的文件")
    log.error("某张图下载失败")

    # 需要单独指定目录/级别时
    log = Logger("build", level="DEBUG", log_dir=r"E:\\tmp\\logs", console=False)
"""
from __future__ import annotations

import os
import sys
import threading
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_LOG_DIR = os.path.join(ROOT, "app", "debug", "log")


class Logger:
    """极简日志器：控制台 + 文件双写，线程安全。"""

    LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}

    def __init__(self, name: str = "tools", level: str = "INFO",
                 log_dir: str | None = None, console: bool = True) -> None:
        self.name = name
        self.level = level.upper()
        if self.level not in self.LEVELS:
            raise ValueError(f"未知日志级别：{level}")
        self.console = console
        self.log_dir = log_dir or DEFAULT_LOG_DIR
        os.makedirs(self.log_dir, exist_ok=True)
        self.path = os.path.join(self.log_dir, f"{name}.log")
        self._lock = threading.Lock()

    # ---------------- 输出 ----------------
    def _write(self, level: str, message: str) -> None:
        if self.LEVELS[level] < self.LEVELS[self.level]:
            return
        now = datetime.now()
        line = f"[{now:%Y-%m-%d %H:%M:%S}] [{level}] {message}"
        short = f"[{now:%H:%M:%S}] [{level}] {message}"
        with self._lock:
            if self.console:
                try:
                    print(short, flush=True)
                except UnicodeEncodeError:          # GBK 控制台兜底
                    enc = sys.stdout.encoding or "utf-8"
                    print(short.encode(enc, "replace").decode(enc, "replace"), flush=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    # ---------------- 级别 ----------------
    def debug(self, message: str) -> None:
        self._write("DEBUG", message)

    def info(self, message: str) -> None:
        self._write("INFO", message)

    def warning(self, message: str) -> None:
        self._write("WARN", message)

    warn = warning

    def error(self, message: str) -> None:
        self._write("ERROR", message)

    def step(self, title: str) -> None:
        """打一条分节标题，方便在长日志里定位。"""
        self._write("INFO", f"===== {title} =====")


def get_logger(name: str = "tools", **kwargs) -> Logger:
    """便捷入口，等价于 ``Logger(name, **kwargs)``。"""
    return Logger(name, **kwargs)


__all__ = ["Logger", "get_logger", "DEFAULT_LOG_DIR"]
