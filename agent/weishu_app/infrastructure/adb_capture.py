"""用各模拟器自己的 ADB 连接明日方舟，再交给 Maa 截图。"""
from __future__ import annotations

import logging
import os
import re
import socket
import subprocess
from pathlib import Path
from time import monotonic

from PySide6.QtGui import QImage

from .maa_runtime import CaptureReader, GameNotForeground, capture_image, prepare_maa


_ARKNIGHTS_ACTIVITY = re.compile(r"\b[\w.]+\.arknights(?:\.[\w.]+)?/", re.IGNORECASE)
_LOOPBACK = re.compile(r"(?:127\.0\.0\.1|localhost):(\d+)", re.IGNORECASE)
_MUMU_DEFAULT_PORTS = (16384, 16385)
_LOG = logging.getLogger("stronghold.capture")


def _tool_in(location: str, tools: tuple[str, ...]) -> Path | None:
    location = os.path.expandvars(location).strip().strip('"')
    if not location:
        return None
    for relative in tools:
        path = Path(location) / relative
        if path.is_file():
            return path
    return None


def _installed_tool(names: tuple[str, ...], tools: tuple[str, ...],
                    install_keys: tuple[str, ...] = ()) -> Path | None:
    try:
        import winreg
    except ImportError:
        return None

    uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive, view in (
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
        (winreg.HKEY_CURRENT_USER, 0),
    ):
        access = winreg.KEY_READ | view
        for key in install_keys:
            try:
                with winreg.OpenKey(hive, key, access=access) as entry:
                    location, _ = winreg.QueryValueEx(entry, "InstallDir")
                    tool = _tool_in(str(location), tools)
                    if tool:
                        return tool
            except OSError:
                continue
        try:
            with winreg.OpenKey(hive, uninstall, access=access) as entries:
                for i in range(winreg.QueryInfoKey(entries)[0]):
                    try:
                        with winreg.OpenKey(entries, winreg.EnumKey(entries, i)) as entry:
                            name, _ = winreg.QueryValueEx(entry, "DisplayName")
                            if not any(token in str(name).casefold() for token in names):
                                continue
                            location, _ = winreg.QueryValueEx(entry, "InstallLocation")
                    except OSError:
                        continue
                    tool = _tool_in(str(location), tools)
                    if tool:
                        return tool
        except OSError:
            continue
    return None


def _arknights_in_foreground(activities: str) -> bool:
    lines = [line.strip() for line in activities.splitlines()]
    resumed = [line for line in lines if line.startswith("topResumedActivity=")]
    if not resumed:
        resumed = [line for line in lines if line.startswith(("mResumedActivity", "ResumedActivity:"))]
    return any(_ARKNIGHTS_ACTIVITY.search(line) for line in resumed)


def capture_mumu(*, require_game: bool = True) -> QImage:
    return connect_mumu(require_game=require_game)[0]


def connect_mumu(*, require_game: bool = True, continuous: bool = False) -> tuple[QImage, CaptureReader]:
    prepare_maa()
    from maa.toolkit import Toolkit

    adb = _installed_tool(
        ("mumu", "nemu"),
        ("nx_main/adb.exe", "shell/adb.exe", "adb.exe", "vmonitor/bin/adb_server.exe"),
    )
    if adb is None:
        raise RuntimeError("未找到 MuMu 自带的 ADB，请检查 MuMu 是否已安装")
    # 指定 ADB，避免把雷电等其他设备当成 MuMu。
    try:
        devices = Toolkit.find_adb_devices(adb)
    except (OSError, RuntimeError) as error:
        _LOG.info("MuMu ADB 设备列表读取失败，将检查常用端口 · %s", error)
        devices = []
    targets = [(device.address, device.config) for device in devices
               if _is_mumu_address(device.address) or "mumu" in (device.config.get("extras") or {})]
    known_ports = {int(match[1]) for address, _ in targets if (match := _LOOPBACK.fullmatch(address))}
    for port in _MUMU_DEFAULT_PORTS:
        if port not in known_ports and _local_port_open(port):
            targets.append((f"127.0.0.1:{port}", {}))
    return _connect_adb(adb, targets, "MuMu", require_game=require_game, continuous=continuous)


def _local_port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=.18):
            return True
    except OSError:
        return False


def _is_mumu_address(address: str) -> bool:
    match = _LOOPBACK.fullmatch(address)
    if not match:
        return False
    port = int(match[1])
    return port == 7555 or (16384 <= port <= 65535 and (port - 16384) % 32 in (0, 1))


