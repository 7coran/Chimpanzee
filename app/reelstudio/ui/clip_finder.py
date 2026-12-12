"""Look for clips: every clip on a channel in a time range, with who clipped it, views, length and age.
Tick the good ones, then get them (and post them) in one go."""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .. import importer
from .dialogs import _center


class ClipFinder:
    def __init__(self, app, channel, hours, mine="", only_mine=False):
        self.app = app
        self.channel = channel
        self.mine = mine
        self.clips = []
        self.ticked = set()
        win = tk.Toplevel(app.root)
        self.win = win
        win.title(f"Clips on {channel} - Reel Studio")
        try:
            f = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            f = 1.0
        win.geometry(f"{int(1040 * f)}x{int(600 * f)}")
        win.transient(app.root)
        fr = ttk.Frame(win, padding=12)
        fr.pack(fill="both", expand=True)
        top = ttk.Frame(fr)
        top.pack(fill="x")
        ttk.Label(top, text=f"Clips on {channel}", style="Title.TLabel").pack(side="left")
        self.range = tk.StringVar(value=next((n for n, h in importer.RANGES if h == hours), "Last 24 hours"))
        cb = ttk.Combobox(top, textvariable=self.range, state="readonly", width=16,
                          values=[n for n, _ in importer.RANGES])
        cb.pack(side="left", padx=12)
        cb.bind("<<ComboboxSelected>>", lambda e: self.load())
        self.hide_got = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Hide ones I already have", variable=self.hide_got,
                        command=self.refresh).pack(side="left")
        self.only_mine = tk.BooleanVar(value=bool(only_mine and mine))
        if mine:
            ttk.Checkbutton(top, text=f"Only ones {mine} made", variable=self.only_mine,
                            command=self.refresh).pack(side="left", padx=(12, 0))
        ttk.Button(top, text="Refresh", command=self.load).pack(side="right")
        ttk.Label(fr, style="Muted.TLabel", text="Click a clip's box (or press Space) to tick it. Double-click to watch "
                                                 "it on Twitch. Newest first.").pack(anchor="w", pady=(4, 6))
        cols = (("tick", "", 34), ("pick", "Pick", 52), ("title", "Clip", 310), ("by", "Clipped by", 120),
                ("game", "Game", 120), ("views", "Views", 60), ("len", "Length", 60), ("made", "Made", 90),
                ("have", "", 100))
        self.tree = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings", height=14)
        for c, t, w in cols:
            self.tree.heading(c, text=t, command=(lambda c=c: self.sort(c)) if c in ("views", "made", "len", "pick") else "")
            self.tree.column(c, width=w, anchor="center" if c in ("tick", "views", "len") else "w")
        self.tree.tag_configure("top", foreground="#FFD400")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda e: self._toggle(self.tree.focus()))
        self.tree.bind("<Double-1>", self._watch)
        self.tree.tag_configure("have", foreground="#8a8a8a")
        self.sort_key = "made"
        b = ttk.Frame(fr)
        b.pack(fill="x", pady=(10, 0))
        self.msg = ttk.Label(b, style="Muted.TLabel", text="Looking…")
        self.msg.pack(side="left")
        ttk.Button(b, text="Close", command=win.destroy).pack(side="right")
        bb = ttk.Button(b, text="★ Tick the best for me", command=self.tick_best)
        bb.pack(side="left", padx=(14, 0))
        from .tooltip import tip
        tip(bb, "Ticks the most promising new clips: views that came in fast, plenty of views, and a length that "
                "suits a short. ★★★ in the Pick column = top fifth.")
        ttk.Button(b, text="Get ticked", command=lambda: self.go(False)).pack(side="right", padx=6)
        ttk.Button(b, text="Get ticked and post", style="Accent.TButton", command=lambda: self.go(True)).pack(
            side="right")
        _center(win, app.root)
        self.load()

    def load(self):
        hours = dict(importer.RANGES).get(self.range.get(), 24)
        self.msg.configure(text="Looking…")

        def work():
            try:
                clips = importer.list_twitch_all(self.channel, hours)
                self.app.jobs.call(self._loaded, clips)
            except Exception as e:
                msg = str(e)
                self.app.jobs.call(lambda: self.win.winfo_exists() and self.msg.configure(text=f"✗ {msg[:150]}"))
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, clips):
        if not self.win.winfo_exists():
            return
        self.clips = clips
        self.refresh()

    def sort(self, key):
        self.sort_key = key
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        rows = [c for c in self.clips if not (self.hide_got.get() and c["imported"])
                and not (self.only_mine.get() and (c.get("by") or "").lower() != self.mine)]
        key = {"views": lambda c: -(c.get("views") or 0), "len": lambda c: -(c.get("duration") or 0),
               "made": lambda c: -(c.get("created") or 0), "pick": lambda c: -importer.score(c)}[self.sort_key]
        stars = importer.stars([c for c in self.clips if not c["imported"]])
        for c in sorted(rows, key=key):
            d = c.get("duration") or 0
            st = stars.get(c["key"], "")
            self.tree.insert("", "end", iid=c["key"], tags=("have",) if c["imported"] else
                             ("top",) if st == "★★★" else (), values=(
                "☑" if c["key"] in self.ticked else "☐", st, c["title"][:70], c.get("by") or "—", c.get("game") or "—",
                c.get("views", ""), f"{int(d // 60)}:{int(d % 60):02d}" if d else "", importer.ago(c.get("created")),
                "✓ already got" if c["imported"] else "new"))
        new = sum(1 for c in self.clips if not c["imported"])
        note = ""
        if self.clips and not any(c.get("by") for c in self.clips):
            note = "   (Twitch didn't say who made them this time" + \
                   (f": {importer.LAST_GQL_ERROR[:90]}" if importer.LAST_GQL_ERROR else "") + ")"
        self.msg.configure(text=(f"{len(self.clips)} clips, {new} new · {len(self.ticked)} ticked" + note)
                           if self.clips else "No clips in this time range.")

    def tick_best(self):
        n = int(self.app.settings.get("import_limit") or 5)
        self.ticked = {c["key"] for c in importer.pick_best(self.clips, n)}
        self.sort_key = "pick"
        self.refresh()

    def _click(self, e):
        if self.tree.identify_column(e.x) == "#1":
            row = self.tree.identify_row(e.y)
            if row:
                self._toggle(row)
                return "break"

    def _toggle(self, key):
        if key:
            self.ticked ^= {key}
            self.refresh()
            if self.tree.exists(key):
                self.tree.selection_set(key)
                self.tree.focus(key)

    def _watch(self, e):
        row = self.tree.identify_row(e.y)
        c = next((c for c in self.clips if c["key"] == row), None)
        if c:
            import webbrowser
            webbrowser.open(c["url"])

    def go(self, post):
        items = [c for c in self.clips if c["key"] in self.ticked]
        if not items:
            messagebox.showinfo("Reel Studio", "Tick at least one clip.", parent=self.win)
            return
        again = [c for c in items if c["imported"]]
        if again and not messagebox.askyesno("Reel Studio", f"{len(again)} of these you already have. Get them again?",
                                             parent=self.win):
            items = [c for c in items if not c["imported"]]
            if not items:
                return
        home = self.app.home
        if home.running:
            messagebox.showinfo("Reel Studio", "Another import is running - try again when it's done.", parent=self.win)
            return
        home.start(post, items=items)
        if home.running:
            self.win.destroy()
            self.app.show_tab("recent")
