"""Look tab: the one place to set how your reels look when you're not A/B testing. Pick a starting point,
change anything, see it on demand (on your newest clip, or a sample if you have none yet), save."""
import copy
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from .. import ab, ffmpeg_tools, paths, presets, project as projmod, render, sticky
from ..captions import CHAT_THEMES, HOOK_STYLES, sample_words
from ..layout import CAPTION_POSITIONS, OUT_H, OUT_W
from ..util import log
from . import theme
from .tooltip import tip

PW = 270
PH = int(PW * OUT_H / OUT_W)
MY_LOOK = "My look"

FIELDS = [
    # key, label, {value: words}
    ("style_id", "Captions", None),
    ("caption_pos", "Caption position", dict(CAPTION_POSITIONS)),
    ("layout", "Layout", {"split_top": "Face on top, gameplay below", "split_bottom": "Gameplay on top, face below",
                          "face_bubble": "Gameplay full screen, face in a bubble"}),
    ("ratio", "Face size", {"0.25": "1/4 (most gameplay)", "0.33": "1/3", "0.4": "2/5", "0.5": "Half and half",
                            "0.6": "3/5 (most face)"}),
    ("game_mode", "Gameplay", {"crop": "Zoomed to fill", "fit_blur": "Whole picture, blurred behind"}),
    ("zoom", "Camera", {"": "Still", "punch": "Zoom in on the loudest moments", "push": "Slow push-in"}),
    ("progress", "Progress bar", {"off": "None", "on": "Along the top (fills as it plays)"}),
    ("hook", "Title at the start", {"title": "The clip's title, for 2.5 s", "off": "None"}),
    ("hook_style", "Title look", dict(HOOK_STYLES)),
    ("cut_pauses", "Pauses", {"clip": "Keep them", "ends": "Only cut the silence before the first word and after the last",
                               "1.0": "Cut ones over 1 s", "0.7": "Cut ones over 0.7 s"}),
    ("sounds", "Sounds", {"on": "Small captions in the same style - (laughing)", "off": "Hidden"}),
    ("people", "People talking", {"off": "Everyone the same colour", "on": "Each person in their own colour"}),
    ("speed", "Speed", {"1.0": "Normal", "1.1": "A bit faster (1.1×)", "1.2": "Faster (1.2×)",
                        "1.25": "Fast (1.25×)"}),
    ("chat", "Chat read out by TTS", {"on": "In a little chat window (second subtitles)", "off": "Hidden"}),
    ("chat_theme", "TTS chat look", dict(CHAT_THEMES)),
    ("stream_chat", "Stream chat", {"on": "The chat on the stream goes in the reel, when the clip has one",
                                    "off": "Left out"}),
]


# what the buttons say (short); the longer words above are their tooltips
SHORT = {
    "caption_pos": {"upper": "High", "split": "On the split", "center": "Middle", "lower": "Low"},
    "layout": {"split_top": "Face on top", "split_bottom": "Game on top", "face_bubble": "Face bubble"},
    "ratio": {"0.25": "Tiny", "0.33": "Small", "0.4": "2/5", "0.5": "Half", "0.6": "Big"},
    "game_mode": {"crop": "Zoom to fill", "fit_blur": "Whole picture"},
    "zoom": {"": "Still", "punch": "Punch-ins", "push": "Slow push-in"},
    "progress": {"off": "Off", "on": "On"},
    "hook": {"off": "Off", "title": "On"},
    "hook_style": {"box": "White box", "bold": "Big outline", "red": "Red box"},
    "cut_pauses": {"clip": "Keep", "ends": "Start & end only", "1.0": "Cut long ones", "0.7": "Cut most"},
    "sounds": {"off": "Off", "on": "On"},
    "people": {"off": "Same colour", "on": "Own colours"},
    "speed": {"1.0": "1×", "1.1": "1.1×", "1.2": "1.2×", "1.25": "1.25×"},
    "chat": {"off": "Off", "on": "On"},
    "chat_theme": {"classic": "Classic", "twitch": "Twitch", "light": "Light", "minimal": "Just text"},
    "stream_chat": {"off": "Off", "on": "On"},
}
GROUPS = [
    ("Captions", ["style_id", "caption_pos", "sounds", "people", "chat", "chat_theme"]),
    ("Layout", ["layout", "ratio", "game_mode", "stream_chat"]),
    ("Extras", ["hook", "hook_style", "progress", "zoom"]),
    ("Timing", ["cut_pauses", "speed"]),
]
LABEL = {"chat": "TTS chat window", "chat_theme": "TTS chat look", "stream_chat": "Stream chat", "hook": "Title at the start", "hook_style": "Title look",
         "people": "People talking", "style_id": "Caption style"}


