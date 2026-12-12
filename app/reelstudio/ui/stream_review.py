"""Watching for the end of a stream, and the window to review the clips viewers made."""
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import messagebox, ttk

from .. import importer, stream_clips as sc
from ..upload import browser as ub
from ..util import log, open_path
from .dialogs import _center


class StreamWatcher:
    """Checks every 2 minutes whether the channel is live; when a stream ends, gathers its clips."""

    def __init__(self, app):
        self.app = app
        self.channel = None
        self.busy = False
        self.after_id = None
        st = app.settings.get("stream_watch") or {}
        if st.get("stream_id"):  # a stream was live when Reel Studio last closed: see if it's over
            self.watch(st.get("channel"))

    def watch(self, channel):
        if not channel or not self.app.settings.get("collect_stream_clips", True):
            return
        self.channel = channel.lower()
        if self.after_id:
            self.app.root.after_cancel(self.after_id)
        self.after_id = self.app.root.after(3000, self.check)

    def check(self):
        self.after_id = self.app.root.after(sc.CHECK_EVERY * 1000, self.check)
        if self.busy or not self.channel:
            return
        self.busy = True
        ch = self.channel

        def work():
            try:
                info = sc.live_info(ch)
                self.app.jobs.call(self._seen, ch, info)
            except Exception as e:
                log.info("live check failed: %s", e)
            finally:
                self.busy = False
        threading.Thread(target=work, daemon=True).start()

    def _seen(self, ch, info):
        s = self.app.settings
        st = dict(s.get("stream_watch") or {})
        if info:
            if st.get("stream_id") != info["id"]:
                st = {"channel": ch, "stream_id": info["id"], "started": info["started"]}
                self.app.status(f"{ch} is live - clips viewers make will be gathered for you to review afterwards.")
            st["last_live"] = time.time()
            s.set("stream_watch", st)
        elif st.get("stream_id") and st.get("channel") == ch:
            s.set("stream_watch", {})
            self.collect(ch, st["started"], st.get("last_live") or time.time(), st.get("stream_id"))

    def collect_now(self, channel=None):
        """The button: get the clips made so far in this stream (or the last one, if it's over)."""
        ch = (channel or self.channel or "").lower()
        if not ch:
            messagebox.showinfo("Reel Studio", "Type your Twitch channel on the Chat TTS tab first.")
            return
        self.app.status(f"Checking {ch}'s stream…")

        def work():
            try:
                info = sc.live_info(ch)
            except Exception as e:
                self.app.jobs.call(self.app.error, "Couldn't reach Twitch", e)
                return
            st = self.app.settings.get("stream_watch") or {}
            if info:
                self.app.jobs.call(self.collect, ch, info["started"], time.time(), info["id"], False)
            else:
                last = next((s for s in reversed(self.app.settings.get("stream_sessions") or [])
                             if s.get("channel") == ch), None)
                started = st.get("started") or (last or {}).get("started") or time.time() - 12 * 3600
                self.app.jobs.call(self.collect, ch, started, time.time(), st.get("stream_id") or
                                   (last or {}).get("stream_id"), True)
        threading.Thread(target=work, daemon=True).start()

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
    """Tick the clips worth posting, check the reels, post the ticked ones."""

    def __init__(self, app, sid=None):
        self.app = app
        sessions = app.settings.get("stream_sessions") or []
        if not sessions:
            messagebox.showinfo("Reel Studio", "No streams yet. While Chat TTS is connected, the clips viewers "
                                               "make are gathered here when the stream ends.")
            return
        self.sess = next((s for s in sessions if s["id"] == sid), None) or latest_unreviewed(app) or sessions[-1]
        self.ticked = set(self.sess.get("ticked") or [])
        win = tk.Toplevel(app.root)
        self.win = win
        win.title("Clips from your stream - Reel Studio")
        try:
            f = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            f = 1.0
        win.geometry(f"{int(980 * f)}x{int(620 * f)}")
        win.transient(app.root)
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
        ttk.Label(f, style="Muted.TLabel", wraplength=940, justify="left", text=(
            "Tick the ones worth posting (click the box or press Space). Their reels are made in the background, "
            "nothing is posted until you press Post. Double-click to watch the reel.")).pack(anchor="w", pady=(4, 8))
        cols = (("tick", "Post?", 50), ("title", "Clip", 360), ("views", "Views", 60), ("len", "Length", 60),
                ("state", "Reel", 150), ("posted", "Posted", 150))
        self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", height=14, selectmode="browse")
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda e: self._toggle(self._sel()))
        self.tree.bind("<Double-1>", lambda e: self.play(reel=True))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=8)
        ttk.Button(b, text="▶ Watch the reel", command=lambda: self.play(True)).pack(side="left")
        ttk.Button(b, text="▶ Watch the original", command=lambda: self.play(False)).pack(side="left", padx=4)
        ttk.Button(b, text="Edit…", command=self.edit).pack(side="left")
        ttk.Button(b, text="Tick all", command=lambda: self._all(True)).pack(side="left", padx=(16, 4))
        ttk.Button(b, text="Untick all", command=lambda: self._all(False)).pack(side="left")
        acc = ttk.LabelFrame(f, text=" Post the ticked clips to ", padding=8)
        acc.pack(fill="x")
        home = set(app.home.ticked_ids()) if hasattr(app.home, "ticked_ids") else set()
        self.acc = {}
        row = ttk.Frame(acc)
        row.pack(fill="x")
        for i, a in enumerate(app.accounts):
            v = tk.BooleanVar(value=a["id"] in home)
            ttk.Checkbutton(row, text=f"{ub.PLATFORMS[a['platform']]['name']} — {a['label']}", variable=v).grid(
                row=i // 3, column=i % 3, sticky="w", padx=(0, 18))
            self.acc[a["id"]] = v
        if not app.accounts:
            ttk.Label(row, text="No accounts yet - add them under Clips → Upload.").pack(anchor="w")
        b2 = ttk.Frame(f)
        b2.pack(fill="x", pady=(10, 0))
        self.msg = ttk.Label(b2, style="Muted.TLabel")
        self.msg.pack(side="left")
        ttk.Button(b2, text="Close", command=self.close).pack(side="right")
        ttk.Button(b2, text="Remove the unticked clips", command=self.remove_unticked).pack(side="right", padx=6)
        ttk.Button(b2, text="Post ticked", style="Accent.TButton", command=self.post).pack(side="right")
        self.refresh()
        _center(win, app.root)
        win.protocol("WM_DELETE_WINDOW", self.close)
        self._poll()

    # ---------------------------------------------------------------- list
    def _switch(self, s):
        self._store()
        self.sess = s
        self.ticked = set(s.get("ticked") or [])
        self.refresh()

    def _rows(self):
        return [self.app.projects[p] for p in self.sess["pids"] if p in self.app.projects]

    def refresh(self):
        keep = self._sel()
        self.tree.delete(*self.tree.get_children())
        for p in sorted(self._rows(), key=lambda p: -int((p.get("origin") or {}).get("views") or 0)):
            st = p.get("status") or {}
            if st.get("render") == "done" and p.get("output") and Path(p["output"]).exists():
                state = "✓ ready"
            elif "failed" in (st.get("face"), st.get("captions"), st.get("render")):
                state = "✗ failed - open Edit"
            elif st.get("captions") == "needs_engine":
                state = "needs the speech engine"
            else:
                state = "being made…"
            posted = ", ".join(sorted({x["label"] for x in p.get("posts") or []
                                       if x.get("status") in ("posted", "unconfirmed")})) or \
                ("queued" if any(x.get("status") == "scheduled" for x in p.get("posts") or []) else "")
            dur = float(p["info"].get("duration") or 0)
            self.tree.insert("", "end", iid=p["id"], values=(
                "☑" if p["id"] in self.ticked else "☐", p["title"][:70], (p.get("origin") or {}).get("views", ""),
                f"{int(dur // 60)}:{int(dur % 60):02d}", state, posted))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        n = len(self._rows())
        self.msg.configure(text=f"{len(self.ticked & set(self.sess['pids']))} of {n} ticked")

    def _poll(self):
        if self.win.winfo_exists():
            self.refresh()
            self.win.after(3000, self._poll)

    def _sel(self):
        s = self.tree.selection()
        return s[0] if s else None

    def _click(self, e):
        if self.tree.identify_column(e.x) == "#1":
            row = self.tree.identify_row(e.y)
            if row:
                self._toggle(row)
                return "break"

    def _toggle(self, pid):
        if not pid:
            return
        self.ticked ^= {pid}
        self._store()
        self.refresh()

    def _all(self, on):
        self.ticked = set(self.sess["pids"]) if on else set()
        self._store()
        self.refresh()

    def _store(self):
        self.sess["ticked"] = sorted(self.ticked)
        self._save()

    def _save(self):
        sessions = self.app.settings.get("stream_sessions") or []
        for i, s in enumerate(sessions):
            if s["id"] == self.sess["id"]:
                sessions[i] = self.sess
        self.app.settings.set("stream_sessions", sessions)

    # ---------------------------------------------------------------- actions
    def play(self, reel=True):
        p = self.app.projects.get(self._sel() or "")
        if not p:
            return
        path = p.get("output") if reel else p.get("source")
        if path and Path(path).exists():
            open_path(path)
        elif reel:
            self.msg.configure(text="That reel isn't ready yet.")

    def edit(self):
        pid = self._sel()
        if pid in self.app.projects:
            self.app.edit.load(pid)
            self.app.show_tab("edit")

    def post(self):
        accs = [a for a in self.app.accounts if self.acc.get(a["id"]) and self.acc[a["id"]].get()]
        pids = [p for p in self.sess["pids"] if p in self.ticked and p in self.app.projects]
        if not pids:
            messagebox.showinfo("Reel Studio", "Tick at least one clip.", parent=self.win)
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
        self.msg.configure(text=f"Posting {len(pids)} clip(s)" + (" - spaced out as set on Home." if gap else "."))

    def remove_unticked(self):
        gone = [p for p in self.sess["pids"] if p not in self.ticked and p in self.app.projects]
        if not gone:
            return
        if not messagebox.askyesno("Reel Studio", f"Remove the {len(gone)} unticked clip(s) from your clip list?\n\n"
                                                  "The downloaded files stay in the Imported clips folder.",
                                   parent=self.win):
            return
        self.app.remove_clips(gone)
        self.sess["pids"] = [p for p in self.sess["pids"] if p not in gone]
        self.sess["reviewed"] = True
        self._save()
        self.refresh()

    def close(self):
        self._store()
        self.win.destroy()
