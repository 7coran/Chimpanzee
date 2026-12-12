"""Starts Chimpanzee (the launcher runs this with the app's own Python)."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _crash(text):
    try:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Reel Studio", "logs")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "crash.log"), "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "Chimpanzee hit a problem and has to close:\n\n" + text[-1500:],
                                         "Chimpanzee", 0x10)
    else:
        print(text, file=sys.stderr)


_MUTEX = None


def _already_running():
    """One copy at a time: a second start brings the open window forward instead (two copies would both read chat)."""
    global _MUTEX
    if sys.platform != "win32" or os.environ.get("REELSTUDIO_MULTI"):
        return False
    try:
        import ctypes
        k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
        _MUTEX = k32.CreateMutexW(None, False, "Local\\ChimpanzeeOneCopy")
        if k32.GetLastError() != 183:          # ERROR_ALREADY_EXISTS
            return False
        for title in ("Chimpanzee", "Reel Studio"):
            hwnd = u32.FindWindowW(None, title)
            if hwnd:
                u32.ShowWindow(hwnd, 9)        # SW_RESTORE
                u32.SetForegroundWindow(hwnd)
                break
        return True
    except Exception:
        return False


if _already_running():
    sys.exit(0)

try:
    try:
        from reelstudio.web import early      # opens the window straight away, with a "Starting…" screen
        early.start()
    except Exception:
        pass
    from reelstudio.ui.app import main
    main()
    # background threads (chat, voice engines, downloads) must not keep Chimpanzee running after the window
    # closes - a leftover copy would block the next update
    os._exit(0)
except SystemExit:
    raise
except Exception:
    _crash(traceback.format_exc())
