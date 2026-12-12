"""Open Chimpanzee's window at once, before the engine has loaded.

run.pyw calls start() first thing (only light imports here). The window shows a "Starting…" screen and switches
to the real page as soon as the engine's local server answers. The engine then adopts the window (launch.py)."""
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

T0 = time.time()

INSTALL_DIR = Path(__file__).resolve().parents[3]
EXE = INSTALL_DIR / ("Reel Studio UI.exe" if sys.platform == "win32" else "reel-studio-ui")
STATE = {}          # port, token, proc - picked up by launch.start()


def note(msg):
    """A line in logs/window.log (the main log isn't set up yet this early)."""
    try:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Reel Studio" / "logs"
        if sys.platform != "win32":
            from .. import paths
            base = paths.LOCAL_DIR / "logs"
        base.mkdir(parents=True, exist_ok=True)
        with open(base / "window.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _swap_new_exe():
    """An update can't replace the window program while it's running, so it's left next to it as
    'Reel Studio UI.new.exe' and swapped in here, before the window starts."""
    new = EXE.with_name(EXE.stem + ".new" + EXE.suffix)
    old = EXE.with_name(EXE.stem + ".old" + EXE.suffix)
    try:
        old.unlink(missing_ok=True)
    except OSError:
        pass
    if new.exists():
        try:
            os.replace(new, EXE)
        except OSError:
            try:                         # a running .exe can't be replaced, but it can be renamed out of the way
                os.replace(EXE, old)
                os.replace(new, EXE)
            except OSError as e:
                note(f"couldn't swap in the new window program yet: {e}")


def _wanted():
    return not os.environ.get("REELSTUDIO_CLASSIC") and EXE.exists()


def start():
    try:
        _swap_new_exe()
        if not _wanted():
            note("starting screen skipped (classic window chosen, or the window program is missing)")
            return
        from ..util import tie_children_to_app
        tie_children_to_app()            # the window closes with Chimpanzee, even after a crash
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            port = so.getsockname()[1]
        token = secrets.token_urlsafe(16)
        url = f"http://127.0.0.1:{port}/?t={token}"
        args = [str(EXE), "--url", url, "--splash"]
        try:
            s = json.loads(Path(__import__("reelstudio.paths", fromlist=["x"]).CONFIG_DIR, "settings.json")
                           .read_text(encoding="utf-8"))
            if s.get("zoomed"):
                args.append("--maximized")
            if s.get("theme"):
                args += ["--theme", str(s["theme"])]
        except Exception:
            pass
        proc = subprocess.Popen(args, cwd=str(INSTALL_DIR))
        STATE.update(port=port, token=token, proc=proc, url=url)
        os.environ["REELSTUDIO_WEB_EARLY"] = "1"
        note(f"window opened {time.time() - T0:.2f} s after start")
    except Exception as e:
        STATE.clear()
        note(f"starting screen failed: {e!r}")
