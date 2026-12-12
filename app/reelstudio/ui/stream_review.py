"""Watching for the end of a stream, and the window to review the clips viewers made."""
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import messagebox, ttk

from .. import importer, stream_clips as sc
from ..upload import browser as ub
from ..util import log
from .dialogs import _center


class StreamWatcher:
    """Gathers the clips viewers made during your last stream - when you ask (the button), and once when
    Chat TTS disconnects or Reel Studio opens after a stream. No checking every few minutes.

    A stream is found from the channel's recent VODs. VODs that follow each other closely (say the stream
    crashed and came back) count as one stream, so every part's clips are gathered together."""

    JOIN_GAP = 45 * 60      # VODs this close together are one stream

    def __init__(self, app):
        self.app = app
        self.channel = None
        self.busy = False
        self.after_id = None
        ch = (app.settings.get("stream_watch") or {}).get("channel") or app.settings.get("twitch_channel")
        if ch and app.settings.get("collect_stream_clips", True):
            self.channel = ch.lower()
            app.root.after(15000, lambda: self.check_once(quiet=True))

    def watch(self, channel):
        """Remember the channel (Chat TTS connected, or typed on Get clips). Nothing runs until it's needed."""
        if channel:
            self.channel = channel.lower()
            st = dict(self.app.settings.get("stream_watch") or {})
            st["channel"] = self.channel
            self.app.settings.set("stream_watch", st)

    def disconnected(self):
        """Chat TTS disconnected - often the end of a stream. Look once, a couple of minutes later."""
        if self.channel and self.app.settings.get("collect_stream_clips", True):
            if self.after_id:
                self.app.root.after_cancel(self.after_id)
            self.after_id = self.app.root.after(120_000, lambda: self.check_once(quiet=True))

    def check(self):          # older name
        self.check_once(quiet=True)

    @classmethod
    def last_stream(cls, ch):
        """(started, ended, [vod ids], live) of the channel's latest stream, joining VODs split by a crash."""
        live = None
        try:
            live = sc.live_info(ch)
        except Exception:
            pass
        try:
            vods = importer.list_vods(ch, hours=72, limit=12)
        except Exception as e:
            log.info("stream VOD list: %s", e)
            vods = []
        vods = sorted([v for v in vods if v.get("created")], key=lambda v: v["created"])
        groups = []
        for v in vods:
            end = v["created"] + float(v.get("duration") or 0)
            if groups and v["created"] - groups[-1]["end"] <= cls.JOIN_GAP:
                groups[-1]["end"] = max(groups[-1]["end"], end)
                groups[-1]["ids"].append(v["id"])
            else:
                groups.append({"start": v["created"], "end": end, "ids": [v["id"]]})
        if live:
            if groups and live["started"] - groups[-1]["end"] <= cls.JOIN_GAP + 600:
                groups[-1]["end"] = time.time()
            elif not groups or live["started"] > groups[-1]["start"] + 60:
                groups.append({"start": live["started"], "end": time.time(), "ids": [live["id"]]})
        if not groups:
            return None
        g = groups[-1]
        return g["start"], g["end"], g["ids"], bool(live)

    def check_once(self, quiet=True):
        """See if the last stream's clips have been gathered; gather them if not (or always, when asked)."""
        ch = self.channel
        if not ch or self.busy:
            return
        self.busy = True

        def work():
            try:
                found = self.last_stream(ch)
            finally:
                self.busy = False
            if not found:
                if not quiet:
                    self.app.jobs.call(self.app.status, f"No recent streams found for {ch} (are VODs turned on?)")
                return
            started, ended, ids, live = found
            sid = "+".join(ids)
            done = next((s for s in self.app.settings.get("stream_sessions") or [] if s.get("stream_id") == sid), None)
            if quiet and (live or (done and done.get("ended", 0) >= ended - 60)):
                return     # still live, or already gathered
            self.app.jobs.call(self.collect, ch, started, max(ended, time.time() if live else ended), sid, not live)
        threading.Thread(target=work, daemon=True).start()

    def collect_now(self, channel=None):
        """The button: gather the clips from the last stream (all of its parts), or the one going on now."""
        ch = (channel or self.channel or "").lower()
        if not ch:
            self.app.status("Type your Twitch channel on the Chat TTS tab first.")
            return
        self.channel = ch
        self.app.status(f"Looking at {ch}'s recent streams…")
        self.check_once(quiet=False)

    def collect(self, ch, started, ended, stream_id=None, ended_now=True):
        """List the stream's clips, download them and make the reels (no posting), then open the review."""
        app = self.app
        old = next((s for s in app.settings.get("stream_sessions") or []
                    if stream_id and s.get("stream_id") == stream_id), None)
        sess = old or {"id": uuid.uuid4().hex[:8], "channel": ch, "started": started, "ended": ended, "pids": [],
                       "reviewed": False, "stream_id": stream_id}
        sess["ended"] = ended
        app.status("Getting the clips viewers made…" if not ended_now else
                   "Stream ended - getting the clips viewers made…")

        def work(job, progress):
            clips = sc.clips_during(ch, started, ended + 600)
            got = []
            for i, c in enumerate(clips):
                if job.cancel.cancelled:
                    break
                progress(i / max(1, len(clips)), f"Downloading clip {i + 1} of {len(clips)}: {c['title'][:40]}")
                try:
                    got.append((importer.fetch_twitch(c, app.settings, cancel=job.cancel), c))
                except Exception as e:
                    log.info("couldn't download %s: %s", c.get("url"), e)
            return got

        def done(job):
            for path, c in job.result:
                pid = app.add_for_review(path, c, sess["id"])
                if pid:
                    sess["pids"].append(pid)
                    importer.mark_imported(c["key"], {"title": c["title"], "time": time.time()})
            new = len(job.result)
            sessions = [x for x in (app.settings.get("stream_sessions") or [])
                        if x["pids"] and x["id"] != sess["id"]][-9:] + [sess]
            app.settings.set("stream_sessions", sessions)
            if not sess["pids"]:
                app.status("No clips have been made in this stream yet." if not ended_now else
                           "Stream ended - nobody made a clip this time.")
                if app.settings.get("stream_sessions") and any(x["pids"] for x in sessions):
                    StreamReview(app)  # show earlier streams' clips instead
                return
            app.status(f"{new} new clip(s), {len(sess['pids'])} to review. Their reels are being made now.")
            StreamReview(app, sess["id"])

        app.jobs.submit("import", f"Gathering clips from {ch}'s stream", work, on_done=done,
                        on_error=lambda j, e: app.error("Couldn't get the stream's clips", e))


