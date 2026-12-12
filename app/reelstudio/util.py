"""Small shared helpers: JSON files, subprocesses, colours, logging."""
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import paths

log = logging.getLogger("reelstudio")
_log_ready = False


def setup_logging():
    global _log_ready
    if _log_ready:
        return
    paths.ensure_dirs()
    handler = logging.FileHandler(paths.LOG_DIR / "reelstudio.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    if sys.stderr and not getattr(sys, "frozen", False):
        log.addHandler(logging.StreamHandler())
    log.setLevel(logging.INFO)
    _log_ready = True


# ---------------------------------------------------------------- JSON files
def load_json(path: Path, default):
    path = Path(path)
    for p in (path, path.with_suffix(path.suffix + ".bak")):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            continue
        except Exception as e:  # corrupt file: try the backup
            log.warning("Could not read %s: %s", p, e)
    return default


def save_json(path: Path, data):
    """Atomic write that keeps the previous version as .bak."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    if path.exists():
        try:
            shutil.copyfile(path, path.with_suffix(path.suffix + ".bak"))
        except OSError:
            pass
    os.replace(tmp, path)


# ---------------------------------------------------------------- processes
NO_WINDOW = 0x08000000 if paths.IS_WINDOWS else 0


def popen(args, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.Popen([str(a) for a in args], **kw)


def run(args, timeout=None, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.run([str(a) for a in args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, **kw)


def open_path(path):
    path = str(path)
    if paths.IS_WINDOWS:
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def show_in_folder(path):
    path = Path(path)
    if paths.IS_WINDOWS and path.exists():
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        open_path(path.parent if path.is_file() else path)


class Cancelled(Exception):
    pass


class CancelToken:
    def __init__(self):
        self._ev = threading.Event()

    def cancel(self):
        self._ev.set()

    @property
    def cancelled(self):
        return self._ev.is_set()

    def check(self):
        if self._ev.is_set():
            raise Cancelled()


# ---------------------------------------------------------------- colours / text
def hex_to_rgb(h: str):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def ass_color(h: str, alpha: float = 0.0) -> str:
    """'#RRGGBB' -> '&HAABBGGRR' (alpha 0 = opaque, 1 = invisible)."""
    r, g, b = hex_to_rgb(h)
    a = max(0, min(255, int(round(alpha * 255))))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def fmt_time(sec: float, ms=False) -> str:
    sec = max(0.0, float(sec or 0))
    m, s = divmod(sec, 60)
    if ms:
        return f"{int(m)}:{s:05.2f}"
    return f"{int(m)}:{int(s):02d}"


def parse_time(text: str) -> float:
    text = (text or "").strip()
    if not text:
        return 0.0
    parts = text.split(":")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


def safe_filename(name: str, limit=80) -> str:
    keep = []
    for ch in name:
        if ch.isalnum() or ch in " ._-":
            keep.append(ch)
        else:
            keep.append(" ")
    out = " ".join("".join(keep).split()).strip(" .")
    return (out or "clip")[:limit]


def now_stamp():
    return time.strftime("%Y-%m-%d %H:%M")
