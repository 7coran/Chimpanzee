"""A/B tests tab: make versions of a clip, post them, enter results, keep score."""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from .. import ab
from ..captions import HOOK_STYLES
from ..layout import LAYOUTS, SPLITS
from ..upload import browser as ub
from . import theme
from .dialogs import _center

TIPS = ("How to run a fair test\n"
        "• Change one thing at a time — the presets do this for you.\n"
        "• Instagram: post every version as a Trial Reel. Trials go to people who don't follow you, "
        "so each version gets a comparable cold audience. Stats appear after about a day.\n"
        "• YouTube, TikTok, Facebook: there's no built-in test for Shorts/reels, so either post the "
        "versions to different accounts, or to one account a day apart, and compare them at the same "
        "age (e.g. 48 hours each).\n"
        "• What counts most right now: how many people stay past the opening (YouTube calls it "
        "'viewed vs swiped away') and how much of the video they watch. Shares and saves come next.\n"
        "• Wait for a few hundred views per version before trusting a winner.")


class ABTab:
    def __init__(self, parent, app):
        self.app = app
        self.tests = ab.load_tests()
        self.frame = ttk.Frame(parent, padding=6)
        self.sub = ttk.Notebook(self.frame)
        self.sub.pack(fill="both", expand=True)
        vf = ttk.Frame(self.sub, padding=6)
        self.sub.add(vf, text=" Version tests (one clip, 2-3 versions) ")
        self.acc_panel = AccountTests(self.sub, app)
        self.sub.add(self.acc_panel.frame, text=" Account tests (sticky settings per account) ")
        bar = ttk.Frame(vf)
        bar.pack(fill="x")
        ttk.Button(bar, text="＋ Quick test…", style="Accent.TButton", command=self.quick_test).pack(side="left")
        self.next_btn = ttk.Button(bar, text="Next step", style="Accent.TButton", command=self.do_next)
        self.next_btn.pack(side="left", padx=6)
        more = ttk.Menubutton(bar, text="More")
        mm = tk.Menu(more, tearoff=0)
        for text, cmd in (("New test (choose everything yourself)…", self.new_test),
                          ("Render versions", self.render_versions), ("Post versions…", self.post_versions),
                          ("Enter results…", self.enter_results), ("Pick winner…", self.pick_winner)):
            mm.add_command(label=text, command=cmd)
        more["menu"] = mm
        more.pack(side="left")
        ttk.Button(bar, text="Delete test", command=self.delete).pack(side="right")
        self.banner = ttk.Label(vf, style="Bold.TLabel")
        self.banner.pack(anchor="w", pady=(4, 0))
        pw = ttk.PanedWindow(vf, orient="horizontal")
        pw.pack(fill="both", expand=True, pady=(6, 0))
        left = ttk.Frame(pw)
        pw.add(left, weight=1)
        self.tree = ttk.Treeview(left, columns=("status", "result"), show="tree headings", height=10)
        self.tree.heading("#0", text="Test")
        self.tree.column("#0", width=240)
        self.tree.heading("status", text="Next step")
        self.tree.column("status", width=150)
        self.tree.bind("<Double-1>", lambda e: self.do_next())
        self.tree.heading("result", text="Result")
        self.tree.column("result", width=70)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show())
        lf = ttk.LabelFrame(left, text=" What's winning so far ", padding=6)
        lf.pack(fill="x", pady=(6, 0))
        self.learn = ttk.Label(lf, justify="left", wraplength=330, text="Finish a few tests to see patterns here.")
        self.learn.pack(anchor="w")

        right = ttk.Frame(pw)
        pw.add(right, weight=3)
        self.head = ttk.Label(right, style="Title.TLabel")
        self.head.pack(fill="x")
        self.why = ttk.Label(right, wraplength=760, justify="left")
        self.why.pack(anchor="w", pady=(2, 6))
        cols = ("diff", "video", "posted", "views", "hook", "watched", "shares", "score")
        self.vt = ttk.Treeview(right, columns=cols, show="tree headings", height=4)
        self.vt.heading("#0", text="Version")
        self.vt.column("#0", width=70)
        for c, t, w in (("diff", "What's different", 230), ("video", "Video", 55), ("posted", "Posted to", 130),
                        ("views", "Views", 55), ("hook", "Stayed %", 65), ("watched", "Watched %", 70),
                        ("shares", "Shares+saves", 85), ("score", "Score", 55)):
            self.vt.heading(c, text=t)
            self.vt.column(c, width=w, anchor="w")
        self.vt.pack(fill="x")
        self.vt.bind("<Double-1>", lambda e: self.edit_version())
        vb = ttk.Frame(right)
        vb.pack(fill="x", pady=4)
        ttk.Button(vb, text="Change this version…", command=self.edit_version).pack(side="left")
        ttk.Button(vb, text="Play", command=self.play_version).pack(side="left", padx=4)
        ttk.Button(vb, text="Open its post", command=self.open_post).pack(side="left")
        self.verdict = ttk.Label(right, style="Bold.TLabel", wraplength=760, justify="left")
        self.verdict.pack(anchor="w", pady=(6, 6))
        tl = ttk.Label(right, text="Tips for fair tests", style="Link.TLabel", cursor="hand2")
        tl.pack(anchor="w")
        tl.bind("<Button-1>", lambda e: messagebox.showinfo("A/B test tips", TIPS))
        self.refresh()

    # ------------------------------------------------------------------ data
    def save(self):
        ab.save_tests(self.tests)

    def current(self):
        sel = self.tree.selection()
        return next((t for t in self.tests if sel and t["id"] == sel[0]), None)

    def cur_version(self):
        t = self.current()
        sel = self.vt.selection()
        if not t or not sel:
            return t, None
        return t, next((v for v in t["variants"] if v["id"] == sel[0]), None)

    def refresh(self, select=None):
        self.acc_panel.refresh()
        keep = select or (self.tree.selection()[0] if self.tree.selection() else None)
        self.tree.delete(*self.tree.get_children())
        for t in reversed(self.tests):
            res = t.get("winner") or "—"
            self.tree.insert("", "end", iid=t["id"], text=t["name"], values=(self._status(t), res))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        elif self.tests:
            self.tree.selection_set(self.tests[-1]["id"])
        self._learn()
        due = [t for t in self.tests if ab.next_step(t)[0] in ("results", "winner")]
        self.banner.configure(text=(f"{len(due)} test{'s are' if len(due) != 1 else ' is'} ready for results - "
                                    "double-click it, or press Next step." if due else
                                    "Quick test: pick a clip and accounts, Chimpanzee does the rest."))
        self.show()

    def _rendering(self, t):
        return any(j.lane == "render" and t["id"] in j.title for j in self.app.jobs.active())

    def _status(self, t):
        return ab.next_step(t, self._rendering(t))[1]

    def _old_status(self, t):
        vs = t["variants"]
        if t.get("winner"):
            return "Finished"
        if any(v.get("metrics") for v in vs):
            return "Results in"
        if any(p.get("status") == "scheduled" for v in vs for p in v.get("posts", [])):
            return "Scheduled"
        if any(v.get("posts") for v in vs):
            return "Posted"
        if all(v.get("output") for v in vs):
            return "Rendered"
        if any(j.lane == "render" and t["id"] in j.title for j in self.app.jobs.active()):
            return "Rendering"
        return "Draft"

    def _learn(self):
        data = ab.learnings(self.tests)
        if not data:
            self.learn.configure(text="Finish a few tests to see patterns here.")
            return
        lines = []
        for var, d in data.items():
            lines.append(f"{var}: the changed version won {d['b_wins']} of {d['tests']}")
        self.learn.configure(text="\n".join(lines))

    def show(self):
        t = self.current()
        if hasattr(self, "next_btn"):
            key, text = ab.next_step(t, self._rendering(t)) if t else ("", "Next step")
            self.next_btn.configure(text=("▶ " + text) if key in ("render", "post", "results", "winner") else text)
            self.next_btn.state(["!disabled"] if key in ("render", "post", "results", "winner") else ["disabled"])
        self.vt.delete(*self.vt.get_children())
        if not t:
            self.head.configure(text="No test selected")
            self.why.configure(text="Click '+ Quick test…' to make two or three versions of a clip that differ in one thing.")
            self.verdict.configure(text="")
            return
        self.head.configure(text=t["name"])
        self.why.configure(text=ab.PRESETS.get(t.get("preset"), {}).get("why", ""))
        sc = ab.scores(t)
        for v, s in zip(t["variants"], sc):
            m = v.get("metrics") or {}
            posts = v.get("posts") or []
            posted = ", ".join(f"{p['label']}{' (trial)' if p.get('trial') else ''}"
                               + (" ⏰" if p.get("status") == "scheduled" else "")
                               + (" ✗" if p.get("status") == "failed" else "") for p in posts) or "—"
            vid = "Ready" if v.get("output") else "—"
            ss = (m.get("shares") or 0) + (m.get("saves") or 0)
            self.vt.insert("", "end", iid=v["id"], text=v["label"],
                           values=(ab.describe(v["changes"], self.app.styles), vid, posted, m.get("views", ""),
                                   m.get("hook", ""), m.get("watched", ""), ss if m else "",
                                   "" if s is None else s))
        _, msg = ab.verdict(t)
        if t.get("winner"):
            msg = f"Winner: {t['winner']}. " + msg
        self.verdict.configure(text=msg)

    # ------------------------------------------------------------------ actions
    def do_next(self):
        t = self.current()
        if not t:
            return
        key = ab.next_step(t, self._rendering(t))[0]
        {"render": self.render_versions, "post": self.post_versions, "results": self.enter_results,
         "winner": self.pick_winner}.get(key, lambda: None)()

    def quick_test(self, pid=None):
        if not self.app.projects:
            messagebox.showinfo("Chimpanzee", "Add a clip first.")
            return
        QuickTestDialog(self, pid)

    def new_test(self, pid=None):
        if not self.app.projects:
            messagebox.showinfo("Chimpanzee", "Add a clip first.")
            return
        NewTestDialog(self, pid)

    def render_versions(self, t=None):
        t = t or self.current()
        if not t:
            return
        if t["pid"] not in self.app.projects:
            messagebox.showwarning("Chimpanzee", "The clip for this test has been removed from the list.")
            return
        for v in t["variants"]:
            self.app.render_variant(t, v)
        self.refresh(t["id"])

    def post_versions(self):
        t = self.current()
        if not t:
            return
        if not all(v.get("output") for v in t["variants"]):
            messagebox.showinfo("Chimpanzee", "Render the versions first.")
            return
        if not self.app.accounts:
            messagebox.showinfo("Chimpanzee", "Add your accounts under Clips → Upload first.")
            return
        PostTestDialog(self, t)

    def enter_results(self):
        t = self.current()
        if t:
            ResultsDialog(self, t)

    def pick_winner(self):
        t = self.current()
        if not t:
            return
        auto, _ = ab.verdict(t)
        WinnerDialog(self, t, auto)

    def delete(self):
        t = self.current()
        if t and messagebox.askyesno("Chimpanzee", f"Delete the test '{t['name']}'?\n\nRendered videos are kept."):
            self.tests.remove(t)
            self.save()
            self.refresh()

    def edit_version(self):
        t, v = self.cur_version()
        if v:
            VersionDialog(self, t, v)

    def play_version(self):
        from pathlib import Path
        from ..util import open_path
        t, v = self.cur_version()
        if v and v.get("output") and Path(v["output"]).exists():
            open_path(v["output"])

    def open_post(self):
        t, v = self.cur_version()
        if not v or not v.get("posts"):
            return
        p = v["posts"][-1]
        acc = next((a for a in self.app.accounts if a["id"] == p["account"]), None)
        url = p.get("url") or ub.PLATFORMS[p["platform"]]["home"]
        if acc:
            try:
                ub.BrowserSession(acc, self.app.settings.get("browser", "auto")).start(url)
            except Exception as e:
                messagebox.showerror("Chimpanzee", str(e))


