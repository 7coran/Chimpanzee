"""Look tab: the one place to set how your reels look when you're not A/B testing. Pick a starting point,
change anything, see it on demand (on your newest clip, or a sample if you have none yet), save."""
import copy
import threading
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from .. import ab, ffmpeg_tools, paths, presets, project as projmod, render, sticky
from ..captions import HOOK_STYLES, sample_words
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
    ("cut_pauses", "Pauses", {"clip": "Keep them", "0.7": "Cut ones over 0.7 s", "1.0": "Cut ones over 1 s"}),
    ("speed", "Speed", {"1.0": "Normal", "1.1": "A bit faster (1.1×)", "1.2": "Faster (1.2×)",
                        "1.25": "Fast (1.25×)"}),
    ("chat", "Chat read out by TTS", {"on": "In a little chat window (second subtitles)", "off": "Hidden"}),
]


class LookTab:
    def __init__(self, parent, app):
        self.app = app
        self.frame = ttk.Frame(parent, padding=10)
        f = self.frame
        ttk.Label(f, text="Not A/B testing? Set your look here.", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, style="Muted.TLabel", text="Every new reel gets this look. Accounts with their own preset "
                                                "(Upload) use theirs instead.").pack(anchor="w", pady=(2, 10))
        body = ttk.Frame(f)
        body.pack(fill="both", expand=True)
        prev = ttk.LabelFrame(body, text=" On a clip ", padding=8)
        prev.pack(side="right", fill="y", padx=(12, 0))
        dia = ttk.LabelFrame(body, text=" Layout (changes as you pick) ", padding=8)
        dia.pack(side="right", fill="y", padx=(12, 0))
        self.diagram = tk.Canvas(dia, width=PW, height=PH, highlightthickness=0, bg="#15161a")
        self.diagram.pack()
        ttk.Label(dia, style="Muted.TLabel", wraplength=PW, justify="center",
                  text="A plain drawing - no video needed.").pack(pady=(6, 0))
        form = ttk.Frame(body)
        form.pack(side="left", fill="both", expand=True, anchor="n")

        ttk.Label(form, text="Start from").grid(row=0, column=0, sticky="w", pady=4)
        self.start = tk.StringVar()
        self.start_cb = ttk.Combobox(form, textvariable=self.start, state="readonly", width=40)
        self.start_cb.grid(row=0, column=1, sticky="w", padx=8)
        self.start_cb.bind("<<ComboboxSelected>>", lambda e: self._start_from())
        lk = ttk.Label(form, text="compare all", style="Link.TLabel", cursor="hand2")
        lk.grid(row=0, column=2, sticky="w")
        lk.bind("<Button-1>", lambda e: app.compare_looks())
        ttk.Separator(form).grid(row=1, column=0, columnspan=3, sticky="ew", pady=8)
        self.vars, self.maps, self.boxes = {}, {}, {}
        for i, (key, label, mp) in enumerate(FIELDS):
            ttk.Label(form, text=label).grid(row=2 + i, column=0, sticky="w", pady=3)
            v = tk.StringVar()
            cb = ttk.Combobox(form, textvariable=v, state="readonly", width=40)
            cb.grid(row=2 + i, column=1, sticky="w", padx=8)
            cb.bind("<<ComboboxSelected>>", lambda e: self._changed())
            self.vars[key], self.maps[key], self.boxes[key] = v, mp, cb
        lk = ttk.Label(form, text="compare styles", style="Link.TLabel", cursor="hand2")
        lk.grid(row=2, column=2, sticky="w")
        lk.bind("<Button-1>", lambda e: app.compare_looks(styles=True))
        sp = [i for i, (k, _, _) in enumerate(FIELDS) if k == "speed"][0]
        lk = ttk.Label(form, text="compare speeds", style="Link.TLabel", cursor="hand2")
        lk.grid(row=2 + sp, column=2, sticky="w")
        lk.bind("<Button-1>", lambda e: app.compare_looks(styles="speeds"))
        r = 2 + len(FIELDS)
        self.sound = tk.BooleanVar(value=bool(app.settings.get("sound_tags", True)))
        c = ttk.Checkbutton(form, text="Name sounds as small text - (laughing), (explosion)", variable=self.sound,
                            command=lambda: (app.settings.set("sound_tags", bool(self.sound.get())), self.draw()))
        c.grid(row=r, column=1, columnspan=2, sticky="w", pady=(8, 0))
        tip(c, "A best guess from the sound: clear for laughing, screaming, explosions and music, less sure about "
               "groans vs sighs. Wordless voice shows as (indistinct). Fix one by double-clicking it on the "
               "editor's timeline.")
        bb = ttk.Frame(form)
        bb.grid(row=r + 1, column=0, columnspan=3, sticky="w", pady=(14, 0))
        ttk.Button(bb, text="Save as my look", style="Accent.TButton", command=self.save).pack(side="left")
        self.saved = ttk.Label(bb, style="Muted.TLabel")
        self.saved.pack(side="left", padx=10)

        self.canvas = tk.Canvas(prev, width=PW, height=PH, highlightthickness=0)
        self.canvas.pack()
        self.prev_note = ttk.Label(prev, style="Muted.TLabel", wraplength=PW, justify="center")
        self.prev_note.pack(pady=(6, 4))
        ttk.Button(prev, text="▶ Show me", command=self.preview).pack(fill="x")
        self._tok = 0
        self._sample = None
        self.refresh()

    # ------------------------------------------------------------------ values
    def _fill_styles(self):
        self.maps["style_id"] = {s["id"]: s["name"] for s in self.app.styles}

    def refresh(self):
        self._fill_styles()
        items = presets.load()
        self.start_cb.configure(values=[presets.label(p) for p in items])
        for key, _, _ in FIELDS:
            self.boxes[key].configure(values=list(self.maps[key].values()))
        cur = presets.get(self.app.settings.get("default_preset") or "", items) or (items[0] if items else None)
        if cur:
            self.start.set(presets.label(cur))
            self._load(cur.get("settings") or {})
        self.diagram.after(50, self.draw)
        theme.style_text(self.canvas)
        self.prev_note.configure(text="Press Show me to see it on your newest clip.")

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
                val = "off" if val == "off" else "title"
            elif key == "hook_style":
                val = val or "box"
            elif key == "cut_pauses":
                val = val if val in mp else "clip"
            elif key == "chat":
                val = "off" if val == "off" else "on"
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

    def _start_from(self):
        p = next((x for x in presets.load() if presets.label(x) == self.start.get()), None)
        if p:
            self._load(p.get("settings") or {})
            self._changed()

    def _changed(self):
        self.saved.configure(text="not saved yet")
        self.draw()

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
        if self.sound.get():
            c.create_text(PW / 2, y2, text="(laughing)", fill="#d0d0d8", font=("Segoe UI", 8, "italic"))
            y2 += 18
        if v.get("chat") != "off":
            c.create_rectangle(16, y2, 160, y2 + 26, fill="#18181b", outline="#9147ff")
            c.create_text(22, y2 + 7, text="viewer", anchor="w", fill="#bf94ff", font=("Segoe UI", 7, "bold"))
            c.create_text(22, y2 + 18, text="the message TTS read out", anchor="w", fill="#ffffff",
                          font=("Segoe UI", 7))

    def save(self):
        items = presets.load()
        mine = next((p for p in items if p["name"] == MY_LOOK), None)
        if not mine:
            try:
                mine = presets.new(items, MY_LOOK)
            except RuntimeError as e:
                self.saved.configure(text=str(e))
                return
            items = presets.load()
            mine = next(p for p in items if p["name"] == MY_LOOK)
        mine["settings"] = self.values()
        mine["why"] = "Your own look, set on the Look tab."
        presets.save([p for p in items if p["letter"] != mine["letter"]] + [mine])
        self.app.settings.set("default_preset", mine["letter"])
        self.app.accounts_tab.refresh()
        self.start_cb.configure(values=[presets.label(p) for p in presets.load()])
        self.start.set(presets.label(mine))
        self.saved.configure(text=f"Saved as {mine['letter']} · {MY_LOOK} - new reels use it")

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
        self._tok += 1
        tok = self._tok
        try:
            base, what = self._base()
        except Exception as e:
            self.prev_note.configure(text=f"Couldn't make a sample: {e}")
            return
        base = copy.deepcopy(base)
        acc = {"platform": "youtube", "sticky": dict(self.values(), enabled=True)}
        vp = ab.apply(base, sticky.changes_for(acc, base))
        if not self.sound.get():
            vp["sound_tags"] = False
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

        threading.Thread(target=work, daemon=True).start()

    def _show(self, tok, img, what):
        if tok != self._tok:
            return
        if img is None:
            self.prev_note.configure(text="Couldn't make the preview (details in the log).")
            return
        self._img = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._img, anchor="nw")
        self.prev_note.configure(text=f"On {what}. Change anything and press Show me again.")
