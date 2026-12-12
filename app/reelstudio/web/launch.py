"""Start Reel Studio in its new window (the Tauri app "Reel Studio UI.exe"), with this engine behind it.

The classic window stays hidden and opens for parts the new window doesn't have yet. Closing the new window
quits Reel Studio (asking first if something is still running). If the new window can't start, the classic
window simply shows as before."""
import os
import subprocess
import sys
import time
from pathlib import Path

from ..util import log

INSTALL_DIR = Path(__file__).resolve().parents[3]
EXE = INSTALL_DIR / ("Reel Studio UI.exe" if sys.platform == "win32" else "reel-studio-ui")


def available():
    return EXE.exists() or os.environ.get("REELSTUDIO_WEB") == "browser"


def start(app):
    """True if the new window is up (the classic one is then hidden)."""
    if not app.settings.get("web_ui", True) or not available():
        return False
    from tkinter import messagebox
    from .server import Server
    srv = Server(app)
    url = srv.start()
    app.web = srv
    root = app.root
    root.withdraw()
    # dialogs normally sit on top of the (now hidden) classic window, which would hide them too: let them stand alone
    import tkinter as tk
    tk.Wm.wm_transient = tk.Wm.transient = lambda self, master=None: None
    root.protocol("WM_DELETE_WINDOW", root.withdraw)      # the classic window just hides while the new one is open

    if os.environ.get("REELSTUDIO_WEB") == "browser":    # for testing: any browser
        import webbrowser
        webbrowser.open(url)
        root.protocol("WM_DELETE_WINDOW", lambda: app._on_close(ask=True))
        return True

    def launch():
        args = [str(EXE), "--url", url]
        if app.settings.get("zoomed"):
            args.append("--maximized")
        flags = 0
        return subprocess.Popen(args, cwd=str(INSTALL_DIR), creationflags=flags)

    def watch(proc, t0):          # checked from the Tk side (Tk mustn't be called from other threads)
        code = proc.poll()
        if code is None:
            root.after(400, watch, proc, t0)
        else:
            closed(code, time.time() - t0)

    def run():
        try:
            proc = launch()
        except OSError as e:
            log.warning("new window didn't start: %s", e)
            return classic()
        root.after(400, watch, proc, time.time())

    def classic():
        root.protocol("WM_DELETE_WINDOW", lambda: app._on_close(ask=True))
        root.deiconify()

    def closed(code, ran):
        if code != 0 and ran < 4:                       # it failed to open (e.g. WebView2 missing): use the classic one
            log.warning("new window closed straight away (code %s); showing the classic window", code)
            return classic()
        running = [j for j in app.jobs.active() if j.status == "running"]
        if running:
            root.deiconify()
            if not messagebox.askyesno("Reel Studio", f"{len(running)} job(s) still running. Quit anyway?",
                                       parent=root):
                root.withdraw()
                return run()
        app._on_close(ask=False)

    run()
    return True
