"""Moments keeps its scans inside Reel Studio's folders."""
from pathlib import Path

from .. import paths as rs

APP_DIR = Path(__file__).resolve().parent
APP_ROOT = rs.APP_ROOT
ASSETS = APP_DIR / "assets"
MODELS_DIR = ASSETS / "models"
IS_WINDOWS = rs.IS_WINDOWS
CONFIG_DIR = rs.CONFIG_DIR / "moments"
LOCAL_DIR = rs.LOCAL_DIR
SETTINGS_FILE = CONFIG_DIR / "settings.json"
SCANS_DIR = CONFIG_DIR / "scans"
TOOLS_DIR = rs.TOOLS_DIR
CACHE_DIR = rs.LOCAL_DIR / "cache"
LOG_DIR = rs.LOG_DIR


def default_output_dir() -> Path:
    return Path(rs.default_output_dir()) / "Imported clips" / "From VODs"


def ensure_dirs():
    for d in (CONFIG_DIR, SCANS_DIR, CACHE_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


def old_vodscout_dir():
    """Where the separate VOD Scout app kept its settings and scans."""
    import os
    if IS_WINDOWS:
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "VOD Scout"
    return Path(os.environ.get("VODSCOUT_HOME") or Path.home() / ".vodscout") / "config"