# ---------------------------------------------------------------------- dialogs
def _dialog(parent, title):
    win = tk.Toplevel(parent)
    win.title(title)
    win.transient(parent)
    win.configure(bg=theme.current["bg"])
    f = ttk.Frame(win, padding=12)
    f.pack(fill="both", expand=True)
    return win, f


class QuickTestDialog:
    """One screen: clip + accounts -> versions made, rendered and posted; results asked for 48 h later."""

    def __init__(self, tab, pid=None):
        self.tab = tab
        app = tab.app
        win, f = _dialog(app.root, "Quick A/B test")
        self.win = win
        names = {p["name"]: pid_ for pid_, p in app.projects.items()}
        self.names = names
        tested = {t["pid"] for t in tab.tests}
        sel = app.clips.tree.selection() if hasattr(app.clips, "tree") else ()
        pid = pid or next((s for s in sel if s in app.projects), None) or next(
            (k for k in reversed(list(app.projects)) if k not in tested), next(reversed(list(app.projects))))
        ttk.Label(f, text="Clip").grid(row=0, column=0, sticky="w")
        self.clip = tk.StringVar(value=app.projects[pid]["name"])
        ttk.Combobox(f, textvariable=self.clip, values=list(names), state="readonly", width=52).grid(
            row=0, column=1, sticky="w", padx=6)
        ttk.Label(f, text="What to test").grid(row=1, column=0, sticky="w", pady=(10, 0))
        sug = ab.suggest_preset(tab.tests)
        self.choices = {f"Let Chimpanzee choose ({ab.PRESETS[sug]['name']})": sug}
        self.choices.update({pr["name"]: k for k, pr in ab.PRESETS.items() if k != "custom"})
        self.what = tk.StringVar(value=next(iter(self.choices)))
        cb = ttk.Combobox(f, textvariable=self.what, values=list(self.choices), state="readonly", width=52)
        cb.grid(row=1, column=1, sticky="w", padx=6, pady=(10, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._why())
        self.why = ttk.Label(f, wraplength=460, justify="left", style="Muted.TLabel")
        self.why.grid(row=2, column=1, sticky="w", padx=6, pady=(4, 0))
        ttk.Label(f, text="Post to").grid(row=3, column=0, sticky="nw", pady=(12, 0))
        box = ttk.Frame(f)
        box.grid(row=3, column=1, sticky="w", padx=6, pady=(12, 0))
        home = set(app.settings.get("home_accounts") or [])
        self.acc = {}
        for a in app.accounts:
            v = tk.BooleanVar(value=(a["id"] in home) if home else a["platform"] == "instagram")
            ttk.Checkbutton(box, text=f"{ub.PLATFORMS[a['platform']]['name']} — {a['label']}", variable=v).pack(
                anchor="w")
            self.acc[a["id"]] = v
        if not app.accounts:
            ttk.Label(box, text="No accounts yet - add them under Clips → Upload.").pack(anchor="w")
        ttk.Label(f, wraplength=460, justify="left", style="Muted.TLabel", text=(
            "2+ accounts: each gets a different version at the same time (fairest).  1 account: every version goes "
            "there - as Instagram Trial Reels together, or a day apart on other sites.  You'll be reminded to enter "
            "the results after 48 hours.")).grid(row=4, column=1, sticky="w", padx=6, pady=(4, 0))
        self.review = tk.BooleanVar(value=bool(app.settings.get("review_before_post", True)))
        ttk.Checkbutton(f, text="Let me check each post before it goes live", variable=self.review).grid(
            row=5, column=1, sticky="w", padx=6, pady=(8, 0))
        b = ttk.Frame(f)
        b.grid(row=6, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Start the test", style="Accent.TButton", command=self.go).pack(side="right", padx=6)
        self._why()
        _center(win, app.root)
        win.grab_set()

    def _why(self):
        self.why.configure(text=ab.PRESETS[self.choices[self.what.get()]]["why"])

    def go(self):
        app = self.tab.app
        p = app.projects[self.names[self.clip.get()]]
        preset = self.choices[self.what.get()]
        accounts = [a for a in app.accounts if self.acc.get(a["id"]) and self.acc[a["id"]].get()]
        try:
            t = ab.make_test(p, preset, app.styles, hook_text=(p.get("title") or "")[:60])
        except Exception as e:
            if preset != "hook_text":  # e.g. no stand-out moment - fall back to something that always works
                t = ab.make_test(p, "hook_text", app.styles, hook_text=(p.get("title") or p["name"])[:60])
                messagebox.showinfo("Chimpanzee", f"{e}\n\nTesting a hook title instead.", parent=self.win)
            else:
                messagebox.showerror("Chimpanzee", str(e), parent=self.win)
                return
        if accounts:
            ab.plan_posts(t, accounts, review=bool(self.review.get()))
        self.tab.tests.append(t)
        self.tab.save()
        self.win.destroy()
        self.tab.render_versions(t)
        app.status("A/B test started: rendering the versions" + (", then posting them." if accounts else
                                                                 ". Post them when they're ready."))


class NewTestDialog:
    def __init__(self, tab, pid=None):
        self.tab = tab
        app = tab.app
        win, f = _dialog(app.root, "New A/B test")
        self.win = win
        names = {p["name"]: pid_ for pid_, p in app.projects.items()}
        self.names = names
        ttk.Label(f, text="Clip").grid(row=0, column=0, sticky="w")
        self.clip = tk.StringVar(value=app.projects[pid]["name"] if pid in app.projects else next(iter(names)))
        ttk.Combobox(f, textvariable=self.clip, values=list(names), state="readonly", width=50).grid(
            row=0, column=1, sticky="w", padx=6)
        ttk.Label(f, text="What to test").grid(row=1, column=0, sticky="nw", pady=(10, 0))
        box = ttk.Frame(f)
        box.grid(row=1, column=1, sticky="w", padx=6, pady=(10, 0))
        self.preset = tk.StringVar(value="cold_open")
        for key, pr in ab.PRESETS.items():
            ttk.Radiobutton(box, text=pr["name"], value=key, variable=self.preset, command=self._why).pack(anchor="w")
        self.why = ttk.Label(f, wraplength=440, justify="left", style="Muted.TLabel")
        self.why.grid(row=2, column=1, sticky="w", padx=6, pady=(6, 0))
        ttk.Label(f, text="Hook title").grid(row=3, column=0, sticky="w", pady=(10, 0))
        self.hook = tk.StringVar()
        ttk.Entry(f, textvariable=self.hook, width=52).grid(row=3, column=1, sticky="w", padx=6, pady=(10, 0))
        ttk.Label(f, text="e.g. 'He did NOT just say that' — used by the hook-title tests",
                  style="Muted.TLabel").grid(row=4, column=1, sticky="w", padx=6)
        ttk.Label(f, text="Other caption style").grid(row=5, column=0, sticky="w", pady=(8, 0))
        self.style = tk.StringVar(value=next((s["name"] for s in app.styles if s["id"] == "one_word"), ""))
        ttk.Combobox(f, textvariable=self.style, values=[s["name"] for s in app.styles], state="readonly",
                     width=36).grid(row=5, column=1, sticky="w", padx=6, pady=(8, 0))
        self.third = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Add a third version (C) to change by hand", variable=self.third).grid(
            row=6, column=1, sticky="w", padx=6, pady=(8, 0))
        self.render_now = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Render the versions straight away", variable=self.render_now).grid(
            row=7, column=1, sticky="w", padx=6)
        b = ttk.Frame(f)
        b.grid(row=8, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Create", command=self.create).pack(side="right", padx=6)
        self._why()
        _center(win, app.root)
        win.grab_set()

    def _why(self):
        self.why.configure(text=ab.PRESETS[self.preset.get()]["why"])

    def create(self):
        app = self.tab.app
        p = app.projects[self.names[self.clip.get()]]
        alt = next((s["id"] for s in app.styles if s["name"] == self.style.get()), None)
        try:
            t = ab.make_test(p, self.preset.get(), app.styles, hook_text=self.hook.get().strip(), alt_style=alt,
                             third=self.third.get())
        except Exception as e:
            messagebox.showerror("Chimpanzee", str(e), parent=self.win)
            return
        if not (p.get("transcript") or {}).get("words") and self.preset.get() in ("dead_air", "max_retention"):
            messagebox.showwarning("Chimpanzee", "This clip has no captions yet, so the silences can't be found. "
                                                  "Make captions first for the best result.", parent=self.win)
        self.tab.tests.append(t)
        self.tab.save()
        self.win.destroy()
        self.tab.refresh(t["id"])
        if self.render_now.get():
            self.tab.render_versions(t)


class VersionDialog:
    """Change what's different in one version."""

    def __init__(self, tab, test, var):
        self.tab, self.test, self.var = tab, test, var
        app = tab.app
        p = app.projects.get(test["pid"])
        if not p:
            messagebox.showwarning("Chimpanzee", "The clip for this test has been removed.")
            return
        self.base = ab.apply(p, var["changes"])
        ed = self.base.get("edit") or {}
        win, f = _dialog(app.root, f"Version {var['label']}")
        self.win = win
        self.hook = tk.StringVar(value=ed.get("hook_text", ""))
        self.hook_style = tk.StringVar(value=HOOK_STYLES.get(ed.get("hook_style", "box")))
        self.cold = tk.BooleanVar(value=bool(ed.get("cold_open")))
        co = ed.get("cold_open") or [0, 0]
        self.cs, self.ce = tk.StringVar(value=f"{co[0]:.2f}"), tk.StringVar(value=f"{co[1]:.2f}")
        self.tight = tk.BooleanVar(value=bool(ed.get("tight")))
        self.cut = tk.BooleanVar(value=bool(ed.get("cut_pauses")))
        self.style = tk.StringVar(value=next((s["name"] for s in app.styles if s["id"] == self.base.get("style_id")), ""))
        self.layout = tk.StringVar(value=LAYOUTS.get(self.base["layout"]["type"]))
        r = min(SPLITS, key=lambda k: abs(k - float(self.base["layout"].get("ratio", 0.4))))
        self.split = tk.StringVar(value=SPLITS[r])
        self.title = tk.StringVar(value=self.base.get("title", ""))
        rows = [("Hook title", ttk.Entry(f, textvariable=self.hook, width=46)),
                ("Hook look", ttk.Combobox(f, textvariable=self.hook_style, values=list(HOOK_STYLES.values()),
                                           state="readonly", width=30)),
                ("", ttk.Checkbutton(f, text="Open on a moment from later (cold open)", variable=self.cold)),
                ("   from / to (s)", None),
                ("", ttk.Checkbutton(f, text="Start on the first word, end after the last", variable=self.tight)),
                ("", ttk.Checkbutton(f, text="Cut pauses longer than 0.7 s", variable=self.cut)),
                ("Caption style", ttk.Combobox(f, textvariable=self.style, values=[s["name"] for s in app.styles],
                                               state="readonly", width=36)),
                ("Layout", ttk.Combobox(f, textvariable=self.layout, values=list(LAYOUTS.values()), state="readonly",
                                        width=36)),
                ("Face size", ttk.Combobox(f, textvariable=self.split, values=list(SPLITS.values()), state="readonly",
                                           width=16)),
                ("Title", ttk.Entry(f, textvariable=self.title, width=46))]
        for i, (lab, w) in enumerate(rows):
            ttk.Label(f, text=lab).grid(row=i, column=0, sticky="w", pady=3)
            if w is None:
                fr = ttk.Frame(f)
                fr.grid(row=i, column=1, sticky="w", padx=6)
                ttk.Entry(fr, textvariable=self.cs, width=8).pack(side="left")
                ttk.Entry(fr, textvariable=self.ce, width=8).pack(side="left", padx=4)
                ttk.Button(fr, text="Find the best moment", command=self._find).pack(side="left")
            else:
                w.grid(row=i, column=1, sticky="w", padx=6)
        b = ttk.Frame(f)
        b.grid(row=len(rows), column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def _find(self):
        from .. import edit as edit_mod
        hl = edit_mod.find_highlight(self.base)
        if hl:
            self.cs.set(f"{hl[0]:.2f}")
            self.ce.set(f"{hl[1]:.2f}")
            self.cold.set(True)

    def save(self):
        app = self.tab.app
        p = app.projects[self.test["pid"]]
        ch = {}
        base_ed = (p.get("edit") or {})
        if self.hook.get().strip() != base_ed.get("hook_text", ""):
            ch["edit.hook_text"] = self.hook.get().strip()
        hs = next((k for k, v in HOOK_STYLES.items() if v == self.hook_style.get()), "box")
        if hs != base_ed.get("hook_style", "box"):
            ch["edit.hook_style"] = hs
        if self.cold.get():
            try:
                ch["edit.cold_open"] = [float(self.cs.get()), float(self.ce.get())]
            except ValueError:
                messagebox.showerror("Chimpanzee", "The cold open times need to be numbers.", parent=self.win)
                return
        elif base_ed.get("cold_open"):
            ch["edit.cold_open"] = None
        if self.tight.get() != bool(base_ed.get("tight")):
            ch["edit.tight"] = self.tight.get()
        if self.cut.get() != bool(base_ed.get("cut_pauses")):
            ch["edit.cut_pauses"] = self.cut.get()
            ch["edit.pause"] = 0.7
        sid = next((s["id"] for s in app.styles if s["name"] == self.style.get()), None)
        if sid and sid != p.get("style_id"):
            ch["style_id"] = sid
        lt = next((k for k, v in LAYOUTS.items() if v == self.layout.get()), None)
        if lt and lt != p["layout"]["type"]:
            ch["layout.type"] = lt
        sp = next((k for k, v in SPLITS.items() if v == self.split.get()), None)
        if sp and abs(sp - float(p["layout"].get("ratio", 0.4))) > 1e-3:
            ch["layout.ratio"] = sp
        if self.title.get().strip() and self.title.get().strip() != p.get("title"):
            ch["title"] = self.title.get().strip()
        self.var["changes"] = ch
        self.var.pop("output", None)
        self.tab.save()
        self.win.destroy()
        self.tab.refresh(self.test["id"])


class PostTestDialog:
    def __init__(self, tab, test):
        self.tab, self.test = tab, test
        app = tab.app
        win, f = _dialog(app.root, "Post the versions")
        self.win = win
        ttk.Label(f, text="Tick where each version goes:", style="Bold.TLabel").grid(row=0, column=0, columnspan=6,
                                                                                    sticky="w")
        vs = test["variants"]
        for j, v in enumerate(vs):
            ttk.Label(f, text=f"Version {v['label']}", style="Bold.TLabel").grid(row=1, column=1 + j, padx=8)
        self.grid = {}
        for i, a in enumerate(app.accounts):
            ttk.Label(f, text=f"{ub.PLATFORMS[a['platform']]['name']} — {a['label']}").grid(row=2 + i, column=0,
                                                                                          sticky="w", pady=2)
            for j, v in enumerate(vs):
                var = tk.BooleanVar(value=(a["platform"] == "instagram"))
                ttk.Checkbutton(f, variable=var).grid(row=2 + i, column=1 + j)
                self.grid[(a["id"], v["id"])] = var
        r = 2 + len(app.accounts)
        self.trial = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Post to Instagram as Trial Reels (shown to non-followers first)",
                        variable=self.trial).grid(row=r, column=0, columnspan=6, sticky="w", pady=(10, 0))
        ttk.Label(f, text="Hours between versions on the same account").grid(row=r + 1, column=0, sticky="w", pady=(6, 0))
        self.gap = tk.StringVar(value="24")
        ttk.Spinbox(f, from_=0, to=168, textvariable=self.gap, width=6).grid(row=r + 1, column=1, sticky="w",
                                                                             pady=(6, 0))
        ttk.Label(f, wraplength=520, justify="left", style="Muted.TLabel",
                  text="0 = post everything now. Later posts wait in a queue and go out when they're due "
                       "(Chimpanzee has to be open then). Trial Reels can all go out at once.").grid(
            row=r + 2, column=0, columnspan=6, sticky="w")
        self.review = tk.BooleanVar(value=bool(app.settings.get("review_before_post", True)))
        ttk.Checkbutton(f, text="Let me check each post before it goes live", variable=self.review).grid(
            row=r + 3, column=0, columnspan=6, sticky="w", pady=(8, 0))
        b = ttk.Frame(f)
        b.grid(row=r + 4, column=0, columnspan=6, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Post", command=self.go).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def go(self):
        app = self.tab.app
        try:
            gap = max(0.0, float(self.gap.get()))
        except ValueError:
            gap = 0.0
        now = time.time()
        any_ = False
        for j, v in enumerate(self.test["variants"]):
            for a in app.accounts:
                if not self.grid[(a["id"], v["id"])].get():
                    continue
                trial = self.trial.get() and a["platform"] == "instagram"
                due = now if (trial or gap == 0) else now + j * gap * 3600
                v.setdefault("posts", []).append({"account": a["id"], "platform": a["platform"], "label": a["label"],
                                                  "trial": trial, "due": due, "status": "scheduled",
                                                  "review": bool(self.review.get())})
                any_ = True
        if not any_:
            messagebox.showinfo("Chimpanzee", "Tick at least one box.", parent=self.win)
            return
        self.test["status"] = "posted"
        self.tab.save()
        self.win.destroy()
        app.run_due_posts()
        self.tab.refresh(self.test["id"])


class ResultsDialog:
    def __init__(self, tab, test):
        self.tab, self.test = tab, test
        app = tab.app
        win, f = _dialog(app.root, "Enter results")
        self.win = win
        ttk.Label(f, wraplength=620, justify="left",
                  text="Copy these from each post's stats (Instagram: the trial reel's insights; YouTube Studio: "
                       "Analytics → 'Viewed vs swiped away' and 'Average percentage viewed'; TikTok: the video's "
                       "analytics). Compare versions at the same age. Leave anything you can't find empty."
                  ).grid(row=0, column=0, columnspan=6, sticky="w")
        vs = test["variants"]
        for j, v in enumerate(vs):
            ttk.Label(f, text=f"Version {v['label']}", style="Bold.TLabel").grid(row=1, column=1 + j, padx=8, pady=6)
        self.vars = {}
        for i, (k, (label, hint, _)) in enumerate(ab.METRICS.items()):
            ttk.Label(f, text=label).grid(row=2 + i, column=0, sticky="w")
            for j, v in enumerate(vs):
                val = (v.get("metrics") or {}).get(k, "")
                var = tk.StringVar(value="" if val in (None, "") else str(val))
                ttk.Entry(f, textvariable=var, width=10).grid(row=2 + i, column=1 + j, padx=8, pady=2)
                self.vars[(v["id"], k)] = var
            if hint:
                ttk.Label(f, text=hint, style="Muted.TLabel", wraplength=280).grid(row=2 + i, column=1 + len(vs),
                                                                                  sticky="w")
        b = ttk.Frame(f)
        b.grid(row=3 + len(ab.METRICS), column=0, columnspan=6, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def save(self):
        for v in self.test["variants"]:
            m = {}
            for k in ab.METRICS:
                raw = self.vars[(v["id"], k)].get().strip().replace(",", "").replace("%", "")
                if raw:
                    try:
                        x = float(raw.lower().replace("k", "")) * (1000 if raw.lower().endswith("k") else 1)
                        m[k] = int(x) if k not in ("hook", "watched") else round(x, 1)
                    except ValueError:
                        pass
            v["metrics"] = m
            v["metrics_time"] = time.time()
        self.tab.save()
        self.win.destroy()
        self.tab.refresh(self.test["id"])


class WinnerDialog:
    def __init__(self, tab, test, auto):
        self.tab, self.test = tab, test
        app = tab.app
        win, f = _dialog(app.root, "Pick the winner")
        self.win = win
        _, msg = ab.verdict(test)
        ttk.Label(f, text=msg, wraplength=460, justify="left").pack(anchor="w")
        self.choice = tk.StringVar(value=auto or test.get("winner") or "A")
        for v in test["variants"]:
            ttk.Radiobutton(f, text=f"{v['label']} — {ab.describe(v['changes'], app.styles)}", value=v["id"],
                            variable=self.choice).pack(anchor="w", pady=1)
        self.apply = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Use the winner's settings for new clips from now on", variable=self.apply).pack(
            anchor="w", pady=(10, 0))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(12, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def save(self):
        app = self.tab.app
        wid = self.choice.get()
        self.test["winner"] = wid
        self.test["status"] = "done"
        win = next(v for v in self.test["variants"] if v["id"] == wid)
        if self.apply.get():
            s = app.settings
            ch = win["changes"]
            de = dict(s.get("default_edit") or {})
            for k, v in ch.items():
                if k == "style_id":
                    s.set("default_style", v, save=False)
                elif k == "layout.type":
                    s.set("default_layout", v, save=False)
                elif k == "layout.ratio":
                    s.set("default_split", v, save=False)
                elif k.startswith("edit.") and k not in ("edit.cold_open", "edit.hook_text"):
                    de[k.split(".", 1)[1]] = v
                elif k == "edit.cold_open" and v:
                    de["auto_cold_open"] = True
            if wid == "A":
                # the original won: turn off what B added
                for k in self.test["variants"][1]["changes"]:
                    if k in ("edit.tight", "edit.cut_pauses"):
                        de[k.split(".", 1)[1]] = False
                    if k == "edit.cold_open":
                        de["auto_cold_open"] = False
            s.set("default_edit", de)
        self.tab.save()
        self.win.destroy()
        self.tab.refresh(self.test["id"])


# ---------------------------------------------------------------------- account tests
class AccountTests:
    """Accounts on the same site with different sticky settings, compared."""

    def __init__(self, parent, app):
        from .. import sticky
        self.app = app
        self.sticky = sticky
        self.frame = ttk.Frame(parent, padding=6)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x")
        from .dialogs import AddAccountDialog
        ttk.Button(bar, text="Add account…", command=lambda: AddAccountDialog(app)).pack(side="left")
        ttk.Button(bar, text="Sticky settings…", command=self.edit).pack(side="left", padx=4)
        ttk.Button(bar, text="Enter results…", command=self.results).pack(side="left")
        ttk.Button(bar, text="Copy settings to…", command=self.copy_to).pack(side="left", padx=4)
        ttk.Label(self.frame, wraplength=1000, justify="left", style="Muted.TLabel",
                  text="Give each account its own sticky settings (caption style, hook, cold open, pacing, length, "
                       "hashtags). Every clip you post to an account is rendered with that account's settings, so "
                       "two accounts on the same site become a running test of those settings. Enter each post's "
                       "results and the accounts are scored the same way as version tests.").pack(anchor="w",
                                                                                                    pady=(6, 6))
        cols = ("platform", "sticky", "posts", "views", "hook", "watched", "score")
        self.tree = ttk.Treeview(self.frame, columns=cols, show="tree headings", height=10)
        self.tree.heading("#0", text="Account")
        self.tree.column("#0", width=180)
        for c, t, w in (("platform", "Site", 110), ("sticky", "Sticky settings", 380), ("posts", "Posts with results", 110),
                        ("views", "Avg views", 75), ("hook", "Stayed %", 70), ("watched", "Watched %", 75),
                        ("score", "Score", 60)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.edit())
        self.verdict = ttk.Label(self.frame, style="Bold.TLabel", wraplength=1000, justify="left")
        self.verdict.pack(anchor="w", pady=(6, 0))

    def _sel(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Chimpanzee", "Select an account first.")
            return None
        return next((a for a in self.app.accounts if a["id"] == sel[0]), None)

    def refresh(self):
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        res = self.sticky.account_results(self.app.accounts, self.app.projects)
        lines = []
        for plat, info in ub.PLATFORMS.items():
            accs = [a for a in self.app.accounts if a["platform"] == plat]
            if not accs:
                continue
            fake = {"variants": [{"id": a["id"], "label": a["label"], "metrics": res[a["id"]]["metrics"]} for a in accs]}
            sc = ab.scores(fake)
            for a, s in zip(accs, sc):
                m = res[a["id"]]["metrics"]
                self.tree.insert("", "end", iid=a["id"], text=a["label"],
                                 values=(info["name"], self.sticky.summary(a, self.app.styles), res[a["id"]]["posts"],
                                         m.get("views", ""), m.get("hook", ""), m.get("watched", ""),
                                         "" if s is None else s))
            if len(accs) > 1 and any(x is not None for x in sc):
                _, msg = ab.verdict(fake, min_views=300)
                lines.append(f"{info['name']}: {msg}")
        for k in keep:
            if self.tree.exists(k):
                self.tree.selection_set(k)
        pt = getattr(self.app, "presets_tab", None)
        if pt is not None:
            pt.refresh()
        self.verdict.configure(text="\n".join(lines) or "Post clips to two or more accounts on a site, enter their "
                                                         "results, and the comparison shows up here.")

    def edit(self):
        a = self._sel()
        if a:
            from .sticky_dialog import StickyDialog
            StickyDialog(self.app, a, on_save=self.refresh)

    def results(self):
        a = self._sel()
        if a:
            AccountResultsDialog(self, a)

    def copy_to(self):
        a = self._sel()
        if not a:
            return
        win, f = _dialog(self.app.root, "Copy sticky settings")
        ttk.Label(f, text=f"Copy the sticky settings of '{a['label']}' to:").pack(anchor="w")
        vars_ = {}
        for o in self.app.accounts:
            if o is a:
                continue
            v = tk.BooleanVar(value=False)
            ttk.Checkbutton(f, text=f"{ub.PLATFORMS[o['platform']]['name']} — {o['label']}", variable=v).pack(anchor="w")
            vars_[o["id"]] = v
        dv = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Defaults for new clips (caption style and pacing)", variable=dv).pack(anchor="w",
                                                                                                    pady=(6, 0))

        def go():
            import copy
            for o in self.app.accounts:
                if vars_.get(o["id"]) and vars_[o["id"]].get():
                    st = copy.deepcopy(a.get("sticky") or {})
                    st["trial"] = st.get("trial") and o["platform"] == "instagram"
                    o["sticky"] = st
            if dv.get():
                s = self.sticky.of(a)
                if s["style_id"]:
                    self.app.settings.set("default_style", s["style_id"], save=False)
                de = dict(self.app.settings.get("default_edit") or {})
                if s["tight"] in ("on", "off"):
                    de["tight"] = s["tight"] == "on"
                if s["cut_pauses"] == "off":
                    de["cut_pauses"] = False
                elif s["cut_pauses"] == "ends":
                    de["cut_pauses"], de["tight"] = False, True
                elif s["cut_pauses"] not in ("clip", ""):
                    de["cut_pauses"], de["pause"] = True, float(s["cut_pauses"])
                if s["cold_open"] in ("auto", "off"):
                    de["auto_cold_open"] = s["cold_open"] == "auto"
                self.app.settings.set("default_edit", de)
            ub.save_accounts(self.app.accounts)
            self.app.accounts_tab.refresh()
            self.refresh()
            win.destroy()

        b = ttk.Frame(f)
        b.pack(fill="x", pady=(10, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Copy", command=go).pack(side="right", padx=6)
        _center(win, self.app.root)
        win.grab_set()


class AccountResultsDialog:
    """Type in the stats for each post made to one account."""

    def __init__(self, panel, account):
        self.panel, self.account = panel, account
        app = panel.app
        posts = [(p, x) for p in app.projects.values() for x in (p.get("posts") or [])
                 if x.get("account") == account["id"] and x.get("status") in ("posted", "unconfirmed")]
        win, f = _dialog(app.root, f"Results — {account['label']}")
        self.win = win
        if not posts:
            ttk.Label(f, text="Nothing has been posted to this account from Chimpanzee yet.").pack()
            ttk.Button(f, text="Close", command=win.destroy).pack(pady=8)
            _center(win, app.root)
            return
        ttk.Label(f, wraplength=760, justify="left",
                  text="One row per post. Compare posts at about the same age (e.g. 48 hours). "
                       "Stayed % = viewed vs swiped away (YouTube) or still watching at 3 s; "
                       "Watched % = average percentage viewed.").grid(row=0, column=0, columnspan=10, sticky="w")
        keys = list(ab.METRICS)
        ttk.Label(f, text="Clip", style="Bold.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Label(f, text="Posted", style="Bold.TLabel").grid(row=1, column=1, sticky="w")
        for j, k in enumerate(keys):
            ttk.Label(f, text=ab.METRICS[k][0], style="Bold.TLabel").grid(row=1, column=2 + j, padx=3)
        self.vars = []
        for i, (p, x) in enumerate(posts[-25:]):
            ttk.Label(f, text=p["name"][-34:]).grid(row=2 + i, column=0, sticky="w")
            ttk.Label(f, text=x.get("time", "")).grid(row=2 + i, column=1, sticky="w", padx=4)
            row = {}
            for j, k in enumerate(keys):
                val = (x.get("metrics") or {}).get(k, "")
                v = tk.StringVar(value="" if val in (None, "") else str(val))
                ttk.Entry(f, textvariable=v, width=8).grid(row=2 + i, column=2 + j, padx=3, pady=1)
                row[k] = v
            self.vars.append((x, row))
        b = ttk.Frame(f)
        b.grid(row=3 + len(posts), column=0, columnspan=10, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        _center(win, app.root)
        win.grab_set()

    def save(self):
        for x, row in self.vars:
            m = {}
            for k, v in row.items():
                raw = v.get().strip().replace(",", "").replace("%", "")
                if raw:
                    try:
                        val = float(raw.lower().replace("k", "")) * (1000 if raw.lower().endswith("k") else 1)
                        m[k] = int(val) if k not in ("hook", "watched") else round(val, 1)
                    except ValueError:
                        pass
            x["metrics"] = m
        for p in self.panel.app.projects.values():
            self.panel.app.project_changed(p["id"])
        self.win.destroy()
        self.panel.refresh()
