from pathlib import Path
import os

ROOT = Path(os.environ.get("STRONGHOLD_ALPHA_ROOT") or Path(__file__).resolve().parents[3])
BUNDLED = (ROOT/"alphaark/alpha_snapshot.exe").is_file()
HOME = ROOT/"alphaark" if BUNDLED else ROOT/"debug/advisor032"
SRC = HOME if BUNDLED else HOME/"alpha-ark-0.3.2"
DATA = HOME/"season" if BUNDLED else ROOT/"debug/alpha-ark/data/versions/act3autochess-v3_1_1"
BIN = HOME if BUNDLED else SRC/"engine/target/release"
NET = HOME/"econ-v0.3.2"


def environment():
    env = {k:v for k,v in os.environ.items() if not k.startswith(("SH_","ECON_","STRONGHOLD_ADVISOR_"))}
    env.update(ECON_VERSION="act3autochess@V3_1_1",ECON_DATA_DIR=str(DATA),ECON_MODE="mode_single_20",
               SH_TABLES=str(SRC/"engine/tables_v3_1_1.json"),SH_LOADOUT=str(SRC/"data/loadout_v3_1_1.json"),
               SH_SIMDATA=str(SRC/"data/simdata_v3_1_1_diy_p1.json"),SH_DIY=str(SRC/"engine/diy_v3_1_1.json"),
               ECON_DIY_POOL=str(SRC/"data/pool/diy_pool.json"),ECON_GEN_RS=str(HOME/"placement-v0.2.0.genrs"),
               SH_ENEMY_BUFFS=str(SRC/"training/econ/full/enemy_buffs_single20.json"),
               ECON_CULTIVATE="6=3,*=0",ECON_GEN_MODE="b",ECON_REAL_PICK="all",ECON_PICK_METRIC="mean",
               SH_EQUIP_BAN="chess_item_5_06:chess_",ECON_REAL_TB_MODE="linear",ECON_REAL_TB_FA="0.5",
               ECON_REAL_TB_HC="0.5",ECON_PHI="0",ECON_SALT="0",ECON_COMP="0",ECON_DIY_TIERS="5",
               SH_CORE_CHOICE="model",SH_REAL_FIXES="all,-solomove",SH_LIVE_LAYERS="all",SH_DEV_FIXES="all",
               SH_HC_BRANCH="boss_8:0.1666667,boss_9:0.1666667,boss_10:0.1666667,boss_14:0.1666667,boss_15:0.1666667,boss_16:0.1666665",
               ECON_EVAL_GREEDY="0",ECON_ITEM_DESTROY="0",RUST_MIN_STACK="16777216")
    env.update(dict.fromkeys("ECON_REAL ECON_NOHUNT ECON_REAL_RW ECON_DIY ECON_MORPHFEAT ECON_LINEUP14 ECON_POTENTIAL ECON_OFFER_WAIT SH_ITEM_ROW ECON_OFFER_FEAT ECON_MERGE_FEAT SH_COCOON_FIX SH_NO_AUTOSELL SH_OFFER_LOCK ECON_NO_ITEM_SELL SH_BOSSES SH_LITE SH_MAP_FEAT".split(),"1"))
    return env