def _ldplayer_addresses(instances: str) -> list[str]:
    addresses = []
    for line in instances.splitlines():
        fields = line.split(",", 1)
        if len(fields) != 2 or not fields[0].strip().isdigit():
            continue
        details = fields[1].rsplit(",", 5)
        port = 5555 + 2 * int(fields[0])
        if len(details) == 6 and details[3].strip() == "1" and port <= 65535:
            addresses.append(f"127.0.0.1:{port}")
    return addresses


def capture_ldplayer(*, require_game: bool = True) -> QImage:
    return connect_ldplayer(require_game=require_game)[0]


def connect_ldplayer(*, require_game: bool = True, continuous: bool = False) -> tuple[QImage, CaptureReader]:
    install_keys = (r"Software\leidian\LDPlayer9", r"Software\XuanZhi\LDPlayer14")
    console = _installed_tool(("ldplayer", "leidian", "雷电"), ("ldconsole.exe", "dnconsole.exe"), install_keys)
    if console is None or not (console.parent / "adb.exe").is_file():
        raise RuntimeError("未找到雷电模拟器的控制台或 ADB，请检查雷电模拟器是否已安装")
    try:
        result = subprocess.run([str(console), "list2"], cwd=console.parent,
                                capture_output=True, timeout=5,
                                creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("无法读取雷电模拟器的运行实例") from exc
    addresses = _ldplayer_addresses(result.stdout.decode("utf-8", errors="replace"))
    return _connect_adb(console.parent / "adb.exe", [(address, {}) for address in addresses],
                        "雷电模拟器", require_game=require_game, continuous=continuous)


def _connect_adb(adb_path: Path, targets: list[tuple[str, dict]], name: str, *,
                 require_game: bool, continuous: bool) -> tuple[QImage, CaptureReader]:
    if not targets:
        raise RuntimeError(f"未找到{name}的运行实例，请启动模拟器并开启 ADB 本地连接")
    prepare_maa()
    from maa.controller import AdbController
    from maa.define import MaaAdbInputMethodEnum, MaaAdbScreencapMethodEnum

    methods = MaaAdbScreencapMethodEnum
    screencap = methods.Encode
    if continuous:
        screencap |= methods.RawWithGzip | methods.EmulatorExtras

    def open_device(address: str, config: dict) -> tuple[QImage, CaptureReader]:
        _LOG.info("正在连接 %s ADB · %s", name, address)
        adb = AdbController(
            adb_path, address,
            screencap_methods=screencap,
            input_methods=MaaAdbInputMethodEnum.AdbShell,
            config=config,
        )
        if not adb.set_screenshot_use_raw_size(True):
            raise RuntimeError("无法启用原始分辨率截图")
        if not adb.post_connection().wait().succeeded:
            raise RuntimeError("ADB 连接失败，请检查模拟器的 ADB 本地连接设置")

        last_verified = None

        def read(check_game: bool, _wait_for_foreground: bool) -> QImage:
            nonlocal last_verified
            if check_game and (last_verified is None or monotonic() - last_verified >= 3):
                foreground = adb.post_shell("dumpsys activity activities", timeout=3000).wait()
                if not foreground.succeeded:
                    raise RuntimeError("无法确认模拟器内当前打开的应用")
                if not _arknights_in_foreground(foreground.get()):
                    raise GameNotForeground("当前安卓画面不是明日方舟，请在模拟器内进入游戏")
                last_verified = monotonic()
            return capture_image(adb)

        def collapse_shop(x, y):
            # Bypass the screenshot verification cache immediately before input.
            foreground = adb.post_shell("dumpsys activity activities", timeout=3000).wait()
            if not foreground.succeeded or not _arknights_in_foreground(foreground.get()):
                raise GameNotForeground("模拟器前台已切换，未收起商店")
            if not adb.post_click(x, y).wait().succeeded:
                raise RuntimeError("模拟器收起商店操作失败")

        read.collapse_shop = collapse_shop
        return read(require_game, False), read

    errors = []
    for address, config in targets:
        try:
            frame, reader = open_device(address, config)
            _LOG.info("%s ADB 已连接 %s · %d × %d", name, address, frame.width(), frame.height())
            return frame, reader
        except (OSError, RuntimeError) as exc:
            errors.append(f"{address}：{exc}")
    raise RuntimeError("；".join(errors))
