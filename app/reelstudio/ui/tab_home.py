"""Home tab: the one-button flow.

Pick where clips come from (a Twitch channel, or VOD Scout's clippable moments),
tick the accounts to post to, press "Import and post". Each new clip is cut into a
reel and posted to every ticked account, each with its own preset (A-L)."""
import time
import tkinter as tk
from tkinter import ttk

from .. import importer, presets
from ..upload import browser as ub
from . import theme
from .tooltip import tip

GAPS = [("Straight away", 0), ("One every 30 minutes", 30), ("One every hour", 60), ("One every 2 hours", 120),
        ("One every 4 hours", 240), ("One every 8 hours", 480)]
AUTO = [("Off", 0), ("Every hour", 1), ("Every 3 hours", 3), ("Every 6 hours", 6), ("Every 12 hours", 12),
        ("Once a day", 24)]
TICK, UNTICK = "☑", "☐"


class HomeTab:
    def __init__(self, parent, app):
        self.app = app
        s = app.settings
        self.frame = ttk.Frame(parent, padding=10)
        f = self.frame
        self.running = None        # the current import job
        self.run_pids = []

        # ---- status line (like Chat TTS's Live tab)
        top = ttk.Frame(f)
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=16, height=16, highlightthickness=0, bd=0)
        self.dot.pack(side="left", padx=(0, 6))
        self.state = ttk.Label(top, text="Ready", style="Head.TLabel")
        self.state.pack(side="left")
        self.stop_btn = ttk.Button(top, text="Stop", command=self.stop)
        tip(self.stop_btn, "Stop importing. Clips already imported keep going through captions and posting "
                           "unless you cancel those jobs too.")
        self.detail = ttk.Label(f, text="", style="Muted.TLabel")
        self.detail.pack(anchor="w", pady=(2, 0))
        self.bar = ttk.Progressbar(f, mode="determinate", maximum=1.0)
        self.bar.pack(fill="x", pady=(6, 10))

        # ---- 1. where clips come from
        src = ttk.LabelFrame(f, text=" 1. Get clips from ", padding=10)
        src.pack(fill="x")
        r0 = ttk.Frame(src)
        r0.pack(fill="x")
        ttk.Label(r0, text="Twitch channel").pack(side="left")
        self.channel = tk.StringVar(value=s.get("twitch_channel") or _tts_channel())
        e = self.channel_entry = ttk.Entry(r0, textvariable=self.channel, width=24)
        e.pack(side="left", padx=(6, 16))
        e.bind("<FocusOut>", lambda ev: self._tidy_channel())
        tip(e, "The Twitch channel name, or paste its link. No Twitch login is needed.")
        ttk.Label(r0, text="From the").pack(side="left")
        hours = int(s.get("import_hours") or 168)
        self.range = tk.StringVar(value=next((n for n, h in importer.RANGES if h == hours), "Last 7 days"))
        cb = ttk.Combobox(r0, textvariable=self.range, state="readonly", width=14,
                          values=[n for n, _ in importer.RANGES])
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("import_hours", self.hours()))
        rm = ttk.Frame(src)
        rm.pack(fill="x", pady=(8, 0))
        ttk.Label(rm, text="My Twitch name").pack(side="left")
        self.me = tk.StringVar(value=s.get("my_twitch_name") or "")
        me = ttk.Entry(rm, textvariable=self.me, width=20)
        me.pack(side="left", padx=(6, 10))
        self.me.trace_add("write", lambda *a: s.set("my_twitch_name", self.me.get().strip().lstrip("@").lower()))
        tip(me, "If you clip someone's streams: type your own Twitch name to pull just the clips you made. Saved "
                "automatically.")
        self.only_me = tk.BooleanVar(value=bool(s.get("only_my_clips")))
        ttk.Checkbutton(rm, text="Only clips I made", variable=self.only_me,
                        command=lambda: s.set("only_my_clips", bool(self.only_me.get()))).pack(side="left")
        ttk.Label(rm, text="Anything imported before is always skipped.", style="Muted.TLabel").pack(
            side="left", padx=(16, 0))

        r1 = ttk.Frame(src)
        r1.pack(fill="x", pady=(8, 0))
        old = {"vodscout": "scanned"}.get(s.get("import_source"), s.get("import_source"))
        self.source = tk.StringVar(value=old if old in ("twitch", "vods", "both", "scanned") else "twitch")
        for val, text, help_ in (
                ("twitch", "Clips people made", "The channel's Twitch clips, most viewed first."),
                ("vods", "Best moments from the streams",
                 "Listens to each stream (VOD) in the time range and reads its chat replay to find the funniest "
                 "and most hyped moments, then downloads just those bits. Nobody has to clip anything."),
                ("both", "Both", "Clips people made, plus the best moments nobody clipped. Moments that overlap a "
                                 "clip are skipped so nothing is posted twice."),
                ("scanned", "VODs I opened in Find moments",
                 "Moments from VODs you opened on the Find moments tab (or in the old VOD Scout app).")):
            rb = ttk.Radiobutton(r1, text=text, value=val, variable=self.source, command=self._source_changed)
            rb.pack(side="left", padx=(0, 16))
            tip(rb, help_)

        more = ttk.Frame(src)
        more.pack(fill="x", pady=(6, 0))
        self.more_on = tk.BooleanVar(value=bool(s.get("home_more")))
        r2 = ttk.Frame(src)

        def toggle_more():
            s.set("home_more", bool(self.more_on.get()))
            if self.more_on.get():
                r2.pack(fill="x", pady=(8, 0), after=more)
            else:
                r2.pack_forget()
        ttk.Checkbutton(more, text="More options (how many, minimum views…)", variable=self.more_on,
                        command=toggle_more).pack(side="left")
        if self.more_on.get():
            r2.pack(fill="x", pady=(8, 0))
        ttk.Label(r2, text="Up to").pack(side="left")
        self.limit = tk.IntVar(value=int(s.get("import_limit") or 10))
        sp = ttk.Spinbox(r2, from_=1, to=50, textvariable=self.limit, width=4,
                         command=lambda: s.set("import_limit", self._int(self.limit, 10)))
        sp.pack(side="left", padx=(6, 4))
        sp.bind("<FocusOut>", lambda ev: s.set("import_limit", self._int(self.limit, 10)))
        ttk.Label(r2, text="new clips per import").pack(side="left", padx=(0, 16))
        self.views_lbl = ttk.Label(r2, text="Clips with at least")
        self.views_lbl.pack(side="left")
        self.min_views = tk.IntVar(value=int(s.get("import_min_views") or 0))
        sp = self.views_spin = ttk.Spinbox(r2, from_=0, to=100000, increment=10, textvariable=self.min_views,
                                           width=7, command=lambda: s.set("import_min_views",
                                                                          self._int(self.min_views, 0)))
        sp.pack(side="left", padx=(6, 4))
        sp.bind("<FocusOut>", lambda ev: s.set("import_min_views", self._int(self.min_views, 0)))
        ttk.Label(r2, text="views").pack(side="left", padx=(0, 16))
        self.top = tk.IntVar(value=int(s.get("vodscout_top") or 5))
        sp = self.top_spin = ttk.Spinbox(r2, from_=1, to=25, textvariable=self.top, width=4,
                                         command=lambda: s.set("vodscout_top", self._int(self.top, 5)))
        sp.pack(side="left", padx=(0, 4))
        sp.bind("<FocusOut>", lambda ev: s.set("vodscout_top", self._int(self.top, 5)))
        self.top_lbl = ttk.Label(r2, text="best moments per stream")
        self.top_lbl.pack(side="left", padx=(0, 16))
        self.which = tk.StringVar(value={"ticked": "Only ones I ticked",
                                         "top": "Ones I ticked plus the best"}[s.get("vodscout_which") or "ticked"])
        cb = self.which_cb = ttk.Combobox(r2, textvariable=self.which, state="readonly", width=26,
                                          values=["Only ones I ticked", "Ones I ticked plus the best"])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: (s.set("vodscout_which", "top" if "best" in self.which.get()
                                                          else "ticked"), self._source_changed(False)))
        self.vs_state = ttk.Label(src, style="Muted.TLabel")
        self.vs_state.pack(anchor="w", pady=(6, 0))

        # ---- 2. accounts
        acc = ttk.LabelFrame(f, text=" 2. Post to ", padding=10)
        acc.pack(fill="x", pady=(10, 0))
        self.acc_tree = ttk.Treeview(acc, columns=("site", "preset", "signed"), show="tree headings", height=4,
                                     selectmode="browse")
        self.acc_tree.heading("#0", text="Account")
        self.acc_tree.column("#0", width=230)
        for c, t, w in (("site", "Site", 110), ("preset", "Preset", 330), ("signed", "", 120)):
            self.acc_tree.heading(c, text=t)
            self.acc_tree.column(c, width=w)
        self.acc_tree.pack(fill="x")
        self.acc_tree.bind("<Button-1>", self._acc_click)
        self.acc_tree.bind("<Double-1>", self._acc_double)
        self.acc_tree.bind("<space>", lambda e: self._toggle(self.acc_tree.focus()))
        self.acc_tree.bind("<Button-3>", self._acc_menu)
        self.acc_empty = ttk.Label(acc, style="Muted.TLabel",
                                   text="No accounts yet. Add your YouTube, TikTok, Instagram or Facebook account "
                                        "and sign in normally.")
        ab = ttk.Frame(acc)
        ab.pack(fill="x", pady=(8, 0))
        b = ttk.Button(ab, text="Add account…", command=self._add_account)
        b.pack(side="left")
        tip(b, "Opens the site in its own browser window so you can sign in normally. Each account gets the next "
               "free preset, so two YouTube accounts start on A and B.")
        b = ttk.Button(ab, text="Change preset…", command=lambda: self._preset_menu(None))
        b.pack(side="left", padx=6)
        tip(b, "Pick which preset (A to L) the selected account uses. Double-click an account's preset to change it.")
        b = ttk.Button(ab, text="Edit presets", command=lambda: app.show_tab("presets"))
        b.pack(side="left")
        tip(b, "What each preset changes: caption style, hook title, cold open, pauses, length, hashtags.")
        ttk.Label(ab, text="Post").pack(side="left", padx=(24, 6))
        self.gap = tk.StringVar(value=next((n for n, g in GAPS if g == int(s.get("home_gap") or 0)), GAPS[0][0]))
        cb = ttk.Combobox(ab, textvariable=self.gap, state="readonly", width=20, values=[n for n, _ in GAPS])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("home_gap", dict(GAPS)[self.gap.get()]))
        tip(cb, "Straight away posts every clip as soon as it's ready. Spacing them out stops a pile of reels "
                "landing on one account at once, which can hold back how far each one is pushed.")
        self.review = tk.BooleanVar(value=bool(s.get("home_review")))
        c = ttk.Checkbutton(ab, text="Let me check each post first", variable=self.review,
                            command=lambda: s.set("home_review", bool(self.review.get())))
        c.pack(side="left", padx=(12, 0))
        tip(c, "Off: posts go up by themselves. On: everything is filled in and you click Post in the browser.")

        # ---- buttons
        go = ttk.Frame(f)
        go.pack(fill="x", pady=(12, 0))
        look = ttk.Button(go, text="Look for clips…", style="Big.TButton", command=self.look)
        look.pack(side="left")
        tip(look, "See every clip in the time range - who clipped it, views, length, how long ago - tick the ones "
                  "you want, then get them (and post them) in one go.")
        self.go_btn = ttk.Button(go, text="Get all new and post", command=lambda: self.start(True))
        self.go_btn.pack(side="left", padx=(8, 0))
        tip(self.go_btn, "Gets every new clip, makes each one into a reel (face on top, captions), and posts it to "
                         "every ticked account using that account's preset.")
        self.imp_btn = ttk.Button(go, text="Get all new only", command=lambda: self.start(False))
        self.imp_btn.pack(side="left", padx=8)
        tip(self.imp_btn, "Gets the clips and makes the reels, but doesn't post. They wait under My clips.")
        sc = ttk.Button(go, text="Stream clips…", command=lambda: self.app.stream_watch.collect_now(
            self.channel.get().strip() or None))
        sc.pack(side="left")
        tip(sc, "The clips made during the channel's current (or last) stream, ready to review and post.")
        ttk.Label(go, text="Check by itself").pack(side="left", padx=(24, 6))
        self.auto = tk.StringVar(value=next((n for n, h in AUTO if h == int(s.get("auto_check_hours") or 0)), "Off"))
        cb = ttk.Combobox(go, textvariable=self.auto, state="readonly", width=14, values=[n for n, _ in AUTO])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", self._auto_changed)
        tip(cb, "While Reel Studio is open, run 'Import and post' by itself this often.")
        self.next_lbl = ttk.Label(go, style="Muted.TLabel")
        self.next_lbl.pack(side="left", padx=8)

        # ---- activity
        # recent clips have their own tab (Clips -> Recent)
        self.recent_frame = ttk.Frame(parent, padding=8)
        act = ttk.Frame(self.recent_frame)
        act.pack(fill="both", expand=True)
        ttk.Label(act, style="Muted.TLabel", text="Clips you've got, newest first. Double-click to edit; right-click "
                                                  "to play, open the posts, or retry a failed post.").pack(
            anchor="w", pady=(0, 6))
        wrap = ttk.Frame(act)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(wrap, columns=("by", "views", "len", "made", "status", "posted"),
                                 show="tree headings", height=8)
        self.tree.heading("#0", text="Clip")
        self.tree.column("#0", width=300)
        for c, t, w in (("by", "Clipped by", 120), ("views", "Views", 60), ("len", "Length", 60),
                        ("made", "Made", 90), ("status", "Status", 180), ("posted", "Posted to", 260)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self._open_clip())
        self.tree.bind("<Button-3>", self._row_menu)
        self.tree.tag_configure("bad", foreground=theme.current["bad"])
        self.tree.tag_configure("ok", foreground=theme.current["ok"])

        self.ticked = s.get("home_accounts")
        self._source_changed(save=False)
        self.refresh_accounts()
        self.refresh()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _int(var, default):
        try:
            return max(0, int(var.get()))
        except (tk.TclError, ValueError):
            return default

    def hours(self):
        return dict(importer.RANGES).get(self.range.get(), 168)

    def _tidy_channel(self):
        try:
            name = importer.channel_name(self.channel.get()) if self.channel.get().strip() else ""
        except RuntimeError:
            return
        self.channel.set(name)
        self.app.settings.set("twitch_channel", name)
        if name and hasattr(self.app, "stream_watch"):
            self.app.stream_watch.watch(name)

    def _source_changed(self, save=True):
        if save:
            self.app.settings.set("import_source", self.source.get())
        on = self.source.get()

        def able(w, yes):
            if isinstance(w, ttk.Combobox):
                w.state(["!disabled", "readonly"] if yes else ["disabled"])
            else:
                w.state(["!disabled"] if yes else ["disabled"])
        able(self.channel_entry, on != "scanned")
        able(self.views_spin, on in ("twitch", "both"))
        able(self.top_spin, on in ("vods", "both") or (on == "scanned" and "best" in self.which.get()))
        able(self.which_cb, on == "scanned")
        notes = {
            "twitch": "",
            "vods": "Each stream is listened to once (about 1–3 minutes per hour of stream), then only the "
                    "chosen moments are downloaded.",
            "both": "Each stream is listened to once (about 1–3 minutes per hour of stream).",
            "scanned": "" if importer.vodscout_found() else "No VODs opened yet: open one on the Find moments tab."}
        self.vs_state.configure(text=notes.get(on, ""))

    def _auto_changed(self, _e=None):
        h = dict(AUTO)[self.auto.get()]
        self.app.settings.set("auto_check_hours", h)
        if h:
            self.app.settings.set("last_auto_check", time.time())
        self.update_next()

    def update_next(self):
        h = int(self.app.settings.get("auto_check_hours") or 0)
        if not h:
            self.next_lbl.configure(text="")
            return
        nxt = float(self.app.settings.get("last_auto_check") or time.time()) + h * 3600
        self.next_lbl.configure(text="next at " + time.strftime("%H:%M", time.localtime(nxt)))

    def due_auto(self):
        h = int(self.app.settings.get("auto_check_hours") or 0)
        return bool(h) and not self.running and \
            time.time() >= float(self.app.settings.get("last_auto_check") or 0) + h * 3600

    def set_dot(self, colour):
        self.dot.delete("all")
        c = {"green": "#16a34a", "amber": "#e0a100", "red": "#d93025", "grey": "#9a9a9a"}[colour]
        self.dot.configure(bg=theme.current["bg"])
        self.dot.create_oval(2, 2, 14, 14, fill=c, outline=c)

    # ------------------------------------------------------------------ accounts
    def ticked_ids(self):
        ids = [a["id"] for a in self.app.accounts]
        if self.ticked is None:
            return ids
        return [i for i in ids if i in self.ticked]

    def refresh_accounts(self):
        t = self.acc_tree
        t.delete(*t.get_children())
        items = presets.load()
        on = set(self.ticked_ids())
        for a in self.app.accounts:
            p = presets.get(a.get("preset"), items)
            t.insert("", "end", iid=a["id"], text=f"{TICK if a['id'] in on else UNTICK}  {a['label']}",
                     values=(ub.PLATFORMS[a["platform"]]["name"], presets.label(p) if p else "No preset",
                             "Signed in" if a.get("signed_in") else "Needs sign-in"))
        t.configure(height=max(2, min(6, len(self.app.accounts))))
        if self.app.accounts:
            self.acc_empty.pack_forget()
        elif not self.acc_empty.winfo_ismapped():
            self.acc_empty.pack(anchor="w", before=t)

    def _toggle(self, iid):
        if not iid:
            return
        cur = set(self.ticked_ids())
        cur.symmetric_difference_update({iid})
        self.ticked = [a["id"] for a in self.app.accounts if a["id"] in cur]
        self.app.settings.set("home_accounts", self.ticked)
        self.refresh_accounts()
        self.acc_tree.selection_set(iid)

    def _acc_click(self, e):
        row = self.acc_tree.identify_row(e.y)
        if row and self.acc_tree.identify_column(e.x) == "#0" and e.x < 40:
            self._toggle(row)
            return "break"

    def _acc_double(self, e):
        row = self.acc_tree.identify_row(e.y)
        if not row:
            return
        if self.acc_tree.identify_column(e.x) == "#2":
            self._preset_menu(e, row)
        else:
            self._toggle(row)
        return "break"

    def _preset_menu(self, e, row=None):
        row = row or (self.acc_tree.selection() or [None])[0]
        a = next((x for x in self.app.accounts if x["id"] == row), None)
        if not a:
            from tkinter import messagebox
            messagebox.showinfo("Reel Studio", "Select an account first.")
            return
        self.app.accounts_tab.pick_preset(a, e)

    def _acc_menu(self, e):
        row = self.acc_tree.identify_row(e.y)
        if not row:
            return
        self.acc_tree.selection_set(row)
        self._preset_menu(e, row)

    def _add_account(self):
        from .dialogs import AddAccountDialog
        AddAccountDialog(self.app)

    # ------------------------------------------------------------------ running
    def start(self, post, auto=False, items=None):
        if self.running:
            return
        ids = self.ticked_ids() if post else []
        if post and not ids:
            from tkinter import messagebox
            messagebox.showinfo("Reel Studio", "Tick at least one account to post to (or press Import only).")
            return
        s = self.app.settings
        self._tidy_channel()
        s.set("import_limit", self._int(self.limit, 10), save=False)
        s.set("import_min_views", self._int(self.min_views, 0), save=False)
        s.set("vodscout_top", self._int(self.top, 5), save=False)
        s.set("import_hours", self.hours())
        opts = {"source": self.source.get(), "channel": self.channel.get().strip(), "hours": self.hours(),
                "limit": self._int(self.limit, 10), "min_views": self._int(self.min_views, 0),
                "which": "top" if "best" in self.which.get() else "ticked", "top": self._int(self.top, 5),
                "accounts": ids, "gap": dict(GAPS)[self.gap.get()], "review": bool(self.review.get()),
                "auto": auto, "items": items,
                "by": (self.me.get().strip().lstrip("@").lower() if self.only_me.get() else "")}
        if items:
            opts["source"] = "twitch"
        elif opts["source"] != "scanned" and not opts["channel"]:
            from tkinter import messagebox
            messagebox.showinfo("Reel Studio", "Type the Twitch channel to get clips from.")
            return
        if auto or opts["auto"]:
            s.set("last_auto_check", time.time())
        self.update_next()
        self.app.start_import(opts)

    def look(self):
        self._tidy_channel()
        if not self.channel.get().strip():
            from tkinter import messagebox
            messagebox.showinfo("Reel Studio", "Type the Twitch channel to look at first.")
            return
        from .clip_finder import ClipFinder
        ClipFinder(self.app, self.channel.get().strip(), self.hours(),
                   mine=self.me.get().strip().lstrip("@").lower(), only_mine=bool(self.only_me.get()))

    def stop(self):
        if self.running:
            self.running.cancel.cancel()

    def import_started(self, job):
        self.running = job
        self.run_pids = []
        self.go_btn.configure(state="disabled")
        self.imp_btn.configure(state="disabled")
        self.stop_btn.pack(side="right")
        self.set_dot("amber")
        self.state.configure(text="Looking for new clips…")
        self.detail.configure(text="")
        self.bar.configure(value=0)

    def import_progress(self, job):
        self.state.configure(text=job.message or "Working…")
        self.bar.configure(value=job.progress * 0.25)

    def import_finished(self, job, found=None, skipped=0, err=None):
        self.running = None
        self.go_btn.configure(state="normal")
        self.imp_btn.configure(state="normal")
        self.stop_btn.pack_forget()
        if err:
            self.set_dot("red")
            self.state.configure(text="Import stopped")
            self.detail.configure(text=str(err)[:300])
        elif found == 0:
            self.set_dot("green")
            self.state.configure(text="Nothing new")
            self.detail.configure(text=(f"{skipped} clip(s) in that time were already imported, so they were skipped."
                                        if skipped else "No clips matched in that time."))
        else:
            self.detail.configure(text=f"Imported {found} new clip(s)" +
                                       (f", skipped {skipped} already imported." if skipped else "."))
        self.refresh()

    # ------------------------------------------------------------------ activity
    def _rows(self):
        ps = [p for p in self.app.projects.values() if p.get("origin")]
        ps.sort(key=lambda p: -(p["origin"].get("time") or 0))
        return ps[:200]

    def status_of(self, p):
        """(status text, posted-to text, tag, done?)"""
        st = p.get("status") or {}
        accs = {a["id"]: a for a in self.app.accounts}
        posts = [x for x in (p.get("posts") or []) if x.get("auto")]
        ap = p.get("autopost") or {}
        if st.get("captions") in ("failed", "needs_engine") and not posts:
            why = "Speech engine not installed" if st.get("captions") == "needs_engine" else "Captions failed"
            return why, "", "bad", True
        if not posts:
            if st.get("face") == "running" or any(j.pid == p["id"] and j.lane == "analyse"
                                                  for j in self.app.jobs.active()):
                return "Finding the face…", "", "", False
            if st.get("captions") == "running":
                return "Making captions…", "", "", False
            if ap.get("accounts"):
                return "Waiting…", "", "", False
            if st.get("render") == "done":
                return "Ready (not posted)", "", "ok", True
            if st.get("render") in ("running", "queued"):
                return "Rendering…", "", "", False
            return "Imported", "", "", st.get("captions") == "done"
        bits, states = [], []
        for x in posts:
            a = accs.get(x["account"])
            name = a["label"] if a else x.get("label", "?")
            letter = x.get("preset") or (a or {}).get("preset") or ""
            mark = {"posted": "✓", "unconfirmed": "?", "failed": "✗", "scheduled": "⏲"}.get(x["status"], "…")
            if x["status"] == "scheduled" and x.get("due"):
                mark = "⏲ " + time.strftime("%H:%M", time.localtime(x["due"]))
            bits.append(f"{name}{(' (' + letter + ')') if letter else ''} {mark}")
            states.append(x["status"])
        if any(s in ("queued", "posting") for s in states):
            return "Posting…", "   ".join(bits), "", False
        if any(s == "scheduled" for s in states):
            return "Scheduled", "   ".join(bits), "", False
        if any(s == "failed" for s in states):
            return "Some posts failed", "   ".join(bits), "bad", True
        if any(s == "unconfirmed" for s in states):
            return "Posted (check the ? ones)", "   ".join(bits), "ok", True
        return "Posted", "   ".join(bits), "ok", True

    def refresh(self):
        t = self.tree
        if not t.winfo_exists():
            return
        sel = t.selection()
        t.delete(*t.get_children())
        working = failed = 0
        run_total = run_done = 0
        for p in self._rows():
            text, posted, tag, done = self.status_of(p)
            o = p["origin"]
            dur = float((p.get("info") or {}).get("duration") or 0)
            t.insert("", "end", iid=p["id"], text=p.get("title") or p["name"],
                     values=(o.get("by") or "—", o.get("views", ""),
                             f"{int(dur // 60)}:{int(dur % 60):02d}" if dur else "",
                             importer.ago(o.get("created")) if o.get("created") else "", text, posted),
                     tags=(tag,) if tag else ())
            working += 0 if done else 1
            failed += 1 if tag == "bad" else 0
            if p["id"] in self.run_pids:
                run_total += 1
                run_done += 1 if done else 0
        for i in sel:
            if t.exists(i):
                t.selection_add(i)
        if self.running:
            return
        if working:
            self.set_dot("amber")
            self.state.configure(text=f"Working on {working} clip(s)…")
            if run_total:
                self.bar.configure(value=0.25 + 0.75 * run_done / run_total)
        else:
            if run_total:
                self.bar.configure(value=1.0)
            if failed and self.run_pids:
                self.set_dot("red")
                self.state.configure(text="Done, with problems")
            elif self.app.accounts or self.app.projects:
                self.set_dot("green")
                self.state.configure(text="All done" if self.run_pids else "Ready")
            else:
                self.set_dot("grey")
                self.state.configure(text="Ready")

    def _open_clip(self):
        sel = self.tree.selection()
        if sel:
            self.app.open_in_editor(sel[0])

    def _row_menu(self, e):
        row = self.tree.identify_row(e.y)
        if not row:
            return
        self.tree.selection_set(row)
        p = self.app.projects.get(row)
        if not p:
            return
        from ..util import open_path, show_in_folder
        m = tk.Menu(self.app.root, tearoff=0)
        m.add_command(label="Open in the editor", command=lambda: self.app.open_in_editor(row))
        if p.get("output"):
            m.add_command(label="Play the reel", command=lambda: open_path(p["output"]))
            m.add_command(label="Show in folder", command=lambda: show_in_folder(p["output"]))
        links = [x for x in (p.get("posts") or []) if x.get("url")]
        if links:
            m.add_separator()
            for x in links:
                m.add_command(label=f"Open post on {x.get('label', '')}", command=lambda u=x["url"]: open_path(u))
        failed = [x for x in (p.get("posts") or []) if x.get("status") == "failed"]
        if failed:
            m.add_separator()
            m.add_command(label="Try the failed posts again", command=lambda: self.app.retry_posts(row))
        m.tk_popup(e.x_root, e.y_root)


def _tts_channel():
    """The channel Chat TTS reads, so it only has to be typed once."""
    try:
        from ..tts.chat_tts import load_data
        return load_data()["settings"].get("channel") or ""
    except Exception:
        return ""
