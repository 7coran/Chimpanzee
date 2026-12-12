"""Window: compare looks, caption styles or speeds on one of your clips, right here - a still of each,
side by side, and click one to watch it play. Nothing is rendered to a file unless you ask."""
import copy
import shutil
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from .. import ab, paths, presets, render, sticky
from ..captions import STYLE_NOTES
from ..util import log
from .player_panel import PlayerPanel

TW = 150
TH = int(TW * 16 / 9)
SPEEDS = [(1.0, "Normal", "as it happened"), (1.1, "1.1×", "10% quicker - hardly noticed"),
          (1.2, "1.2×", "snappier"), (1.25, "1.25×", "fast - voices start to sound rushed")]


class CompareWindow:
    def __init__(self, app, mode="looks", pid=None):
        self.app = app
        self._tok = 0
        self._live_dir = None
        self.tiles = []
        self.chosen = None
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        w = self.win = tk.Toplevel(app.root)
        w.title("Compare on a clip - Reel Studio")
        w.geometry(f"{int(1280 * k)}x{int(820 * k)}")
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text="Compare", style="Title.TLabel").pack(side="left")
        self.mode = tk.StringVar(value=mode)
        for val, txt in (("looks", "Looks"), ("styles", "Caption styles"), ("speeds", "Speeds")):
            ttk.Radiobutton(top, text=txt, value=val, variable=self.mode, style="Toolbutton",
                            command=self.build).pack(side="left", padx=(10 if val == "looks" else 4, 0))
        ttk.Label(top, text="   on").pack(side="left")
        self.clips = self._clips()
        self.clip = tk.StringVar()
        cb = ttk.Combobox(top, textvariable=self.clip, values=list(self.clips), state="readonly", width=48)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.build())
        want = pid or next(iter(app.clips.selected()), None)
        self.clip.set(next((n for n, p in self.clips.items() if p == want), next(iter(self.clips), "")))
        ttk.Button(top, text="🎬 Make it one video…", command=self.make_video).pack(side="right")
        self.note = ttk.Label(f, style="Muted.TLabel", text="")
        self.note.pack(anchor="w", pady=(4, 8))

        body = ttk.PanedWindow(f, orient="horizontal")
        body.pack(fill="both", expand=True)
        gridbox = ttk.Frame(body)
        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        body.add(gridbox, weight=3)
        body.add(right, weight=1)
        cv = self.cv = tk.Canvas(gridbox, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(gridbox, orient="vertical", command=cv.yview)
        self.grid = ttk.Frame(cv)
        self.grid.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.create_window((0, 0), window=self.grid, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        cv.bind("<Configure>", lambda e: self._reflow())
        cv.bind("<Enter>", lambda e: cv.bind_all("<MouseWheel>", lambda ev: cv.yview_scroll(
            -1 if ev.delta > 0 else 1, "units")))
        cv.bind("<Leave>", lambda e: cv.unbind_all("<MouseWheel>"))
        from . import theme
        theme.style_text(cv)

        self.panel = PlayerPanel(right, app, box=int(300 * k))
        self.panel.frame.pack(fill="both", expand=True)
        self.panel.empty("Click a picture on the left to watch that one play")
        self.use_btn = ttk.Button(right, text="Use this", style="Accent.TButton", command=self.use)
        self.use_btn.pack(fill="x", pady=(8, 0))
        self.use_note = ttk.Label(right, style="Muted.TLabel", wraplength=int(300 * k), justify="left")
        self.use_note.pack(anchor="w", pady=(4, 0))
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.after(100, self.build)

    # ------------------------------------------------------------------ what to show
    def _clips(self):
        ready = [p for p in self.app.projects.values() if (p.get("status") or {}).get("captions") == "done"
                 and (p.get("transcript") or {}).get("words")]
        ready.sort(key=lambda p: -(p.get("added") or 0))
        return {f"{p['name'][:60]}": p["id"] for p in ready}

    def project(self):
        return self.app.projects.get(self.clips.get(self.clip.get(), ""))

    def variants(self):
        p = self.project()
        m = self.mode.get()
        if m == "looks":
            default = self.app.settings.get("default_preset")
            return [(pr["letter"] + (" ★" if pr["letter"] == default else ""), pr["name"],
                     sticky.short_note(pr.get("settings") or {}, self.app.styles),
                     sticky.changes_for({"preset": pr["letter"], "platform": "youtube"}, p), pr["letter"])
                    for pr in presets.load()]
        if m == "styles":
            return [(str(i + 1), st["name"].split(" (")[0], STYLE_NOTES.get(st["id"], ""),
                     {"style_id": st["id"], "captions_on": True}, st["id"]) for i, st in enumerate(self.app.styles)]
        return [(str(i + 1), name, note, {"edit.speed": sp}, sp) for i, (sp, name, note) in enumerate(SPEEDS)]

    def _still_time(self, p):
        words = [w for w in (p.get("transcript") or {}).get("words") or [] if w.get("type", "word") == "word"]
        if not words:
            return min(3.0, float(p["info"]["duration"]) / 2)
        w = words[min(len(words) - 1, max(0, len(words) // 4))]
        return min(float(w["s"]) + 0.25, float(p["info"]["duration"]) - 0.1)

    # ------------------------------------------------------------------ the grid
    def build(self):
        self._tok += 1
        tok = self._tok
        for c in self.grid.winfo_children():
            c.destroy()
        self.tiles = []
        self.chosen = None
        p = self.project()
        if not p:
            ttk.Label(self.grid, text="None of your clips has captions yet - get one on Home first.").pack(
                padx=10, pady=20)
            return
        m = self.mode.get()
        self.note.configure(text={
            "looks": "Every look on this clip. Click one to watch it play; Use this makes it the ★ look.",
            "styles": "Every caption style, the rest of the look unchanged. Click one to watch it.",
            "speeds": "The same reel at different speeds. Click one to watch it - you need to hear it to judge."}[m])
        self.use_btn.configure(text={"looks": "★ Make this the look for new reels",
                                     "styles": "Use this caption style", "speeds": "Use this speed"}[m])
        t = self._still_time(p)
        for tag, name, note, ch, key in self.variants():
            fr = tk.Frame(self.grid, bg="#1b1c21", highlightthickness=2, highlightbackground="#1b1c21",
                          cursor="hand2")
            img = tk.Canvas(fr, width=TW, height=TH, bg="#0d0d10", highlightthickness=0, cursor="hand2")
            img.pack(padx=6, pady=(6, 4))
            img.create_text(TW / 2, TH / 2, text="…", fill="#777", font=("Segoe UI", 14))
            tk.Label(fr, text=f"{tag}  {name}", bg="#1b1c21", fg="#ffffff", font=("Segoe UI", 10, "bold"),
                     anchor="w", cursor="hand2").pack(fill="x", padx=6)
            tk.Label(fr, text=note[:44], bg="#1b1c21", fg="#9aa0ad", font=("Segoe UI", 8), anchor="w",
                     wraplength=TW, justify="left", cursor="hand2").pack(fill="x", padx=6, pady=(0, 6))
            tile = {"frame": fr, "canvas": img, "changes": ch, "key": key, "name": name, "tag": tag}
            self.tiles.append(tile)
            for wdg in [fr] + list(fr.winfo_children()):
                wdg.bind("<Button-1>", lambda e, tl=tile: self.pick(tl))
        self._reflow()
        base = copy.deepcopy(p)
        styles = self.app.styles

        def work():
            for tl in list(self.tiles):
                if tok != self._tok:
                    return
                if self.mode.get() == "speeds" and tl is not self.tiles[0]:
                    img = self.tiles[0].get("img")
                else:
                    out = paths.WORK_DIR / f"cmp-{tok}-{len(tl['tag'])}-{abs(hash(str(tl['key']))) % 10 ** 8}.png"
                    img = None
                    try:
                        vp = ab.apply(base, tl["changes"])
                        render.render_still(vp, t, out, styles)
                        img = Image.open(out).convert("RGB").resize((TW, TH), Image.LANCZOS)
                    except Exception as e:
                        log.warning("compare still: %s", e)
                    finally:
                        try:
                            out.unlink(missing_ok=True)
                        except OSError:
                            pass
                self.app.jobs.call(lambda tl=tl, img=img: self._got(tok, tl, img))

        threading.Thread(target=work, daemon=True).start()

    def _got(self, tok, tl, img):
        if tok != self._tok or not tl["canvas"].winfo_exists():
            return
        tl["img"] = img
        c = tl["canvas"]
        c.delete("all")
        if img is None:
            c.create_text(TW / 2, TH / 2, text="couldn't\nmake it", fill="#888", justify="center")
            return
        tl["tk"] = ImageTk.PhotoImage(img)
        c.create_image(0, 0, image=tl["tk"], anchor="nw")
        if self.mode.get() == "speeds":
            c.create_rectangle(0, TH - 34, TW, TH, fill="#000000", stipple="gray50", outline="")
            c.create_text(TW / 2, TH - 17, text=f"▶ {tl['name']}", fill="#FFD400", font=("Segoe UI", 12, "bold"))

    def _reflow(self):
        W = max(200, self.cv.winfo_width())
        per = max(1, W // (TW + 22))
        for i, tl in enumerate(self.tiles):
            tl["frame"].grid(row=i // per, column=i % per, padx=5, pady=5, sticky="n")

    # ------------------------------------------------------------------ watching one
    def pick(self, tl):
        for x in self.tiles:
            x["frame"].configure(highlightbackground="#FFD400" if x is tl else "#1b1c21")
        self.chosen = tl
        p = self.project()
        if not p:
            return
        vp = ab.apply(copy.deepcopy(p), tl["changes"])
        settings = dict(self.app.settings.data, save_srt=False, loudnorm=False, fps="30")
        size = tuple(self.panel.player.size)
        old, self._live_dir = self._live_dir, None
        self.panel.empty("Getting it ready…")
        self.use_note.configure(text="")

        def work():
            if old:
                shutil.rmtree(old, ignore_errors=True)
            try:
                live = render.render(vp, None, settings, self.app.styles, live_size=(size[0] // 2 * 2,
                                                                                    size[1] // 2 * 2))
            except Exception as e:
                log.warning("compare play: %s", e)
                live = None
            self.app.jobs.call(lambda: self._play(tl, live))

        threading.Thread(target=work, daemon=True).start()

    def _play(self, tl, live):
        if tl is not self.chosen or not self.win.winfo_exists():
            return
        if not live:
            self.panel.empty("Couldn't play that one (details in the log).")
            return
        self._live_dir = live["dir"]
        self.panel.load_live(live, f"{tl['tag']}  {tl['name']}", "click the picture to pause")

    # ------------------------------------------------------------------ using one
    def use(self):
        tl = self.chosen
        if not tl:
            messagebox.showinfo("Reel Studio", "Click one on the left first.", parent=self.win)
            return
        m = self.mode.get()
        look = self.app.look
        if m == "looks":
            self.app.settings.set("default_preset", tl["key"])
            look._fill_looks(select=tl["key"])
            look._look_picked()
            self.use_note.configure(text=f"★ New reels now use {tl['name']}.")
        else:
            key = "style_id" if m == "styles" else "speed"
            val = tl["key"] if m == "styles" else str(tl["key"])
            mp = look.maps[key]
            if val in mp:
                look.vars[key].set(mp[val])
                look._changed()
            self.use_note.configure(text=f"Set on the Look tab ({tl['name']}). Press Save changes there to keep "
                                         "it.")

    def make_video(self):
        p = self.project()
        if not p:
            return
        n = len(self.tiles)
        if not messagebox.askyesno("Reel Studio", f"🎬 Render all {n} versions into one side-by-side video "
                                                  f"file? It takes a minute or two.", parent=self.win):
            return
        m = self.mode.get()
        {"looks": self.app.render_every_preset, "styles": self.app.render_every_style,
         "speeds": self.app.render_every_speed}[m](p["id"])

    def close(self):
        self._tok += 1
        self.panel.close()
        if self._live_dir:
            shutil.rmtree(self._live_dir, ignore_errors=True)
        self.win.destroy()
