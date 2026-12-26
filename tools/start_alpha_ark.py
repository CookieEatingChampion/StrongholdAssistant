"""Run the optional, local AlphaArk v0.3.0 placement service with verified weights."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("ALPHA_ARK_HOME", ROOT / "debug/alpha-ark")).resolve()


WEIGHTS = {
    "placement-v0.1.0.pt": "137889334e32c96b2c5f6e82a3cedc6b6600778ccf8b012e2b3cdd3ab75a93e3",
    "placement-scorer-v0.1.0.pt": "554dba3c8ffb33b0ad1f213b6f7b8313c8a0bdd89970c0b4758463195257364a",
}


def command(port=8850):
    generator, scorer = (HOME / ("verified-" + name) for name in WEIGHTS)
    for path, digest in zip((generator, scorer), WEIGHTS.values()):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"权重校验失败 {path.name}")
    env = dict(os.environ, ECON_VERSION='act3autochess@V3_1_1',
               ECON_DATA_DIR=str(HOME / 'data/versions/act3autochess-v3_1_1'),
               SH_TABLES=str(HOME / 'engine/tables_v3_1_1.json'), PYTHONUTF8='1')
    return [sys.executable, '-B', str(HOME / 'training/train/gen/serve_gen.py'),
            str(generator), str(port), '--scorer', str(scorer), '--mode', 'a', '--K', '16'], env


if __name__ == '__main__':
    if "--cached" in sys.argv:
        from setup_alpha_ark import REV
        HOME = Path(os.environ["LOCALAPPDATA"]) / "StrongholdAssistant" / "AlphaArk" / REV
    args, environment = command()
    if "--desktop" in sys.argv:
        # Also stop on abnormal desktop exit. The Windows venv launcher is an
        # intermediate process, so watch the supplied desktop PID, not getppid().
        import _winapi
        import runpy
        import threading

        desktop = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, int(sys.argv[sys.argv.index("--desktop")+1]))

        def watch_desktop():
            _winapi.WaitForSingleObject(desktop, _winapi.INFINITE)
            os._exit(0)

        threading.Thread(target=watch_desktop, daemon=True).start()
        os.environ.update(environment)
        sys.argv = args[2:]
        sys.path.insert(0, str(Path(sys.argv[0]).parent))
        runpy.run_path(sys.argv[0], run_name="__main__")
    else:
        raise SystemExit(subprocess.call(args, env=environment))
