# Worker subprocess for the native Avalonia desktop distribution.
from pathlib import Path
import importlib.util

from PyInstaller.utils.hooks import collect_submodules, collect_dynamic_libs

desktop = Path(SPECPATH)
root = desktop.parent
agent = root / "agent"
datas = [(str(root / "assets"), "assets"), (str(desktop / "feedback.html"), ".")]

maa_keep = {
    "MaaFramework.dll", "MaaUtils.dll", "MaaCustomControlUnit.dll", "MaaToolkit.dll",
    "MaaAdbControlUnit.dll", "MaaWin32ControlUnit.dll", "onnxruntime_maa.dll",
    "opencv_world4_maa.dll", "fastdeploy_ppocr_maa.dll",
}
maa = importlib.util.find_spec("maa")
maa_bin = Path(maa.origin).parent / "bin"
for name in sorted(maa_keep):
    file = maa_bin / name
    if file.is_file():
        datas.append((str(file), "maa/bin"))

a = Analysis(
    [str(desktop / "game_bridge.py")],
    pathex=[str(agent), str(desktop)],
    datas=datas,
    binaries=collect_dynamic_libs("ortools") + collect_dynamic_libs("onnxruntime"),
    hiddenimports=collect_submodules("maa"),
    excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork"],
)
# Use Windows ICU. PyInstaller can discover an incompatible ICU on PATH.
a.binaries = [entry for entry in a.binaries
              if Path(entry[0]).name.lower() not in {"icuuc.dll", "icudt78.dll"}]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="StrongholdWorker",
          console=True, debug=False)
coll = COLLECT(exe, a.binaries, a.datas, name="backend", upx=False)
