# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（onedir，已做过瘦身）。

    cd weishu/app
    python -m PyInstaller --noconfirm --clean app.spec

产物：app/dist/StrongholdAssistant/StrongholdAssistant.exe（旁边是 _internal/，整个文件夹一起分发）
"""
import os
import importlib.util

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(SPECPATH)
APP_NAME = "StrongholdAssistant"

# 只带运行时要用的数据：整包 data/ 会把 cache（35MB）、ref（18MB）、preview（10MB）全塞进去
datas = [
    (os.path.join(ROOT, "data"), "data"),       # 运行时数据与本地推荐库
    (os.path.join(ROOT, "assets"), "assets"),   # 头像 / 装备图标 / 场地图截图 / OCR 模型
]

# maafw 的 DLL 按需加载，显式收集 OCR 和 ADB 截图所需的组件。
MAA_KEEP = {
    "MaaFramework.dll", "MaaUtils.dll", "MaaCustomControlUnit.dll",
    "MaaToolkit.dll", "MaaAdbControlUnit.dll", "MaaWin32ControlUnit.dll",
    "onnxruntime_maa.dll", "opencv_world4_maa.dll", "fastdeploy_ppocr_maa.dll",
}
hiddenimports = collect_submodules("maa")
try:
    _maa_spec = importlib.util.find_spec("maa")
    _maa_bin = os.path.join(os.path.dirname(_maa_spec.origin), "bin") if _maa_spec else ""
    if _maa_bin and os.path.isdir(_maa_bin):
        for _name in sorted(os.listdir(_maa_bin)):
            if _name in MAA_KEEP:
                datas.append((os.path.join(_maa_bin, _name), "maa/bin"))
except Exception as _e:          # 没装 maafw 时也能打包，只是 OCR 不可用
    print("跳过 maafw DLL 收集：", _e)

# PySide6 会拖进一堆用不到的模块
excludes = [
    "tkinter", "unittest", "pydoc_data", "test",
    "PySide6.QtNetwork",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickWidgets",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtSerialPort",
    "PySide6.QtSensors", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtOpenGL",
]

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# --- 瘦身：软件 OpenGL 回退（19.7MB，Widgets 应用用不到）
a.binaries = [b for b in a.binaries if not b[0].lower().endswith("opengl32sw.dll")]
# PyInstaller 可能从 PATH 误收集 Poppler 的 ICU 78；Qt6Core 在此机器上使用
# Windows 自带的 icuuc.dll。混入 ICU 78 会使 QtGui 导入时报“找不到指定的程序”。
a.binaries = [b for b in a.binaries
              if os.path.basename(b[0]).lower() not in ("icuuc.dll", "icudt78.dll")]
# --- 瘦身：Qt 自带翻译（6.7MB，界面文案全是自己的）
a.datas = [d for d in a.datas if "pyside6\\translations" not in d[0].lower()
           and "pyside6/translations" not in d[0].lower()]
# --- 瘦身：多余的 OpenSSL 副本（PySide6 同时带了 -x64 与不带后缀两份）
seen = set()
uniq = []
for b in a.binaries:
    key = os.path.basename(b[0]).lower()
    if key in ("libcrypto-3.dll", "libssl-3.dll") and key not in seen:
        continue                     # 丢掉不带后缀的那一份，保留 -x64
    seen.add(key)
    uniq.append(b)
a.binaries = uniq

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    strip=False,
    upx=False,
    console=False,          # 不弹黑框；排查崩溃时临时改 True
    icon=os.path.join(ROOT, "assets", "chibi-portrait-icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
