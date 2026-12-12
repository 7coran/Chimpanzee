"""Where Reel Studio keeps its files.

Settings, projects and accounts list live in %APPDATA%\\Reel Studio (small, roams).
Big things (speech engines, models, FFmpeg, browser profiles, temp renders) live in
%LOCALAPPDATA%\\Reel Studio. Finished videos go to Videos\\Reel Studio by default.
Set REELSTUDIO_HOME to put everything in one folder (used for testing).
"""
import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent          # .../app/reelstudio
APP_ROOT = APP_DIR.parent                          # .../app
ASSETS = APP_DIR / "assets"
FONTS_DIR = ASSETS / "fonts"
MODELS_DIR = ASSETS / "models"
IS_WINDOWS = sys.platform == "win32"


def _base_dirs():
    override = os.environ.get("REELSTUDIO_HOME")
    if override:
        root = Path(override)
        return root / "config", root / "local"
    if IS_WINDOWS:
        roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return roaming / "Reel Studio", local / "Reel Studio"
    root = Path.home() / ".reelstudio"
    return root / "config", root / "local"


CONFIG_DIR, LOCAL_DIR = _base_dirs()
SETTINGS_FILE = CONFIG_DIR / "settings.json"
PROJECTS_DIR = CONFIG_DIR / "projects"
ACCOUNTS_FILE = CONFIG_DIR / "accounts.json"
STYLES_FILE = CONFIG_DIR / "caption_styles.json"
BACKUP_DIR = CONFIG_DIR / "backups"

ENVS_DIR = LOCAL_DIR / "engines"
MODEL_CACHE = LOCAL_DIR / "models"
TOOLS_DIR = LOCAL_DIR / "tools"
PROFILES_DIR = LOCAL_DIR / "browser-profiles"
WORK_DIR = LOCAL_DIR / "work"
LOG_DIR = LOCAL_DIR / "logs"


def default_output_dir() -> Path:
    videos = Path.home() / "Videos"
    if IS_WINDOWS:
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_MYVIDEO = 0x000e
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x000E, None, 0, buf) == 0:
                videos = Path(buf.value)
        except Exception:
            pass
    return videos / "Reel Studio"


def ensure_dirs():
    for d in (CONFIG_DIR, PROJECTS_DIR, BACKUP_DIR, LOCAL_DIR, ENVS_DIR, MODEL_CACHE,
              TOOLS_DIR, PROFILES_DIR, WORK_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


def model_env() -> dict:
    """Environment variables so every engine shares one model download folder."""
    return {
        "HF_HOME": str(MODEL_CACHE / "huggingface"),
        "TORCH_HOME": str(MODEL_CACHE / "torch"),
        "MODELSCOPE_CACHE": str(MODEL_CACHE / "modelscope"),
        "REELSTUDIO_MODELS": str(MODEL_CACHE),
        "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }
