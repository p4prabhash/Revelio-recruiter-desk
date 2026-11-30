import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
DB_PATH = ROOT / "data" / "relay.db"
DICTIONARY_PATH = APP_DIR / "dictionary.json"

_DEFAULT_DATA = Path("/Users/prabhashchandrajha/Desktop/aniket/revelio")
_LOCAL_DATA = ROOT / "data" / "revelio"


def data_dir() -> Path:
    env = os.environ.get("REVELIO_DATA_DIR")
    if env:
        return Path(env)
    if _DEFAULT_DATA.is_dir():
        return _DEFAULT_DATA
    return _LOCAL_DATA


# Person-level predictions the desk must not load or score on.
SENSITIVE_COLUMNS = {
    "F_PROB",
    "M_PROB",
    "WHITE_PROB",
    "BLACK_PROB",
    "API_PROB",
    "HISPANIC_PROB",
    "NATIVE_PROB",
    "MULTIPLE_PROB",
    "SEX_PREDICTED",
    "ETHNICITY_PREDICTED",
}
