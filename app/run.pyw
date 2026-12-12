"""Starts Reel Studio (the launcher runs this with the app's own Python)."""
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
        ctypes.windll.user32.MessageBoxW(None, "Reel Studio hit a problem and has to close:\n\n" + text[-1500:],
                                         "Reel Studio", 0x10)
    else:
        print(text, file=sys.stderr)


try:
    from reelstudio.ui.app import main
    main()
except SystemExit:
    raise
except Exception:
    _crash(traceback.format_exc())
