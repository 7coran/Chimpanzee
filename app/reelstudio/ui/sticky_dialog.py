"""Edit a preset (A-L), or an account's own sticky settings."""
import tkinter as tk
from tkinter import ttk

from .. import presets as presets_mod, sticky
from ..captions import HOOK_STYLES
from ..layout import CAPTION_POSITIONS
from ..upload import browser as ub
from . import theme
from .dialogs import _center

KEEP = "Keep the clip's own"


class StickyDialog:
    def __init__(self, app, account=None, on_save=None, preset=None):
        self.app, self.account, self.on_save, self.preset = app, account, on_save, preset
        if preset is not None:
            s = dict(sticky.DEFAULT, **(preset.get("settings") or {}))
        else:
            s = sticky.of(account)
        win = self.win = tk.Toplevel(app.root)
        win.title(f"Preset {preset['letter']}" if preset is not None else f"Sticky settings — {account['label']}")
        win.transient(app.root)
        win.configure(bg=theme.current["bg"])
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        self.enabled = tk.BooleanVar(value=True if preset is not None else s["enabled"])
        self.name = tk.StringVar(value=(preset or {}).get("name", ""))
        if preset is not None:
            ttk.Label(f, text=f"Preset {preset['letter']}", style="Head.TLabel").grid(row=0, column=0, sticky="w")
            nf = ttk.Frame(f)
            nf.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 4))
            ttk.Label(nf, text="Name").pack(side="left")
            ttk.Entry(nf, textvariable=self.name, width=40).pack(side="left", padx=(30, 0))
        else:
            ttk.Label(f, text=f"{ub.PLATFORMS[account['platform']]['name']} — {account['label']}",
                      style="Head.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
            ttk.Checkbutton(f, text="Always use these settings for clips posted to this account",
                            variable=self.enabled).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 4))
        styles = {"": KEEP}
        styles.update({x["id"]: x["name"] for x in app.styles})
        self.maps = {
            "style_id": styles,
            "caption_pos": dict({"": KEEP}, **CAPTION_POSITIONS),
            "hook": {"clip": "Keep the clip's own title text (if it has one)",
                     "title": "Show the clip's title over the first seconds", "off": "No title on the video"},
            "hook_style": dict({"": KEEP}, **HOOK_STYLES),
            "cold_open": {"clip": KEEP, "auto": "Play the best bit first, then the clip",
                          "off": "Play the clip in order"},
            "tight": {"clip": KEEP, "on": "Start on the first word, end after the last", "off": "Keep the full clip"},
            "cut_pauses": {"clip": KEEP, "off": "Don't cut pauses",
                           "ends": "Only cut the silence at the start and end", "0.7": "Cut pauses over 0.7 s",
                           "1.0": "Cut pauses over 1 s"},
            "ratio": {"": KEEP, "0.25": "1/4 face (most gameplay)", "0.33": "1/3 face", "0.4": "2/5 face",
                      "0.5": "Half and half", "0.6": "3/5 face (most face)"},
            "layout": {"": KEEP, "split_top": "Face on top, gameplay below", "split_bottom": "Gameplay on top, "
                                                                                           "face below",
                       "face_bubble": "Gameplay full screen, face in a bubble"},
            "game_mode": {"": KEEP, "crop": "Zoom the gameplay to fill", "fit_blur": "Whole game on a blurred "
                                                                                     "background"},
            "zoom": {"": "No zooms", "punch": "Zoom in on the loudest moments", "push": "Slow push-in"},
            "progress": {"off": "No progress bar", "on": "Progress bar along the top"},
            "sounds": {"": KEEP, "on": "Sounds as small captions", "off": "No sound captions"},
            "people": {"": KEEP, "on": "Each person their own colour", "off": "Everyone the same colour"},
            "speed": {"": KEEP, "1.0": "Normal speed", "1.1": "A bit faster (1.1×)", "1.2": "Faster (1.2×)",
                      "1.25": "Fast (1.25×)"},
            "chat": {"": KEEP, "on": "Chat read out by TTS in a little window", "off": "Hide chat read out by TTS"},
            "max_len": {0: "No limit", 15: "15 seconds", 30: "30 seconds", 45: "45 seconds", 60: "60 seconds",
                        90: "90 seconds"},
        }
        labels = [("style_id", "Caption style"), ("caption_pos", "Caption position"), ("layout", "Layout"),
                  ("ratio", "Face size"), ("game_mode", "Gameplay"), ("zoom", "Camera"), ("progress", "Progress bar"), ("sounds", "Sounds"), ("people", "People"), ("speed", "Speed"), ("chat", "TTS chat"),
                  ("hook", "Title on the video"), ("hook_style", "Title look"), ("cold_open", "Opening"),
                  ("tight", "Start / end"), ("cut_pauses", "Pauses"), ("max_len", "Longest reel")]
        self.vars = {}
        for i, (key, lab) in enumerate(labels):
            ttk.Label(f, text=lab).grid(row=2 + i, column=0, sticky="w", pady=3)
            mp = self.maps[key]
            cur = s.get(key, "") if key != "ratio" else (str(s[key]) if s[key] else "")
            if key == "progress":
                cur = "on" if s.get("progress") else "off"
            if key == "ratio" and cur:
                cur = min(("0.25", "0.33", "0.4", "0.5", "0.6"), key=lambda k: abs(float(k) - float(cur)))
            v = tk.StringVar(value=mp.get(cur, list(mp.values())[0]))
            ttk.Combobox(f, textvariable=v, values=list(mp.values()), state="readonly", width=42).grid(
                row=2 + i, column=1, sticky="w", padx=6)
            self.vars[key] = v
        r = 2 + len(labels)
        ttk.Label(f, text="Hashtags").grid(row=r, column=0, sticky="w", pady=3)
        self.tags = tk.StringVar(value=s["hashtags"])
        ttk.Entry(f, textvariable=self.tags, width=45).grid(row=r, column=1, sticky="w", padx=6)
        ttk.Label(f, text="Empty = the clip's / default hashtags", style="Muted.TLabel").grid(row=r + 1, column=1,
                                                                                              sticky="w", padx=6)
        self.trial = tk.BooleanVar(value=s["trial"])
        if preset is not None or account["platform"] == "instagram":
            ttk.Checkbutton(f, text="Instagram: post as Trial Reels (shown to non-followers first)",
                            variable=self.trial).grid(
                row=r + 2, column=1, sticky="w", padx=6, pady=(4, 0))
        ttk.Label(f, text="Note").grid(row=r + 3, column=0, sticky="w", pady=(6, 0))
        self.note = tk.StringVar(value=s["note"])
        ttk.Entry(f, textvariable=self.note, width=45).grid(row=r + 3, column=1, sticky="w", padx=6, pady=(6, 0))
        ttk.Label(f, wraplength=460, justify="left", style="Muted.TLabel",
                  text="Tip: for a fair test, make two presets the same except for one thing "
                       "(e.g. caption style), and give them to two accounts on the same site.").grid(
            row=r + 4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        b = ttk.Frame(f)
        b.grid(row=r + 5, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def save(self):
        out = {"enabled": bool(self.enabled.get())}
        for key, v in self.vars.items():
            mp = self.maps[key]
            out[key] = next((k for k, val in mp.items() if val == v.get()), list(mp)[0])
        out["progress"] = out.get("progress") == "on"
        out["hashtags"] = self.tags.get().strip()
        out["note"] = self.note.get().strip()
        if self.preset is not None:
            out["trial"] = bool(self.trial.get())
            out.pop("enabled", None)
            self.preset["settings"] = out
            self.preset["edited"] = True
            self.preset["name"] = self.name.get().strip() or f"Preset {self.preset['letter']}"
            items = presets_mod.load()
            items = [x for x in items if x["letter"] != self.preset["letter"]] + [self.preset]
            presets_mod.save(items)
        else:
            out["trial"] = bool(self.trial.get()) and self.account["platform"] == "instagram"
            self.account["sticky"] = out
            ub.save_accounts(self.app.accounts)
        self.app.accounts_tab.refresh()
        self.win.destroy()
        if self.on_save:
            self.on_save()