class LookTab:
    def __init__(self, parent, app):
        self.app = app
        self.frame = ttk.Frame(parent, padding=10)
        f = self.frame
        head = ttk.Frame(f)
        head.pack(fill="x")
        ttk.Label(head, text="Your look", style="Title.TLabel").pack(side="left")
        ttk.Label(head, style="Muted.TLabel", text="   Every new reel gets the ★ look. Accounts with their own "
                                                   "look (Upload) use theirs instead.").pack(side="left")
        body = ttk.Frame(f)
        body.pack(fill="both", expand=True, pady=(8, 0))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # ---- left: the look manager
        man = ttk.LabelFrame(body, text=" Looks ", padding=8)
        man.grid(row=0, column=0, sticky="ns")
        self.looks = ttk.Treeview(man, show="tree", selectmode="browse", height=10)
        self.looks.column("#0", width=210)
        self.looks.pack(fill="both", expand=True)
        self.looks.bind("<<TreeviewSelect>>", lambda e: self._look_picked())
        for text, cmd, style in (("★ Make it the default", self.make_default, "Accent.TButton"),
                                 ("Save changes", self.save, None),
                                 ("Save as a new look…", self.save_new, None),
                                 ("Rename…", self.rename, None),
                                 ("Remove…", self.remove, None)):
            ttk.Button(man, text=text, command=cmd, **({"style": style} if style else {})).pack(fill="x",
                                                                                              pady=(6, 0))
        self.saved = ttk.Label(man, style="Muted.TLabel", wraplength=210, justify="left")
        self.saved.pack(anchor="w", pady=(8, 0))
        ttk.Separator(man).pack(fill="x", pady=10)
        ttk.Button(man, text="⚖ Compare on a clip…", command=lambda: app.compare_window()).pack(fill="x")
        ttk.Label(man, style="Muted.TLabel", wraplength=210, justify="left",
                  text="See every look, caption style or speed on one of your clips, side by side.").pack(
            anchor="w", pady=(4, 0))

        # ---- middle: the options, as buttons (scrolls if the window is short)
        mid = ttk.Frame(body)
        mid.grid(row=0, column=1, sticky="nsew", padx=12)
        cv = tk.Canvas(mid, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(mid, orient="vertical", command=cv.yview)
        form = ttk.Frame(cv)
        form.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        wid = cv.create_window((0, 0), window=form, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(wid, width=e.width), add="+")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        cv.bind("<Enter>", lambda e: cv.bind_all("<MouseWheel>", lambda ev: cv.yview_scroll(
            -1 if ev.delta > 0 else 1, "units")))
        cv.bind("<Leave>", lambda e: cv.unbind_all("<MouseWheel>"))
        self._opt_canvas = cv
        theme.style_text(cv)
        self.vars, self.maps, self.rows = {}, {}, {}
        self._fill_styles()
        for name, keys in GROUPS:
            g = ttk.LabelFrame(form, text=f" {name} ", padding=(10, 4, 10, 8))
            g.pack(fill="x", pady=(0, 8))
            for key in keys:
                lbl, mp = next((l, m) for k, l, m in FIELDS if k == key)
                mp = self.maps.get(key) or mp
                self.maps[key] = mp
                v = self.vars[key] = tk.StringVar()
                row = ttk.Frame(g)
                row.pack(fill="x", pady=3)
                ttk.Label(row, text=LABEL.get(key, lbl), width=17).pack(side="left", anchor="n", pady=3)
                opts = ttk.Frame(row)
                opts.pack(side="left", fill="x", expand=True)
                self.rows[key] = opts
                self._buttons(key)
                if key == "speed":
                    lk = ttk.Label(row, text="compare", style="Link.TLabel", cursor="hand2")
                    lk.pack(side="left", padx=(8, 0))
                    lk.bind("<Button-1>", lambda e: app.compare_window("speeds"))
                if key == "style_id":
                    lk = ttk.Label(row, text="compare", style="Link.TLabel", cursor="hand2")
                    lk.pack(side="left", padx=(8, 0), anchor="n")
                    lk.bind("<Button-1>", lambda e: app.compare_window("styles"))

        # ---- right: what it looks like
        right = ttk.LabelFrame(body, text=" What it looks like ", padding=8)
        right.grid(row=0, column=2, sticky="ns")
        sw = ttk.Frame(right)
        sw.pack(fill="x", pady=(0, 6))
        self.view = tk.StringVar(value="draw")
        ttk.Radiobutton(sw, text="Drawing", value="draw", variable=self.view, style="Toolbutton",
                        command=self._switch_view).pack(side="left")
        ttk.Radiobutton(sw, text="On a clip", value="clip", variable=self.view, style="Toolbutton",
                        command=self._switch_view).pack(side="left", padx=4)
        stack = ttk.Frame(right, width=PW, height=PH)
        stack.pack()
        stack.pack_propagate(False)
        self.diagram = tk.Canvas(stack, width=PW, height=PH, highlightthickness=0, bg="#15161a")
        self.canvas = tk.Canvas(stack, width=PW, height=PH, highlightthickness=0, bg="#15161a")
        self.diagram.pack()
        self.prev_note = ttk.Label(right, style="Muted.TLabel", wraplength=PW, justify="center")
        self.prev_note.pack(pady=(6, 0))
        self._tok = 0
        self._sample = None
        self._img = None
        self.refresh()

    def _buttons(self, key):
        opts = self.rows[key]
        for c in opts.winfo_children():
            c.destroy()
        mp = self.maps[key]
        short = SHORT.get(key, {})
        per = 4 if key == "style_id" else 9
        for i, (val, words) in enumerate(mp.items()):
            b = ttk.Radiobutton(opts, text=short.get(val, words), value=words, variable=self.vars[key],
                                style="Toolbutton", command=self._changed)
            b.grid(row=i // per, column=i % per, sticky="ew", padx=(0, 4), pady=2)
            if short.get(val) and short[val] != words:
                tip(b, words)
            elif key == "style_id":
                from ..captions import STYLE_NOTES
                note = STYLE_NOTES.get(val)
                if note:
                    tip(b, note)

    def _switch_view(self):
        if self.view.get() == "clip":
            self.diagram.pack_forget()
            self.canvas.pack()
            self.preview()
        else:
            self.canvas.pack_forget()
            self.diagram.pack()
            self.prev_note.configure(text="A plain drawing - it changes as you pick.")

    # ------------------------------------------------------------------ values
    def _fill_styles(self):
        self.maps["style_id"] = {s["id"]: s["name"] for s in self.app.styles}

    def refresh(self):
        self._fill_styles()
        if "style_id" in self.rows:
            self._buttons("style_id")
        self._fill_looks()
        theme.style_text(self.canvas)
        self.diagram.after(50, self.draw)
        if self.view.get() == "draw":
            self.prev_note.configure(text="A plain drawing - it changes as you pick.")

    def _fill_looks(self, select=None):
        items = presets.load()
        default = self.app.settings.get("default_preset") or ""
        self.looks.delete(*self.looks.get_children())
        for p in items:
            self.looks.insert("", "end", iid=p["letter"], text=("★ " if p["letter"] == default else "    ") +
                              presets.label(p))
        want = select or default or (items[0]["letter"] if items else None)
        if want and self.looks.exists(want):
            self.looks.selection_set(want)
            self.looks.see(want)

    def current(self):
        sel = self.looks.selection()
        return presets.get(sel[0]) if sel else None

    def _look_picked(self):
        p = self.current()
        if p:
            self._load(p.get("settings") or {})
            self.saved.configure(text=(p.get("why") or "")[:160])
            self.draw()
            if self.view.get() == "clip":
                self.preview()

    def _load(self, s):
        s = dict(sticky.DEFAULT, **s)
        for key, _, _ in FIELDS:
            mp = self.maps[key]
            val = s.get(key)
            if key == "ratio":
                val = min(mp, key=lambda k: abs(float(k) - float(val or 0.4)))
            elif key == "progress":
                val = "on" if val else "off"
            elif key == "layout":
                val = val or "split_top"
            elif key == "game_mode":
                val = val or "crop"
            elif key == "caption_pos":
                val = val or "split"
            elif key == "hook":
                val = "title" if val == "title" else "off"     # no title unless the look asks for one
            elif key == "hook_style":
                val = val or "box"
            elif key == "cut_pauses":
                val = val if val in mp else "clip"
            elif key == "chat":
                val = "off" if val == "off" else "on"
            elif key in ("sounds", "people", "stream_chat"):
                val = "off" if val == "off" else "on"
            elif key == "chat_theme":
                val = val if val in mp else "classic"
            elif key == "speed":
                val = val if val in mp else "1.0"
            elif key == "style_id":
                val = val or "condensed"
            self.vars[key].set(mp.get(val, next(iter(mp.values()))))

    def values(self):
        s = {"cold_open": "off", "tight": "on"}
        for key, _, _ in FIELDS:
            mp = self.maps[key]
            k = next((k for k, v in mp.items() if v == self.vars[key].get()), "")
            if key == "progress":
                k = k == "on"
            s[key] = k
        return s

    def _changed(self):
        self.saved.configure(text="Changes not saved yet.")
        self.draw()
        if self.view.get() == "clip":
            if getattr(self, "_prev_after", None):
                self.frame.after_cancel(self._prev_after)
            self._prev_after = self.frame.after(500, self.preview)

    # ------------------------------------------------------------------ plain diagram (no video)
    def draw(self):
        from ..layout import BUBBLE, BUBBLE_TOP, caption_y, panels
        c = self.diagram
        c.delete("all")
        v = self.values()
        k = PW / OUT_W
        lay = v.get("layout") or "split_top"
        ratio = float(v.get("ratio") or 0.4)
        pn = panels(lay, ratio)
        st = next((x for x in self.app.styles if x["id"] == v.get("style_id")), {}) or {}

        def box(r, fill, label, sub=""):
            x, y, w, h = (q * k for q in r)
            c.create_rectangle(x, y, x + w, y + h, fill=fill, outline="#2a2d36")
            c.create_text(x + 6, y + h - 4, text=label + ("  " + sub if sub else ""), anchor="sw",
                          fill="#c8c8d0", font=("Segoe UI", 7, "bold"))

        if pn["game"]:
            blur = v.get("game_mode") == "fit_blur"
            box(pn["game"], "#24384f" if not blur else "#1f2a38", "GAMEPLAY",
                "whole picture, blurred behind" if blur else "zoomed to fill")
            if blur:
                x, y, w, h = (q * k for q in pn["game"])
                c.create_rectangle(x + w * 0.08, y + h * 0.3, x + w * 0.92, y + h * 0.7, outline="#5c7a9c",
                                   dash=(3, 2))
        if pn["face"]:
            if lay == "face_bubble":
                x = (OUT_W - BUBBLE) / 2 * k
                y, sz = BUBBLE_TOP * k, BUBBLE * k
                rr = sz * 0.12
                c.create_polygon(x + rr, y, x + sz - rr, y, x + sz, y, x + sz, y + rr, x + sz, y + sz - rr,
                                 x + sz, y + sz, x + sz - rr, y + sz, x + rr, y + sz, x, y + sz, x, y + sz - rr,
                                 x, y + rr, x, y, smooth=True, fill="#4a3b52", outline="#ffffff", width=2)
                c.create_text(x + sz / 2, y + sz / 2, text="FACE", fill="#e8e8ee", font=("Segoe UI", 10, "bold"))
            else:
                box(pn["face"], "#4a3b52", "FACECAM", f"{int(ratio * 100)}% of the screen")
        if v.get("zoom") in ("punch", "push"):
            m = 10
            c.create_rectangle(m, m, PW - m, PH - m, outline="#FFD400", dash=(4, 3))
            c.create_text(PW / 2, PH - 34, text="zooms in on loud moments" if v["zoom"] == "punch" else
                          "slowly pushes in", fill="#FFD400", font=("Segoe UI", 8))
        if v.get("progress"):
            c.create_rectangle(0, 0, PW * 0.6, 4, fill="#FFD400", outline="")
        if v.get("speed") not in (None, "", "1.0"):
            c.create_rectangle(PW - 58, 12, PW - 10, 30, fill="#FFD400", outline="")
            c.create_text(PW - 34, 21, text=f"{v['speed']}×", fill="#111", font=("Segoe UI", 8, "bold"))
        if v.get("hook") == "title":
            hs = v.get("hook_style") or "box"
            y = 34
            if hs == "box":
                c.create_rectangle(PW / 2 - 70, y - 11, PW / 2 + 70, y + 11, fill="#ffffff", outline="")
                c.create_text(PW / 2, y, text="The clip's title", fill="#111111", font=("Segoe UI", 9, "bold"))
            elif hs == "red":
                c.create_rectangle(PW / 2 - 70, y - 11, PW / 2 + 70, y + 11, fill="#e0242b", outline="")
                c.create_text(PW / 2, y, text="The clip's title", fill="#ffffff", font=("Segoe UI", 9, "bold"))
            else:
                c.create_text(PW / 2 + 1, y + 1, text="THE CLIP'S TITLE", fill="#000000", font=("Segoe UI", 11, "bold"))
                c.create_text(PW / 2, y, text="THE CLIP'S TITLE", fill="#ffffff", font=("Segoe UI", 11, "bold"))
            c.create_text(PW / 2, y + 18, text="(first 2.5 s)", fill="#9aa0ad", font=("Segoe UI", 7))
        # captions
        pos = v.get("caption_pos") or "split"
        cy = caption_y(lay, ratio, pos) * k
        words = ["YOU", "SAID", "WHAT?"] if st.get("uppercase", True) else ["you", "said", "what?"]
        txt_c, hi_c = st.get("text_color", "#FFFFFF"), st.get("highlight_color", "#FFE600")
        fnt = ("Segoe UI", -max(11, min(26, int(float(st.get("size", 90)) * k * 0.8))), "bold")
        if st.get("box"):
            c.create_rectangle(PW / 2 - 70, cy - 12, PW / 2 + 70, cy + 12, fill=st.get("box_color", "#000000"),
                               outline="")
            c.create_text(PW / 2, cy, text=" ".join(words), fill=st.get("box_text_color", "#FFFFFF"), font=fnt)
        else:
            full = " ".join(words)
            for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, 2)):
                c.create_text(PW / 2 + dx, cy + dy, text=full, fill=st.get("outline_color", "#000000"), font=fnt)
            c.create_text(PW / 2, cy, text=full, fill=txt_c, font=fnt)
            if st.get("highlight_style") != "none" and st.get("mode") in ("highlight", "reveal", "karaoke", "dim"):
                from tkinter import font as tkfont
                fm = tkfont.Font(font=fnt)
                x0 = PW / 2 - fm.measure(full) / 2
                c.create_text(x0 + fm.measure(words[0] + " "), cy, text=words[1], anchor="w", fill=hi_c, font=fnt)
        c.create_text(PW - 6, cy + 16, text=st.get("name", ""), anchor="e", fill="#9aa0ad", font=("Segoe UI", 7))
        y2 = cy + 26
        if v.get("sounds") != "off":
            c.create_text(PW / 2, y2, text="(laughing)", fill="#d0d0d8", font=("Segoe UI", 8, "italic"))
            y2 += 18
        if v.get("chat") != "off":
            c.create_rectangle(16, y2, 160, y2 + 26, fill="#18181b", outline="#9147ff")
            c.create_text(22, y2 + 7, text="viewer", anchor="w", fill="#bf94ff", font=("Segoe UI", 7, "bold"))
            c.create_text(22, y2 + 18, text="the message TTS read out", anchor="w", fill="#ffffff",
                          font=("Segoe UI", 7))

    def save(self):
        """Save the options to the look picked on the left."""
        p = self.current()
        if not p:
            return self.save_new()
        items = presets.load()
        for x in items:
            if x["letter"] == p["letter"]:
                x["settings"] = dict(x.get("settings") or {}, **self.values())
                x["edited"] = True
        presets.save(items)
        self._after_change(p["letter"], f"Saved {presets.label(p)}.")

    def save_new(self):
        from .dialogs import ask_text
        name = ask_text(self.app.root, "New look", "Call it:", MY_LOOK)
        if not name or not name.strip():
            return
        items = presets.load()
        try:
            p = presets.new(items, name.strip()[:40], settings=self.values())
        except RuntimeError as e:
            self.saved.configure(text=str(e) + " Remove one first.")
            return
        items = presets.load()
        for x in items:
            if x["letter"] == p["letter"]:
                x["why"] = "Your own look, made on the Look tab."
                x["edited"] = True
        presets.save(items)
        self._after_change(p["letter"], f"Saved as {p['letter']} · {p['name']}. Press ★ to make new reels use "
                                        "it.")

    def make_default(self):
        p = self.current()
        if not p:
            return
        if self.saved.cget("text") == "Changes not saved yet." and messagebox.askyesno(
                "Chimpanzee", "Save your changes to this look first?"):
            self.save()
        self.app.settings.set("default_preset", p["letter"])
        self._after_change(p["letter"], f"★ New reels now use {presets.label(p)}.")

    def rename(self):
        from .dialogs import ask_text
        p = self.current()
        if not p:
            return
        name = ask_text(self.app.root, "Rename look", "New name:", p["name"])
        if not name or not name.strip():
            return
        items = presets.load()
        for x in items:
            if x["letter"] == p["letter"]:
                x["name"] = name.strip()[:40]
                x["edited"] = True
        presets.save(items)
        self._after_change(p["letter"], "Renamed.")

    def remove(self):
        p = self.current()
        if not p:
            return
        users = [a["label"] for a in self.app.accounts if a.get("preset") == p["letter"]]
        if not messagebox.askyesno("Chimpanzee", f"Remove the look {presets.label(p)}?" +
                                   (f"\n\nThese accounts use it and will go back to the default look: "
                                    f"{', '.join(users)}" if users else "")):
            return
        items = presets.remove(p["letter"])
        for a in self.app.accounts:
            if a.get("preset") == p["letter"]:
                a["preset"] = None
        if users:
            from ..upload import browser as ub
            ub.save_accounts(self.app.accounts)
        if self.app.settings.get("default_preset") == p["letter"]:
            self.app.settings.set("default_preset", items[0]["letter"] if items else "")
        self._after_change(None, f"Removed {p['name']}.")

    def _after_change(self, letter, note):
        self._fill_looks(select=letter)
        self.saved.configure(text=note)
        try:
            self.app.accounts_tab.refresh()
            self.app.accounts_changed()
        except Exception:
            pass

    # ------------------------------------------------------------------ preview
    def _base(self):
        """The newest clip with captions, or a built-in sample if there's none."""
        ready = [p for p in self.app.projects.values() if (p.get("status") or {}).get("captions") == "done"
                 and (p.get("transcript") or {}).get("words")]
        sel = [self.app.projects[x] for x in self.app.clips.selected() if x in self.app.projects]
        sel = [p for p in sel if p in ready]
        if sel or ready:
            p = sel[0] if sel else max(ready, key=lambda p: p.get("added") or 0)
            return p, p["name"]
        return self._sample_project(), "a sample"

    def _sample_project(self):
        if self._sample:
            return self._sample
        src = paths.WORK_DIR / "look-sample.mp4"
        if not src.exists():
            # a stand-in stream: "gameplay" on the right, a webcam box bottom-left
            vf = ("drawbox=x=0:y=0:w=1920:h=1080:color=0x16324f:t=fill,"
                  "drawbox=x=700:y=120:w=1100:h=820:color=0x2f6f4e:t=fill,"
                  "drawbox=x=880:y=300:w=360:h=360:color=0xd9a441:t=fill,"
                  "drawbox=x=60:y=620:w=560:h=420:color=0x3a3a46:t=fill,"
                  "drawbox=x=250:y=700:w=180:h=220:color=0xe0b494:t=fill")
            ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                              "color=c=black:s=1920x1080:r=30:d=8", "-vf", vf, "-pix_fmt", "yuv420p",
                              str(src)], timeout=60)
        p = projmod.new_project(src, self.app.settings)
        p["layout"]["type"] = "split_top"
        p["layout"]["face_box"] = [60, 620, 560, 420]
        p["layout"]["face_manual"] = True
        p["layout"]["game_box"] = [700, 120, 1100, 820]
        p["layout"]["game_manual"] = True
        projmod.refresh_boxes(p)
        projmod.set_transcript(p, [dict(w, s=w["s"] + 2.6, e=w["e"] + 2.6) for w in sample_words()])
        p["title"] = "Bro jumped off the map"
        self._sample = p
        return p

    def preview(self):
        # one at a time: clicking through options quickly doesn't start a pile of ffmpegs
        if getattr(self, "_busy", False):
            self._again = True
            return
        self._busy, self._again = True, False
        self._tok += 1
        tok = self._tok
        try:
            base, what = self._base()
        except Exception as e:
            self.prev_note.configure(text=f"Couldn't make a sample: {e}")
            self._busy = False
            return
        base = copy.deepcopy(base)
        acc = {"platform": "youtube", "sticky": dict(self.values(), enabled=True)}
        vp = ab.apply(base, sticky.changes_for(acc, base))
        words = [w for w in (vp.get("transcript") or {}).get("words") or [] if w.get("type", "word") == "word"]
        t = max(float(words[0]["s"]) + 0.35, 2.8) if words else 3.0
        t = min(t, float(vp["info"]["duration"]) - 0.1)
        out = paths.WORK_DIR / f"look-{tok}.png"
        self.prev_note.configure(text=f"Making it on {what}…")

        def work():
            img = None
            try:
                render.render_still(vp, t, out, self.app.styles)
                img = Image.open(out).convert("RGB").resize((PW, PH), Image.LANCZOS)
            except Exception as e:
                log.warning("look preview: %s", e)
            finally:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
            self.app.jobs.call(lambda: self._show(tok, img, what))
            self.app.jobs.call(self._preview_done)

        threading.Thread(target=work, daemon=True).start()

    def _preview_done(self):
        self._busy = False
        if self._again:
            self.preview()

    def _show(self, tok, img, what):
        if tok != self._tok:
            return
        if img is None:
            self.prev_note.configure(text="Couldn't make the preview (details in the log).")
            return
        self._img = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._img, anchor="nw")
        self.prev_note.configure(text=f"On {what}. It updates as you change things.")
