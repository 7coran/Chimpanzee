"""Presets tab: up to 12 presets (A-L), which accounts use each, and how each is doing."""
import tkinter as tk
from tkinter import messagebox, ttk

from .. import ab, presets, sticky
from ..upload import browser as ub
from .tooltip import tip


def _n(v):
    if v in (None, ""):
        return "—"
    return int(v) if float(v) == int(v) else round(float(v), 1)


class PresetsTab:
    def __init__(self, parent, app):
        self.app = app
        self.frame = ttk.Frame(parent, padding=10)
        f = self.frame
        ttk.Label(f, style="Bold.TLabel", text="A preset is a recipe for how a reel looks and starts.").pack(anchor="w")
        ttk.Label(f, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="Each account uses one, so every clip posted there follows it. The ready-made ones are built "
                       "for each site. Two accounts on the same site with different presets = a test: enter a few "
                       "posts' views and the Score column shows the winner.").pack(anchor="w", pady=(2, 0))
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(8, 6))
        b = ttk.Button(bar, text="New preset", command=self.new)
        b.pack(side="left")
        tip(b, "Up to 16 presets, A to P.")
        ttk.Button(bar, text="Edit…", command=self.edit).pack(side="left", padx=6)
        b = ttk.Button(bar, text="Copy", command=self.copy)
        b.pack(side="left")
        tip(b, "Make a new preset starting from this one, then change one thing for a clean test.")
        ttk.Button(bar, text="Delete", command=self.delete).pack(side="left", padx=6)
        b = ttk.Button(bar, text="Enter results…", command=self.results)
        b.pack(side="left", padx=(18, 0))
        tip(b, "Type in views, % who stayed, % watched, shares and so on for each post, from each site's stats.")
        ttk.Button(bar, text="Caption styles…", command=lambda: app.show_tab("styles")).pack(side="right")
        ttk.Button(bar, text="▶ Compare all on a clip", style="Accent.TButton", command=app.compare_looks).pack(
            side="right", padx=6)
        wrap = ttk.Frame(f)
        wrap.pack(fill="both", expand=True)
        # what the selected preset looks like and changes, so it's obvious at a glance
        det = ttk.Frame(f)
        det.pack(fill="x", pady=(8, 0), side="bottom")
        self.pv = tk.Label(det, bd=0, width=180, height=320, bg="#111111")
        self.pv.pack(side="left")
        info = ttk.Frame(det)
        info.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self.d_title = ttk.Label(info, style="Title.TLabel")
        self.d_title.pack(anchor="w")
        self.d_why = ttk.Label(info, wraplength=760, justify="left")
        self.d_why.pack(anchor="w", pady=(2, 8))
        self.d_rows = ttk.Frame(info)
        self.d_rows.pack(anchor="w")
        self.d_note = ttk.Label(info, style="Muted.TLabel", wraplength=760, justify="left")
        self.d_note.pack(anchor="w", pady=(8, 0))
        self._pv_img = None
        self._pv_tok = 0
        cols = ("sites", "does", "accounts", "posts", "views", "hook", "watched", "score")
        self.tree = ttk.Treeview(wrap, columns=cols, show="tree headings", height=12, selectmode="browse")
        self.tree.heading("#0", text="Preset")
        self.tree.column("#0", width=190)
        for c, t, w in (("sites", "Best for", 120), ("does", "What it does", 420), ("accounts", "Used by", 200),
                        ("posts", "Posts", 55),
                        ("views", "Avg views", 75), ("hook", "Stayed %", 70), ("watched", "Watched %", 75),
                        ("score", "Score", 60)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w" if c in ("does", "accounts") else "center")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show())
        self.tree.configure(height=8)
        self.verdict = ttk.Label(f, style="Bold.TLabel", wraplength=1100, justify="left")
        self.verdict.pack(anchor="w", pady=(8, 0))
        ttk.Label(f, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="Score (0-100) weighs what the apps reward most: how much of the reel people watch (40%), "
                       "whether they stay past the first seconds (30%), shares and saves (15%), likes and comments "
                       "(10%) and follows (5%). Compare presets on the same site, and wait for a few hundred views "
                       "per preset before trusting it.").pack(anchor="w", pady=(4, 0))
        self.refresh()

    def _sel(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Reel Studio", "Select a preset first.")
            return None
        return presets.get(sel[0])

    def refresh(self, select=None):
        items = presets.load()
        res = presets.results(items, self.app.accounts, self.app.projects)
        fake = {"variants": [{"metrics": res[p["letter"]]["metrics"]} for p in items]}
        scores = ab.scores(fake) if items else []
        sel = select or (self.tree.selection() or [None])[0]
        self.tree.delete(*self.tree.get_children())
        for p, sc in zip(items, scores):
            r = res[p["letter"]]
            m = r["metrics"]
            users = [f"{a['label']} ({ub.PLATFORMS[a['platform']]['name']})" for a in self.app.accounts
                     if a.get("preset") == p["letter"]]
            s = dict(p.get("settings") or {}, enabled=True)
            self.tree.insert("", "end", iid=p["letter"], text=presets.label(p),
                             values=(presets.sites_text(p), p.get("why") or sticky.describe(s, self.app.styles),
                                     ", ".join(users) or "—", r["posts"] or "—",
                                     _n(m.get("views")), _n(m.get("hook")), _n(m.get("watched")),
                                     "—" if sc is None else int(round(sc))))
        if sel and self.tree.exists(sel):
            self.tree.selection_set(sel)
        elif items:
            self.tree.selection_set(items[0]["letter"])
        scored = [(sc, p) for p, sc in zip(items, scores) if sc is not None]
        views = {p["letter"]: res[p["letter"]]["metrics"].get("views", 0) for p in items}
        if len(scored) >= 2:
            scored.sort(key=lambda x: -x[0])
            best, p = scored[0]
            enough = all(views.get(q["letter"], 0) >= 300 for _, q in scored[:2])
            self.verdict.configure(text=(f"Leading: {presets.label(p)} ({int(round(best))})"
                                         + ("" if enough else " — still early, under 300 average views.")))
        else:
            self.verdict.configure(text="No results yet. After posting, use Enter results… to type in each "
                                        "post's stats.")

    def new(self):
        from .sticky_dialog import StickyDialog
        items = presets.load()
        try:
            p = presets.new(items)
        except RuntimeError as e:
            messagebox.showinfo("Reel Studio", str(e))
            return
        self.refresh(p["letter"])
        StickyDialog(self.app, preset=p, on_save=lambda: self.app.presets_changed(p["letter"]))

    def edit(self):
        p = self._sel()
        if p:
            from .sticky_dialog import StickyDialog
            StickyDialog(self.app, preset=p, on_save=lambda: self.app.presets_changed(p["letter"]))

    def copy(self):
        p = self._sel()
        if not p:
            return
        items = presets.load()
        try:
            q = presets.new(items, f"{p['name']} (copy)", p.get("settings"))
        except RuntimeError as e:
            messagebox.showinfo("Reel Studio", str(e))
            return
        self.app.presets_changed(q["letter"])
        from .sticky_dialog import StickyDialog
        StickyDialog(self.app, preset=q, on_save=lambda: self.app.presets_changed(q["letter"]))

    def delete(self):
        p = self._sel()
        if not p:
            return
        users = [a for a in self.app.accounts if a.get("preset") == p["letter"]]
        msg = f"Delete preset {presets.label(p)}?"
        if users:
            msg += "\n\nThese accounts use it and will go back to each clip's own settings:\n" + \
                   "\n".join(a["label"] for a in users)
        if not messagebox.askyesno("Reel Studio", msg):
            return
        presets.save([x for x in presets.load() if x["letter"] != p["letter"]])
        for a in users:
            a["preset"] = ""
        ub.save_accounts(self.app.accounts)
        self.app.presets_changed()

    def results(self):
        p = self._sel()
        if not p:
            return
        users = [a for a in self.app.accounts if a.get("preset") == p["letter"]]
        if not users:
            messagebox.showinfo("Reel Studio", "No account uses this preset yet.")
            return
        from .tab_ab import AccountResultsDialog
        if len(users) == 1:
            AccountResultsDialog(self.app.ab_tab.acc_panel, users[0])
            return
        m = tk.Menu(self.app.root, tearoff=0)
        for a in users:
            m.add_command(label=f"{a['label']} ({ub.PLATFORMS[a['platform']]['name']})",
                          command=lambda a=a: AccountResultsDialog(self.app.ab_tab.acc_panel, a))
        m.tk_popup(self.app.root.winfo_pointerx(), self.app.root.winfo_pointery())

    # ------------------------------------------------------------------ preview
    def show(self):
        sel = self.tree.selection()
        p = presets.get(sel[0]) if sel else None
        for w in self.d_rows.winfo_children():
            w.destroy()
        if not p:
            return
        self.d_title.configure(text=f"{presets.label(p)}  ·  best for {presets.sites_text(p)}")
        self.d_why.configure(text=p.get("why") or "")
        for r, (k, v) in enumerate(sticky.describe_lines(dict(p.get("settings") or {}, enabled=True),
                                                         self.app.styles)):
            ttk.Label(self.d_rows, text=k, style="Bold.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 14), pady=1)
            ttk.Label(self.d_rows, text=v).grid(row=r, column=1, sticky="w", pady=1)
        self._preview(p)

    def _preview(self, p):
        """A frame of one of your clips with this preset applied (title + captions), or sample captions."""
        if getattr(self.app, "web", None):          # the classic window is hidden: nobody would see it
            return
        import copy
        import threading
        from PIL import Image, ImageTk
        from .. import ab, paths, render
        self._pv_tok += 1
        tok = self._pv_tok
        clip = next((c for c in self.app.projects.values()
                     if c["layout"].get("game_box") and (c.get("transcript") or {}).get("words")), None)
        styles = self.app.styles
        out = paths.WORK_DIR / f"preset-{tok}.png"
        if clip:
            acc = {"preset": p["letter"], "platform": (p.get("sites") or ["all"])[0]}
            try:
                vp = ab.apply(clip, sticky.changes_for(acc, clip))
            except Exception:
                vp = copy.deepcopy(clip)
            words = (vp.get("transcript") or {}).get("words") or []
            t0 = float((vp.get("trim") or [0])[0] or 0)
            t = max(t0 + 0.8, float(words[0]["s"]) + 0.3) if words else t0 + 0.8
            self.d_note.configure(text=f"Preview: '{clip.get('title') or clip['name']}' with this preset.")
        else:
            self.d_note.configure(text="Preview uses sample captions - get a clip and it shows one of yours.")

        def work():
            img = None
            try:
                if clip:
                    render.render_still(vp, t, out, styles)
                else:
                    st = next((s for s in styles if s["id"] == (p.get("settings") or {}).get("style_id")), styles[0])
                    render.style_preview(st, out)
                img = Image.open(out).convert("RGB").resize((180, 320), Image.LANCZOS)
            except Exception as e:
                from ..util import log
                log.warning("preset preview failed: %s", e)
            finally:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass

            def done():
                if tok == self._pv_tok and img is not None and self.pv.winfo_exists():
                    self._pv_img = ImageTk.PhotoImage(img)
                    self.pv.configure(image=self._pv_img, width=180, height=320)
            self.app.jobs.call(done)
        threading.Thread(target=work, daemon=True).start()
