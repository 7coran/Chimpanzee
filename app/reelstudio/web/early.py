"""Open Reel Studio's window at once, before the engine has loaded.

run.pyw calls start() first thing (only light imports here). The window shows a "Starting…" screen and switches
to the real page as soon as the engine's local server answers. The engine then adopts the window (launch.py)."""
import json
import os
import secrets
import socket
import subprocess
import sys
from pathlib import Path

INSTALL_DIR = Path(__file__).resolve().parents[3]
EXE = INSTALL_DIR / ("Reel Studio UI.exe" if sys.platform == "win32" else "reel-studio-ui")
STATE = {}          # port, token, proc - picked up by launch.start()


def _wanted():
    if os.environ.get("REELSTUDIO_CLASSIC") or not EXE.exists():
        return False
    try:
        from .. import paths
        s = json.loads(Path(paths.CONFIG_DIR, "settings.json").read_text(encoding="utf-8"))
        return s.get("web_ui", True) is not False
    except Exception:
        return True


def start():
    try:
        if not _wanted():
            return
        from ..util import tie_children_to_app
        tie_children_to_app()            # the window closes with Reel Studio, even after a crash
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
    except Exception:
        STATE.clear()
