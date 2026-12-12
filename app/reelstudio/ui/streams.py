"""Window: a channel's past streams. Let it find the best moments and make reels from them, or download a
whole stream to pick moments yourself in Find moments."""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .. import importer
from ..util import open_path


def _hm(sec):
    sec = int(sec)
    return f"{sec // 3600}h {sec % 3600 // 60:02d}m" if sec >= 3600 else f"{sec // 60}m"


class StreamsPanel:
    """A channel's past streams, inside Get clips (or a window for a pasted link)."""

    def __init__(self, parent, app, channel="", vods=None, embedded=True):
        self.app = app
        self.embedded = embedded
        self.channel = importer.channel_name(channel) if channel else ""
        self.given = list(vods or [])
        self.vods = []
        try:
            k = max(1.0, float(app.root.tk.call("tk", "scaling")) / 1.3333)
        except Exception:
            k = 1.0
        f = self.frame = ttk.Frame(parent, padding=0 if embedded else 12)
        top = ttk.Frame(f)
        top.pack(fill="x")
        self.title = ttk.Label(top, text="Past streams", style="Head.TLabel")
        self.title.pack(side="left")
        ttk.Label(f, style="Muted.TLabel", wraplength=int(470 * k), justify="left",
                  text="Pick one, then review it (its laughs, TTS and best moments) or let it find the best "
                       "moments and make reels. Only the stream's sound is downloaded for that.").pack(
            anchor="w", pady=(2, 0))
        ttk.Button(top, text="Refresh", command=self.load).pack(side="right")
        cols = (("title", "Stream", 250), ("when", "When", 90), ("len", "Length", 60), ("state", "", 90))
        self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", height=6 if embedded else 12,
                                 selectmode="browse")
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=int(w * k), anchor="w", stretch=c == "title")
        self.tree.pack(fill="both", expand=True, pady=(4, 0))
        self.tree.bind("<Double-1>", lambda e: self.review("best"))   # (it asks before downloading anything)
        a2 = ttk.Frame(f)
        a2.pack(fill="x", pady=(8, 0))
        a = ttk.Frame(f)
        a.pack(fill="x", pady=(6, 0))
        ttk.Button(a, text="★ Find the best moments", style="Accent.TButton", command=self.find).pack(side="left")
        ttk.Label(a, text="how many").pack(side="left", padx=(10, 4))
        self.count = tk.IntVar(value=int(app.settings.get("vodscout_top") or 5))
        ttk.Spinbox(a, from_=1, to=30, textvariable=self.count, width=3).pack(side="left")
        self.post = tk.BooleanVar(value=False)
        ttk.Checkbutton(a, text="and post them", variable=self.post).pack(side="left", padx=(12, 0))
        hb = ttk.Button(a2, text="Review it", command=lambda: self.review("best"))
        hb.pack(side="left")
        tb = ttk.Button(a2, text="😂 Laughs & TTS", command=lambda: self.review("tts"))
        tb.pack(side="left", padx=6)
        mb = ttk.Menubutton(a2, text="More ▾")
        m = tk.Menu(mb, tearoff=0)
        m.add_command(label="Open it on Twitch", command=self.watch)
        m.add_command(label="⬇ Download the whole stream (big)…", command=self.download)
        mb["menu"] = m
        mb.pack(side="left")
        from .tooltip import tip
        tip(hb, "See the stream's best moments over a graph of its laughter. Watch them one by one or all in a "
                "row, remove the bad ones, then make separate reels or one widescreen video with subtitles.")
        tip(tb, "The biggest laughs, and the TTS messages that got the biggest laugh - with the laughter and the "
                "messages around each one. Make a clip of one, or a compilation of the top ones.")
        self.msg = ttk.Label(f, style="Muted.TLabel", text="")
        self.msg.pack(anchor="w", pady=(4, 0))
        self.win = f.winfo_toplevel()

    def add_vod(self, vod):
        """A pasted stream link: put it at the top and select it."""
        self.given = [vod] + [v for v in self.given if v["id"] != vod["id"]]
        vods = [vod] + [v for v in self.vods if v["id"] != vod["id"]]
        vod["scanned"] = importer.vod_scanned(vod)
        self._loaded(vods)
        self.msg.configure(text=f"\"{vod['title'][:60]}\" - pick what to make from it")


    def load(self):
        if not self.embedded and self.given and not self.channel:
            self._loaded(self.given)
            return
        if self.embedded:
            ch = self.app.home.channel.get().strip() if hasattr(self.app, "home") else ""
            try:
                self.channel = importer.channel_name(ch) if ch else ""
            except RuntimeError:
                self.channel = ""
        if not self.channel:
            self.title.configure(text="Past streams")
            self.msg.configure(text="Type the Twitch channel on the Clips tab to see its past streams here.")
            return
        self.title.configure(text=f"Past streams on {self.channel}")
        self.msg.configure(text="Looking…")

        def work():
            try:
                vods = importer.list_vods(self.channel, hours=24 * 60, limit=30)
                for v in vods:
                    v["scanned"] = importer.vod_scanned(v)
                self.app.jobs.call(self._loaded, vods)
            except Exception as e:
                msg = str(e)
                self.app.jobs.call(lambda: self.frame.winfo_exists() and self.msg.configure(text=f"✗ {msg[:150]}"))

        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, vods):
        if not self.frame.winfo_exists():
            return
        extra = [v for v in self.given if v["id"] not in {x["id"] for x in vods}]
        vods = extra + vods
        self.vods = vods
        self.tree.delete(*self.tree.get_children())
        for v in vods:
            self.tree.insert("", "end", iid=v["id"], values=(
                v["title"][:80], importer.ago(v.get("created")), _hm(v.get("duration") or 0),
                "✓ listened to already" if v.get("scanned") else ""))
        if vods:
            self.tree.selection_set(vods[0]["id"])
        self.msg.configure(text=f"{len(vods)} past streams" if vods else
                           "No past streams found (Twitch keeps them 7-60 days, depending on the channel).")

    def _sel(self):
        sel = self.tree.selection()
        v = next((x for x in self.vods if sel and x["id"] == sel[0]), None)
        if not v:
            messagebox.showinfo("Reel Studio", "Pick a stream first.", parent=self.win)
        return v

    def confirm_listen(self, v, what):
        """Listening to a stream downloads its whole sound the first time: say so and ask."""
        if importer.vod_scanned(v):
            return True
        hrs = (v.get("duration") or 0) / 3600
        return messagebox.askyesno(
            "Reel Studio", f"{what} needs to listen to the whole stream first.\n\n"
                           f"\"{v['title'][:60]}\" is {_hm(v.get('duration') or 0)} long, so that's about "
                           f"{max(10, int(hrs * 75))} MB of sound to download and a few minutes of listening "
                           "(the video isn't downloaded). It only happens once per stream.\n\nGo ahead?",
            parent=self.win)

    def find(self):
        v = self._sel()
        if not v:
            return
        if not self.confirm_listen(v, "Finding the best moments"):
            return
        try:
            n = max(1, min(20, int(self.count.get())))
        except Exception:
            n = 5
        h = self.app.home
        post = bool(self.post.get())
        ids = h.ticked_ids() if post else []
        if post and not ids:
            messagebox.showinfo("Reel Studio", "Tick at least one account under Clips → Upload first.",
                                parent=self.win)
            return
        self.app.settings.set("vodscout_top", n)
        opts = {"source": "vods", "channel": self.channel, "hours": 24 * 60, "limit": n, "min_views": 0,
                "top": n, "which": "", "accounts": ids, "gap": 0, "review": bool(h.review.get()), "vod": v}
        self.app.start_import(opts)
        self.app.show_tab("clips")
        self.msg.configure(text=f"Finding the best {n} moments in \"{v['title'][:40]}\" - they appear in My clips")

    def download(self):
        v = self._sel()
        if not v:
            return
        if self.app.guard("that"):
            return
        hrs = (v.get("duration") or 0) / 3600
        if not messagebox.askyesno("Reel Studio", f"Download the whole stream ({_hm(v.get('duration') or 0)}, "
                                                  f"roughly {max(1, round(hrs * 2.5))} GB at 1080p)? It opens in "
                                                  "Find moments when it's done.", parent=self.win):
            return
        settings = self.app.settings

        def work(job, progress):
            return importer.download_vod(v, settings, progress, job.cancel)

        def done(job):
            self.app.show_tab("moments")
            self.app.moments.open_vod(str(job.result))

        self.app.jobs.submit("import", f"Downloading the stream \"{v['title'][:40]}\"", work, None, done,
                             lambda job, e: self.app.error("Downloading the stream failed", e))
        self.msg.configure(text="Downloading - see the bar at the top of Reel Studio")

    def highlights(self):
        v = self._sel()
        if not v:
            return
        if self.app.guard("that"):
            return
        try:
            n = max(2, min(30, int(self.count.get())))
        except Exception:
            n = 8
        from .. import highlights
        settings = self.app.settings
        self.app._check_engines()

        def work(job, progress):
            return highlights.make(v, settings, n=n, length=40, progress=progress, cancel=job.cancel)

        def done(job):
            self.app.status(f"Highlights video ready: {job.result}")
            open_path(job.result)

        self.app.jobs.submit("render", f"Highlights video of \"{v['title'][:40]}\" ({n} moments)", work, None, done,
                             lambda job, e: self.app.error("Making the highlights video failed", e))
        self.msg.configure(text=f"Making a highlights video of the best {n} moments - it opens when it's done")

    def review(self, tab):
        v = self._sel()
        if not v:
            return
        try:
            n = max(3, min(30, int(self.count.get())))
        except Exception:
            n = 10
        if not self.confirm_listen(v, "Reviewing it"):
            return
        from .vod_review import VodReview
        VodReview(self.app, v, tab=tab, count=max(n, 10 if tab != "tts" else 5))

    def watch(self):
        v = self._sel()
        if v:
            open_path(v["url"])


class StreamsWindow:
    """The same list in its own window (only for a channel other than the one on Get clips)."""

    def __init__(self, app, channel, vods=None):
        win = tk.Toplevel(app.root)
        win.title("Past streams - Reel Studio")
        win.geometry("980x520")
        self.panel = StreamsPanel(win, app, channel, vods, embedded=False)
        self.panel.frame.pack(fill="both", expand=True)
        self.panel.load()
