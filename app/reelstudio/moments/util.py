import logging
import os
import subprocess
import sys
import time

from . import paths
from ..util import Cancelled  # noqa: F401  (the same one: Stop is Stop wherever it lands)

log = logging.getLogger("reelstudio.moments")
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def setup_logging():
    paths.ensure_dirs()
    log.setLevel(logging.INFO)
    if not log.handlers:
        h = logging.FileHandler(paths.LOG_DIR / "vodscout.log", encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)
        if os.environ.get("VODSCOUT_DEBUG"):
            log.addHandler(logging.StreamHandler())


def run(cmd, **kw):
    """subprocess.run without flashing console windows on Windows."""
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.run(cmd, **kw)


def popen(cmd, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.Popen(cmd, **kw)


def hms(t, ms=False):
    t = max(0.0, float(t))
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    out = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    if ms:
        out += f".{int((t - int(t)) * 10)}"
    return out


def hms_file(t):
    t = int(max(0, t))
    return f"{t // 3600:02d}h{t % 3600 // 60:02d}m{t % 60:02d}s"


def parse_time(text):
    """'1:02:03', '62:03', '3723', '1h2m3s' -> seconds (float) or None."""
    s = (text or "").strip().lower()
    if not s:
        return None
    try:
        if any(c in s for c in "hms") and ":" not in s:
            total, num = 0.0, ""
            for c in s:
                if c.isdigit() or c == ".":
                    num += c
                elif c in "hms" and num:
                    total += float(num) * {"h": 3600, "m": 60, "s": 1}[c]
                    num = ""
            return total + (float(num) if num else 0)
        parts = [float(p) for p in s.split(":")]
        total = 0.0
        for p in parts:
            total = total * 60 + p
        return total
    except ValueError:
        return None


def now():
    return time.time()
