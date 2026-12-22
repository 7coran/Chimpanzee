"""Small shared helpers: JSON files, subprocesses, colours, logging."""
import contextlib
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
LOG_MAX = 8_000_000


def setup_logging():
    global _log_ready
    if _log_ready:
        return
    paths.ensure_dirs()
    f = paths.LOG_DIR / "reelstudio.log"
    try:
        if f.exists() and f.stat().st_size > LOG_MAX:       # keep the last one, start a new one
            os.replace(f, f.with_name("reelstudio.old.log"))
    except OSError:
        pass                       # something has it open: carry on in the same file
    handler = logging.FileHandler(f, encoding="utf-8")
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
BREAKAWAY = 0x01000000   # CREATE_BREAKAWAY_FROM_JOB: for things that should outlive Chimpanzee (a browser)
_JOB = None


def tie_children_to_app():
    """Windows: put Chimpanzee in a job that closes all its helper processes (ffmpeg, speech engines...)
    when Chimpanzee closes - even if it crashes - so none are left running in the background."""
    global _JOB
    if not paths.IS_WINDOWS or _JOB:
        return
    try:
        import ctypes
        from ctypes import wintypes as wt

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]

        class Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class Ext(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wt.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        k.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
        k.GetCurrentProcess.restype = wt.HANDLE
        job = k.CreateJobObjectW(None, None)
        info = Ext()
        info.Basic.LimitFlags = 0x2000 | 0x800   # kill children when the job closes; let a browser break away
        k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        if k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
            _JOB = job
        else:
            log.info("job object: couldn't assign (%s)", ctypes.get_last_error())
    except Exception as e:
        log.info("job object: %s", e)


def popen(args, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.Popen([str(a) for a in args], **kw)


def run(args, timeout=None, **kw):
    kw.setdefault("creationflags", NO_WINDOW)
    return subprocess.run([str(a) for a in args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, **kw)


_HAND_BACK = threading.local()


@contextlib.contextmanager
def links_to_window():
    """While an action from the new window runs (on this thread), web links aren't opened here but handed back, so
    the window opens them: on Windows only the program in front can bring a browser to the front, and that's the
    window, not this engine. Yields the list the links go in."""
    old = getattr(_HAND_BACK, "links", None)
    _HAND_BACK.links = []
    try:
        yield _HAND_BACK.links
    finally:
        _HAND_BACK.links = old


def open_path(path):
    path = str(path)
    links = getattr(_HAND_BACK, "links", None)
    if links is not None and path.startswith(("https://", "http://")):
        links.append(path)
        return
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
    out = " ".join("".join(keep).split()).strip(" .")[:limit].strip(" .") or "clip"
    if out.split(".")[0].strip().upper() in ("CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10))):
        out = "_" + out              # names Windows keeps for itself
    return out


def now_stamp():
    return time.strftime("%Y-%m-%d %H:%M")