def latest_unreviewed(app):
    return next((s for s in reversed(app.settings.get("stream_sessions") or [])
                 if not s.get("reviewed") and s.get("pids")), None)


class StreamReview:
    """Go through the clips viewers made: watch each one here, keep or skip it, make it longer if it starts
    or ends too soon, then post the kept ones."""

    def __init__(self, app, sid=None):
        self.app = app
        sessions = app.settings.get("stream_sessions") or []
        if not sessions:
            messagebox.showinfo("Reel Studio", "No streams yet. While Chat TTS is connected, the clips viewers "
                                               "make are gathered here when the stream ends.")
            return
        self.sess = next((s for s in sessions if s["id"] == sid), None) or latest_unreviewed(app) or sessions[-1]
        self.ticked = set(self.sess.get("ticked") or [])
        self.skipped = set(self.sess.get("skipped") or [])
        self.show_reel = True
        self.loaded = None
        win = tk.Toplevel(app.root)
        self.win = win
        win.title("Clips from your stream - Reel Studio")
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        self.k = k
        win.geometry(f"{int(1180 * k)}x{int(760 * k)}")
        win.minsize(int(940 * k), int(620 * k))
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text="Clips viewers made during the stream", style="Title.TLabel").pack(side="left")
        names = [sc.fmt_session(s) for s in sessions]
        self.pick = tk.StringVar(value=sc.fmt_session(self.sess))
        cb = ttk.Combobox(top, textvariable=self.pick, values=names[::-1], state="readonly", width=40)
        cb.pack(side="right")
        cb.bind("<<ComboboxSelected>>", lambda e: self._switch(sessions[names.index(self.pick.get())]))
        ttk.Label(f, style="Muted.TLabel", text=(
            "Watch each one and press K to keep or X to skip - it moves on to the next by itself. "
            "↑ ↓ to move, Space to play or pause. Nothing is posted until you press Post the kept ones."
        )).pack(anchor="w", pady=(4, 8))

        # bottom: accounts + post
        b2 = ttk.Frame(f)
        b2.pack(side="bottom", fill="x", pady=(10, 0))
        self.msg = ttk.Label(b2, style="Muted.TLabel")
        self.msg.pack(side="left")
        ttk.Button(b2, text="Close", command=self.close).pack(side="right")
        ttk.Button(b2, text="Remove the skipped ones", command=self.remove_unticked).pack(side="right", padx=6)
        ttk.Button(b2, text="Post the kept ones", style="Accent.TButton", command=self.post).pack(side="right")
        acc = ttk.LabelFrame(f, text=" Post the kept clips to ", padding=8)
        acc.pack(side="bottom", fill="x")
        home = set(app.home.ticked_ids()) if hasattr(app.home, "ticked_ids") else set()
        self.acc = {}
        row = ttk.Frame(acc)
        row.pack(fill="x")
        for i, a in enumerate(app.accounts):
            v = tk.BooleanVar(value=a["id"] in home)
            ttk.Checkbutton(row, text=f"{ub.PLATFORMS[a['platform']]['name']} - {a['label']}", variable=v).grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 18))
            self.acc[a["id"]] = v
        if not app.accounts:
            ttk.Label(row, text="No accounts yet - add them under Clips → Upload.").pack(anchor="w")

        body = ttk.PanedWindow(f, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        right = ttk.Frame(body, padding=(14, 0, 0, 0))
        body.add(left, weight=1)
        body.add(right, weight=0)
        cols = (("tick", "Keep?", 64), ("title", "Clip", 240), ("by", "Clipped by", 110), ("views", "Views", 50),
                ("len", "Length", 54), ("state", "Reel", 100), ("posted", "Posted", 80))
        self.tree = ttk.Treeview(left, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=int(w * k), anchor="center" if c in ("tick", "views", "len") else "w",
                             stretch=c == "title")
        self.tree.tag_configure("keep", foreground="#7ad7a0")
        self.tree.tag_configure("skip", foreground="#8a8a92")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.tree.bind("<Double-1>", lambda e: self.toggle_play())

        # right: the clip itself
        ttk.Frame(right, width=int(440 * k), height=1).pack()   # keeps the player side wide enough
        self.head = ttk.Label(right, text="", style="Head.TLabel", wraplength=int(420 * k), justify="left")
        self.head.pack(anchor="w")
        self.sub = ttk.Label(right, text="", style="Muted.TLabel")
        self.sub.pack(anchor="w", pady=(0, 6))
        sw = ttk.Frame(right)
        sw.pack(anchor="w")
        self.view = tk.StringVar(value="reel")
        ttk.Radiobutton(sw, text="The reel", value="reel", variable=self.view, command=self._reload
                        ).pack(side="left")
        ttk.Radiobutton(sw, text="The original clip", value="orig", variable=self.view, command=self._reload
                        ).pack(side="left", padx=(10, 0))
        from .player_panel import PlayerPanel
        self.BOX = int(420 * k)
        self.panel = PlayerPanel(right, app, box=self.BOX, title=False)
        self.panel.stage.configure(height=self.BOX)
        self.panel.frame.pack(fill="x", pady=6)
        self.player = self.panel.player
        self.time_lbl = ttk.Label(right, style="Muted.TLabel", text="")
        self.time_lbl.pack(anchor="w")
        kb = ttk.Frame(right)
        kb.pack(fill="x", pady=(8, 0))
        ttk.Button(kb, text="✓ Keep  (K)", style="Accent.TButton", command=lambda: self.decide(True)
                   ).pack(side="left")
        ttk.Button(kb, text="✗ Skip  (X)", command=lambda: self.decide(False)).pack(side="left", padx=6)
        ttk.Button(kb, text="◀", width=3, command=lambda: self.step(-1)).pack(side="left", padx=(12, 0))
        ttk.Button(kb, text="▶", width=3, command=lambda: self.step(1)).pack(side="left")
        lg = ttk.Frame(right)
        lg.pack(fill="x", pady=(10, 0))
        ttk.Label(lg, text="Starts or ends too soon?").pack(side="left")
        ttk.Button(lg, text="+5 s before", command=lambda: self.longer(5, 0)).pack(side="left", padx=(8, 4))
        ttk.Button(lg, text="+10 s after", command=lambda: self.longer(0, 10)).pack(side="left")
        ttk.Label(right, style="Muted.TLabel", wraplength=int(420 * k), justify="left", text=(
            "Gets the extra seconds from the saved stream on Twitch and makes the reel again.")).pack(anchor="w",
                                                                                                 pady=(4, 0))
        ttk.Button(right, text="Open in the editor…", command=self.edit).pack(anchor="w", pady=(8, 0))

        for key, fn in (("k", lambda: self.decide(True)), ("x", lambda: self.decide(False)),
                        ("Delete", lambda: self.decide(False)), ("Down", lambda: self.step(1)),
                        ("Up", lambda: self.step(-1)), ("Right", lambda: self.step(1)),
                        ("Left", lambda: self.step(-1)), ("space", self.toggle_play)):
            win.bind(f"<{key}>" if len(key) > 1 else f"<KeyPress-{key}>", lambda e, fn=fn: (fn(), "break")[1])
        self.tree.bind("<space>", lambda e: (self.toggle_play(), "break")[1])
        self.tree.bind("<Up>", lambda e: (self.step(-1), "break")[1])
        self.tree.bind("<Down>", lambda e: (self.step(1), "break")[1])
        self.refresh()
        _center(win, app.root)
        win.protocol("WM_DELETE_WINDOW", self.close)
        kids = self.tree.get_children()
        first = next((x for x in kids if x not in self.ticked and x not in self.skipped), kids[0] if kids else None)
        if first:
            self.tree.selection_set(first)
            self.tree.see(first)
        self.tree.focus_set()
        self._poll()
        self._fill_clippers()

    def _fill_clippers(self):
        """Clips got before Reel Studio kept who clipped them: ask Twitch, once, in the background."""
        need = [p for p in self._rows() if not (p.get("origin") or {}).get("by") and (p.get("twitch") or {}).get("slug")]
        if not need:
            return

        def work():
            for p in need:
                try:
                    d = importer.clip_details(p["twitch"]["slug"])
                except Exception:
                    continue
                if d.get("by"):
                    def put(p=p, d=d):
                        o = p.setdefault("origin", {})
                        o["by"] = d["by"]
                        o["game"] = o.get("game") or d["game"]
                        o["views"] = d["views"] or o.get("views")
                        self.app.save_project(p)
                        if self.win.winfo_exists():
                            self.refresh()
                            if self._sel() == p["id"]:
                                self._picked()
                    self.app.jobs.call(put)

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------------- list
    def _switch(self, s):
        self._store()
        self.sess = s
        self.ticked = set(s.get("ticked") or [])
        self.skipped = set(s.get("skipped") or [])
        self.refresh()

    def _rows(self):
        return [self.app.projects[p] for p in self.sess["pids"] if p in self.app.projects]

    @staticmethod
    def _ready(p):
        st = p.get("status") or {}
        return st.get("render") == "done" and p.get("output") and Path(p["output"]).exists()

    def refresh(self):
        keep = self._sel()
        self.tree.delete(*self.tree.get_children())
        for p in sorted(self._rows(), key=lambda p: -int((p.get("origin") or {}).get("views") or 0)):
            st = p.get("status") or {}
            if self._ready(p):
                state = "✓ ready"
            elif "failed" in (st.get("face"), st.get("captions"), st.get("render")):
                state = "✗ failed - Edit"
            elif st.get("captions") == "needs_engine":
                state = "needs speech engine"
            else:
                state = "being made…"
            posted = ", ".join(sorted({x["label"] for x in p.get("posts") or []
                                       if x.get("status") in ("posted", "unconfirmed")})) or \
                ("queued" if any(x.get("status") == "scheduled" for x in p.get("posts") or []) else "")
            dur = float(p["info"].get("duration") or 0)
            o = p.get("origin") or {}
            pid = p["id"]
            tick = "✓ Keep" if pid in self.ticked else "✗ Skip" if pid in self.skipped else "-"
            self.tree.insert("", "end", iid=pid, tags=("keep",) if pid in self.ticked else
                             ("skip",) if pid in self.skipped else (), values=(
                                 tick, p["title"][:70], o.get("by") or "-", o.get("views", ""),
                                 f"{int(dur // 60)}:{int(dur % 60):02d}", state, posted))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        n = len(self._rows())
        left = n - len((self.ticked | self.skipped) & set(self.sess["pids"]))
        self.msg.configure(text=f"{len(self.ticked & set(self.sess['pids']))} kept · "
                                f"{len(self.skipped & set(self.sess['pids']))} skipped · {left} to go")

    def _poll(self):
        if self.win.winfo_exists():
            p = self.app.projects.get(self._sel() or "")
            was = bool(p and self._ready(p))
            self.refresh()
            if p and not was and self._ready(p) and self.loaded and self.loaded[0] == p["id"] \
                    and not self.player.playing:
                self._reload()   # its reel just finished: show that instead of the original
            self.win.after(3000, self._poll)

    def _sel(self):
        s = self.tree.selection()
        return s[0] if s else None

    def _click(self, e):
        if self.tree.identify_column(e.x) == "#1":
            row = self.tree.identify_row(e.y)
            if row:
                self.tree.selection_set(row)
                self.decide(row not in self.ticked, advance=False)
                return "break"

    def _toggle(self, pid):
        if pid:
            self.tree.selection_set(pid)
            self.decide(pid not in self.ticked, advance=False)

    def decide(self, keep, advance=True):
        pid = self._sel()
        if not pid:
            return
        (self.ticked if keep else self.skipped).add(pid)
        (self.skipped if keep else self.ticked).discard(pid)
        self._store()
        self.refresh()
        if advance:
            self.step(1, autoplay=True)

    def step(self, d, autoplay=False):
        kids = list(self.tree.get_children())
        if not kids:
            return
        cur = self._sel()
        i = kids.index(cur) if cur in kids else -1
        j = max(0, min(len(kids) - 1, i + d))
        if j == i and d > 0:
            self.msg.configure(text=self.msg.cget("text").split("  ·  ")[0] + "  ·  that was the last one")
            return
        self.tree.selection_set(kids[j])
        self.tree.see(kids[j])
        if autoplay:
            self.win.after(150, self.panel.play)

    def _all(self, on):
        self.ticked = set(self.sess["pids"]) if on else set()
        self._store()
        self.refresh()

    def _store(self):
        self.sess["ticked"] = sorted(self.ticked)
        self.sess["skipped"] = sorted(self.skipped)
        self._save()

    def _save(self):
        sessions = self.app.settings.get("stream_sessions") or []
        for i, s in enumerate(sessions):
            if s["id"] == self.sess["id"]:
                sessions[i] = self.sess
        self.app.settings.set("stream_sessions", sessions)

    # ---------------------------------------------------------------- watching
    def _picked(self):
        p = self.app.projects.get(self._sel() or "")
        if not p:
            return
        o = p.get("origin") or {}
        dur = float(p["info"].get("duration") or 0)
        self.head.configure(text=p["title"][:120])
        bits = [f"clipped by {o['by']}" if o.get("by") else "", f"{o['views']} views" if o.get("views") else "",
                f"{int(dur)} s", o.get("game") or ""]
        self.sub.configure(text=" · ".join(b for b in bits if b))
        self._reload()

    def _reload(self):
        p = self.app.projects.get(self._sel() or "")
        if not p:
            return
        reel = self.view.get() == "reel" and self._ready(p)
        path = p["output"] if reel else p.get("source")
        if not path or not Path(path).exists():
            return
        if self.loaded == (p["id"], path):
            return
        info = p.get("info") or {}
        ar = 9 / 16 if reel else (info.get("width") or 16) / max(1, info.get("height") or 9)
        if not self.panel.load(path, aspect=ar):
            return
        self.loaded = (p["id"], path)
        self.time_lbl.configure(text="" if reel or self.view.get() == "orig" else
                                "Reel not ready yet - showing the clip")

    def toggle_play(self):
        self.panel.toggle()

    def play(self, reel=True):
        self.view.set("reel" if reel else "orig")
        self._reload()
        self.toggle_play()

    def edit(self):
        pid = self._sel()
        if pid in self.app.projects:
            self.panel.stop()
            self.app.edit.load(pid)
            self.app.show_tab("edit")

    def longer(self, before, after):
        """Get the clip again from the stream's VOD with a few more seconds, and swap it in."""
        pid = self._sel()
        p = self.app.projects.get(pid or "")
        if not p:
            return
        if self.app.guard("making it longer"):
            return
        tw = p.get("twitch") or {}
        o = dict(p.get("origin") or {})
        dur = float(p["info"].get("duration") or 0)
        app, sess = self.app, self.sess
        self.msg.configure(text="Getting a longer version from the stream…")

        def work(job, progress):
            vid, off = tw.get("vod"), tw.get("vod_offset")
            if not vid and tw.get("slug"):
                vid, off = importer.clip_position(tw["slug"])
            if not vid or off is None:
                raise RuntimeError("This clip's stream isn't saved on Twitch any more (or never was), so there's "
                                   "nothing either side of it to add. Edit can still trim it.")
            ch = tw.get("channel") or sess.get("channel")
            st, en = max(0.0, float(off) - before), float(off) + dur + after
            item = {"kind": "vodmoment", "key": f"longer:{vid}:{int(st)}:{int(en)}", "vod_id": vid,
                    "url": f"https://www.twitch.tv/videos/{vid}", "channel": ch, "start": st, "end": en,
                    "name": p["title"][:40], "title": p["title"], "why": "", "by": o.get("by", ""),
                    "views": o.get("views", 0), "created": o.get("created"), "game": o.get("game", "")}
            return importer.fetch_vod_section(item, app.settings, progress, job.cancel), item

        def done(job):
            path, item = job.result
            new = app.add_for_review(path, item, sess["id"])
            if not new:
                return
            np_ = app.projects[new]
            np_["title"], np_["name"] = p["title"], p["name"]
            np_["origin"]["label"] = (p.get("origin") or {}).get("label", "")
            app.save_project(np_)
            sess["pids"] = [new if x == pid else x for x in sess["pids"]]
            if pid in self.ticked:
                self.ticked.discard(pid)
                self.ticked.add(new)
            self.skipped.discard(pid)
            app.remove_clips([pid])
            self._store()
            if self.win.winfo_exists():
                self.loaded = None
                self.refresh()
                self.tree.selection_set(new)
                self.msg.configure(text=f"Now {int(item['end'] - item['start'])} s - its reel is being made again.")

        app.jobs.submit("import", f"Making \"{p['title'][:30]}\" longer", work, None, done,
                        lambda job, e: (self.msg.configure(text=str(e)[:140]) if self.win.winfo_exists() else None))

    # ---------------------------------------------------------------- posting
    def post(self):
        accs = [a for a in self.app.accounts if self.acc.get(a["id"]) and self.acc[a["id"]].get()]
        pids = [p for p in self.sess["pids"] if p in self.ticked and p in self.app.projects]
        if not pids:
            messagebox.showinfo("Reel Studio", "Keep at least one clip (K).", parent=self.win)
            return
        if not accs:
            messagebox.showinfo("Reel Studio", "Tick at least one account to post to.", parent=self.win)
            return
        from .tab_home import GAPS
        h = self.app.home
        gap = dict(GAPS).get(h.gap.get(), 0) if hasattr(h, "gap") else 0
        review = bool(h.review.get()) if hasattr(h, "review") else True
        for pid in pids:
            p = self.app.projects[pid]
            if any(x.get("status") in ("posted", "scheduled", "queued", "posting") for x in p.get("posts") or []):
                continue
            p["autopost"] = {"accounts": [a["id"] for a in accs], "gap": int(gap or 0), "review": review,
                             "started": False}
            self.app.project_changed(pid)
            if (p.get("status") or {}).get("captions") == "done":
                self.app._autopost(pid)  # otherwise it posts as soon as its captions are done
        self.sess["reviewed"] = True
        self._save()
        self.msg.configure(text=f"Posting {len(pids)} clip(s)" + (" - spaced out as set on Upload." if gap else "."))

    def remove_unticked(self):
        gone = [p for p in self.sess["pids"] if p in self.skipped and p in self.app.projects]
        if not gone:
            messagebox.showinfo("Reel Studio", "Nothing skipped yet - press X on the ones you don't want.",
                                parent=self.win)
            return
        if not messagebox.askyesno("Reel Studio", f"Remove the {len(gone)} skipped clip(s) from your clip list?\n\n"
                                                  "The downloaded files stay in the Imported clips folder.",
                                   parent=self.win):
            return
        self.panel.stop()
        self.loaded = None
        self.app.remove_clips(gone)
        self.sess["pids"] = [p for p in self.sess["pids"] if p not in gone]
        self.skipped -= set(gone)
        self.sess["reviewed"] = True
        self._store()
        self.refresh()

    def close(self):
        self._store()
        try:
            self.panel.close()
        except Exception:
            pass
        self.win.destroy()
