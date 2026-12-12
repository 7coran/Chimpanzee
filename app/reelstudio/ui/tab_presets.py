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
        ttk.Label(f, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="Each account posts every clip with its own preset. Give two accounts on the same site "
                       "different presets and they become an A/B test: after a week or two, enter each post's "
                       "results and the scores show which preset wins.").pack(anchor="w")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(8, 6))
        b = ttk.Button(bar, text="New preset", command=self.new)
        b.pack(side="left")
        tip(b, "Up to 12 presets, A to L.")
        ttk.Button(bar, text="Edit…", command=self.edit).pack(side="left", padx=6)
        b = ttk.Button(bar, text="Copy", command=self.copy)
        b.pack(side="left")
        tip(b, "Make a new preset starting from this one, then change one thing for a clean test.")
        ttk.Button(bar, text="Delete", command=self.delete).pack(side="left", padx=6)
        b = ttk.Button(bar, text="Enter results…", command=self.results)
        b.pack(side="left", padx=(18, 0))
        tip(b, "Type in views, % who stayed, % watched, shares and so on for each post, from each site's stats.")
        ttk.Button(bar, text="Caption styles…", command=lambda: app.show_tab("styles")).pack(side="right")
        wrap = ttk.Frame(f)
        wrap.pack(fill="both", expand=True)
        cols = ("does", "accounts", "posts", "views", "hook", "watched", "score")
        self.tree = ttk.Treeview(wrap, columns=cols, show="tree headings", height=12, selectmode="browse")
        self.tree.heading("#0", text="Preset")
        self.tree.column("#0", width=210)
        for c, t, w in (("does", "What it does", 340), ("accounts", "Used by", 270), ("posts", "Posts", 55),
                        ("views", "Avg views", 75), ("hook", "Stayed %", 70), ("watched", "Watched %", 75),
                        ("score", "Score", 60)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w" if c in ("does", "accounts") else "center")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.edit())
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
                             values=(sticky.describe(s, self.app.styles), ", ".join(users) or "—", r["posts"] or "—",
                                     _n(m.get("views")), _n(m.get("hook")), _n(m.get("watched")),
                                     "—" if sc is None else int(round(sc))))
        if sel and self.tree.exists(sel):
            self.tree.selection_set(sel)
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
