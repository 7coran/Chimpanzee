"""Run Reel Studio in its new window (the Tauri app "Reel Studio UI.exe"), with this engine behind it.

Normally the window is already open (early.py starts it before the engine loads, showing "Starting…"); here the
engine's local server starts on the port that window is waiting for. Closing the window quits Chimpanzee
(asking first if something is still running). If the window can't start, it says why and closes."""
import os
import subprocess
import time

from ..util import log
from . import early

INSTALL_DIR = early.INSTALL_DIR
EXE = early.EXE


def available():
    return EXE.exists() or os.environ.get("REELSTUDIO_WEB") == "browser"


def start(app):
    """True if the new window is up (the classic one then stays hidden)."""
    pre = dict(early.STATE)
    if not pre and not available():
        return False
    from tkinter import messagebox
    from .server import Server
    srv = Server(app, token=pre.get("token"))
    url = srv.start(pre.get("port", 0))
    early.note(f"engine ready {time.time() - early.T0:.1f} s after start ({'early window' if pre.get('proc') else 'opening the window now'})")
    app.web = srv
    from . import dialogs_web
    dialogs_web.install(app)          # message boxes and questions appear inside the new window
    try:
        app.fill_clippers()          # older Twitch clips missing who made them
    except Exception:
        pass
    # My clips → "This session": clips added since Chimpanzee was last opened after a break of 4 h or more
    now = time.time()
    if now - float(app.settings.get("last_closed") or 0) > 4 * 3600 or not app.settings.get("session_start"):
        app.settings.set("session_start", now)
    root = app.root
    root.withdraw()
    # dialogs normally sit on top of the (hidden) classic window, which would hide them too: let them stand alone
    import tkinter as tk
    tk.Wm.wm_transient = tk.Wm.transient = lambda self, master=None: None
    root.protocol("WM_DELETE_WINDOW", root.withdraw)

    if os.environ.get("REELSTUDIO_WEB") == "browser":    # for testing: any browser
        import webbrowser
        webbrowser.open(url)
        root.protocol("WM_DELETE_WINDOW", lambda: app._on_close(ask=True))
        return True

    tries = {"n": 0}

    def launch(plain=False):     # plain: no starting screen and no remembered size - the safest way to open
        extra = ["--no-remember"] if plain else []
        return subprocess.Popen([str(EXE), "--url", url, *extra], cwd=str(INSTALL_DIR))

    def watch(proc, t0):          # checked from the Tk side (Tk mustn't be called from other threads)
        code = proc.poll()
        if code is None:
            root.after(400, watch, proc, t0)
        else:
            closed(code, time.time() - t0)

    def run(proc=None):
        try:
            proc = proc or launch()
        except OSError as e:
            log.warning("new window didn't start: %s", e)
            return classic()
        root.after(400, watch, proc, time.time())

    def classic():
        """The window can't open at all (almost always: WebView2 is missing or broken). There's no old window
        to fall back to any more, so say what to do and close."""
        from tkinter import messagebox
        import webbrowser
        if messagebox.askyesno("Chimpanzee", "Chimpanzee's window couldn't open. This is almost always "
                               "Microsoft Edge WebView2 missing or broken.\n\nOpen Microsoft's WebView2 download "
                               "page? (Get the 'Evergreen Bootstrapper', run it, then open Chimpanzee again.)\n\n"
                               "Details are in logs\\window.log."):
            webbrowser.open("https://developer.microsoft.com/microsoft-edge/webview2/")
        app._on_close(ask=False)

    def closed(code, ran):
        from . import dialogs_web
        dialogs_web.uninstall()           # nobody's there to answer questions in the window any more
        if code != 0 and ran < 4:                       # it failed to open (e.g. WebView2 missing)
            tries["n"] += 1
            if tries["n"] == 1:
                log.warning("new window closed straight away (code %s); trying it the plain way", code)
                try:
                    proc = launch(plain=True)
                except OSError as e:
                    log.warning("new window didn't start: %s", e)
                    return classic()
                dialogs_web.install(app)
                return run(proc)
            log.warning("new window closed straight away again (code %s); giving up", code)
            return classic()
        running = [j for j in app.jobs.active() if j.status == "running"]
        if running:
            root.deiconify()
            if not messagebox.askyesno("Chimpanzee", f"{len(running)} job(s) still running. Quit anyway?",
                                       parent=root):
                root.withdraw()
                dialogs_web.install(app)
                return run()
        app.settings.set("last_closed", time.time())
        app._on_close(ask=False)

    run(pre.get("proc"))
    return True
