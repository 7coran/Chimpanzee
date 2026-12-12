"""System-wide hotkeys for Chat TTS (work while a game has focus). Windows only."""
import ctypes
import threading

MODS = {"Ctrl": 0x2, "Alt": 0x1, "Shift": 0x4, "Win": 0x8}
NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
ACTIONS = [("skip", "Skip the message being read"), ("pause", "Pause / resume TTS"), ("clear", "Clear the queue")]
SPECIAL = {"Space": 0x20, "Insert": 0x2D, "Delete": 0x2E, "Home": 0x24, "End": 0x23, "Prior": 0x21, "Next": 0x22,
           "Pause": 0x13, "Scroll_Lock": 0x91, "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27,
           "minus": 0xBD, "equal": 0xBB, "comma": 0xBC, "period": 0xBE, "slash": 0xBF, "semicolon": 0xBA,
           "bracketleft": 0xDB, "bracketright": 0xDD, "grave": 0xC0, "apostrophe": 0xDE, "backslash": 0xDC}
NICE = {"Prior": "Page Up", "Next": "Page Down", "Scroll_Lock": "Scroll Lock", "minus": "-", "equal": "=",
        "comma": ",", "period": ".", "slash": "/", "semicolon": ";", "bracketleft": "[", "bracketright": "]",
        "grave": "`", "apostrophe": "'", "backslash": "\\"}


def vk_of(keysym):
    if len(keysym) == 1 and keysym.isalnum():
        return ord(keysym.upper())
    if keysym.startswith("F") and keysym[1:].isdigit() and 1 <= int(keysym[1:]) <= 24:
        return 0x6F + int(keysym[1:])
    if keysym.startswith("KP_") and keysym[3:].isdigit():
        return 0x60 + int(keysym[3:])
    return SPECIAL.get(keysym)


def describe(combo):
    """'Ctrl+Shift+F9' style text for a stored combo like ['Ctrl', 'Shift', 'F9']."""
    if not combo:
        return "not set"
    return "+".join(NICE.get(k, k.upper() if len(k) == 1 else k) for k in combo)


class Hotkeys:
    """Registers the hotkeys in a thread with its own Windows message loop."""

    def __init__(self, on_hit):
        self.on_hit = on_hit      # called (from the thread) with the action name
        self.thread = None
        self.tid = None
        self.failed = []

    def set(self, combos):
        """combos: {action: ['Ctrl', 'Shift', 'S']}"""
        self.stop()
        if not hasattr(ctypes, "windll"):
            return
        wanted = {a: c for a, c in combos.items() if c}
        if not wanted:
            return
        ready = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(wanted, ready), daemon=True)
        self.thread.start()
        ready.wait(2)

    def _run(self, wanted, ready):
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        ids = {}
        self.failed = []
        for i, (action, combo) in enumerate(wanted.items(), start=1):
            mods = sum(MODS.get(k, 0) for k in combo[:-1]) | NOREPEAT
            vk = vk_of(combo[-1])
            if vk and user32.RegisterHotKey(None, i, mods, vk):
                ids[i] = action
            else:
                self.failed.append(action)   # usually: another program already uses that combination
        ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    self.on_hit(ids[msg.wParam])
                except Exception:
                    pass
        for i in ids:
            user32.UnregisterHotKey(None, i)

    def stop(self):
        if self.thread and self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
            self.thread.join(1)
        self.thread = None
        self.tid = None
