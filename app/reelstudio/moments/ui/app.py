import os
import queue
import re
import subprocess
import sys
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

from .. import APP_NAME, VERSION, analysis as A, chat as chatmod, ffmpeg_tools as ff, paths, speech
from ... import importer
from ..settings import Settings
from ..util import Cancelled, hms, hms_file, log, parse_time, setup_logging
from . import theme
from .timeline import DetailView, Overview

VIDEO_TYPES = (".mp4", ".mkv", ".mov", ".flv", ".ts", ".webm", ".avi", ".m4v")
WEIGHT_KEYS = ["laugh", "scream", "jump", "loud", "boom", "cheer", "motion", "chat", "chat_funny", "chat_hype", "words"]


class Job:
    def __init__(self, name):
        self.name = name
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class App:
    """The Moments tab: open a long VOD, find the clippable moments, tick the good
    ones and add them to Reel Studio's clips."""

    def __init__(self, host, parent):
        setup_logging()
        paths.ensure_dirs()
        self.host = host
        self.settings = Settings()
        self.root = host.root
        self.frame = ttk.Frame(parent)
        self.dnd = bool(getattr(host, "dnd", False))
        if self.dnd:
            from tkinterdnd2 import DND_FILES
            self._DND = DND_FILES
        theme.sync()
        self.q = queue.Queue()
        self.job = None
        self.scan = None
        self.sig = None
        self.score = None
        self.moments = []
        self.sel = None
        self.sort_by = "score"
        self._rerank_after = None
        self._thumb_imgs = []
        self._thumb_token = 0
        self._player = None
        w = self.settings.get("weights")
        self.weights = dict(w) if isinstance(w, dict) else dict(A.PRESETS.get(self.settings.get("preset"), A.PRESETS["funny"]))
        self._build()
        self.root.after(100, self._poll)

    # ================================================================== layout
    def _build(self):
        r = self.frame
        self.theme_var = tk.StringVar(value="host")
        top = ttk.Frame(r, padding=(6, 6, 6, 2))
        top.pack(fill="x")
        ttk.Button(top, text="Get a stream from Twitch…", style="Accent.TButton",
                   command=lambda: self.host.streams()).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="Open a VOD…", command=self.open_dialog).pack(side="left")
        rb = ttk.Menubutton(top, text="Recent")
        self.recent_menu = tk.Menu(rb, tearoff=0)
        rb["menu"] = self.recent_menu
        rb.pack(side="left", padx=(6, 0))
        self._fill_recent()
        self.title_lbl = ttk.Label(top, text="No VOD open", style="Bold.TLabel")
        self.title_lbl.pack(side="left", padx=10)
        self.info_lbl = ttk.Label(top, text="", style="Muted.TLabel")
        self.info_lbl.pack(side="left")
        ttk.Button(top, text="Find moments again", command=lambda: self.rerank(fresh=True)).pack(side="right")

        ov = ttk.Frame(r, padding=(6, 2))
        ov.pack(fill="x")
        self.overview = Overview(ov, self.select, self._timeline_menu)
        self.overview.pack(fill="x")
        dv = ttk.Frame(r, padding=(6, 2))
        dv.pack(fill="x")
        self.detail = DetailView(dv, self._moment_dragged)
        self.detail.pack(fill="x")
        ttk.Label(r, text="Drag the coloured edges to change where the clip starts and ends. Drag the middle to "
                          "slide it. Mouse wheel zooms.", style="Muted.TLabel", padding=(8, 0)).pack(anchor="w")

        self._bottom_bar()
        pw = ttk.PanedWindow(r, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=6, pady=4)
        left = ttk.Frame(pw)
        right = ttk.Frame(pw, width=430)
        pw.add(left, weight=3)
        pw.add(right, weight=2)
        self._moment_list(left)
        nb = self.nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)
        self._tab_moment(nb)
        self._tab_weights(nb)
        self._tab_chat(nb)
        if self.dnd:
            try:
                r.drop_target_register(self._DND)
                r.dnd_bind("<<Drop>>", self._drop)
            except Exception:
                pass
        self.tree.bind("<space>", lambda e: self._space(e))

    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Open VOD...", accelerator="Ctrl+O", command=self.open_dialog)
        self.recent_menu = tk.Menu(f, tearoff=0)
        f.add_cascade(label="Recent", menu=self.recent_menu)
        f.add_separator()
        f.add_command(label="Scan this VOD again", command=self.rescan)
        f.add_separator()
        f.add_command(label="Exit", command=self._close)
        m.add_cascade(label="File", menu=f)
        mo = tk.Menu(m, tearoff=0)
        mo.add_command(label="Find moments again (keeps ticked ones)", command=lambda: self.rerank(fresh=True))
        mo.add_command(label="Listen for words in these moments now", command=lambda: self.start_words(force=True))
        mo.add_separator()
        mo.add_command(label="Tick the top 10", command=lambda: self._tick_top(10))
        mo.add_command(label="Untick all", command=self._untick_all)
        m.add_cascade(label="Moments", menu=mo)
        ex = tk.Menu(m, tearoff=0)
        ex.add_command(label="Export ticked clips", command=self.export)
        ex.add_command(label="Copy timestamps of ticked clips", command=self.copy_timestamps)
        ex.add_command(label="Open the clips folder", command=self.open_out)
        m.add_cascade(label="Export", menu=ex)
        v = tk.Menu(m, tearoff=0)
        self.theme_var = tk.StringVar(value=self.settings.get("theme"))
        v.add_radiobutton(label="Classic", variable=self.theme_var, value="classic", command=self._theme)
        v.add_radiobutton(label="Dark", variable=self.theme_var, value="dark", command=self._theme)
        m.add_cascade(label="View", menu=v)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="How to use", command=self._help)
        h.add_command(label="Open the logs folder", command=lambda: self._open(paths.LOG_DIR))
        h.add_command(label=f"About {APP_NAME}", command=lambda: messagebox.showinfo(
            APP_NAME, f"{APP_NAME} {VERSION}\nFinds the clippable moments in long VODs.\n\n"
                      "Sound tagging: YAMNet (Google, Apache 2.0). Speech: Moonshine via sherpa-onnx."))
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)
        self._fill_recent()

    def _moment_list(self, parent):
        hdr = ttk.Frame(parent)
        hdr.pack(fill="x")
        ttk.Label(hdr, text=" Moments ", style="Title.TLabel").pack(side="left")
        self.count_lbl = ttk.Label(hdr, text="", style="Muted.TLabel")
        self.count_lbl.pack(side="left", padx=8)
        ttk.Label(hdr, text="Sort:").pack(side="right")
        self.sort_var = tk.StringVar(value="Best first")
        cb = ttk.Combobox(hdr, textvariable=self.sort_var, values=["Best first", "By time"], width=10, state="readonly")
        cb.pack(side="right", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self._set_sort())
        fr = ttk.Frame(parent)
        fr.pack(fill="both", expand=True, pady=(2, 0))
        cols = ("keep", "rank", "time", "len", "score", "why", "words")
        tv = self.tree = ttk.Treeview(fr, columns=cols, show="headings", selectmode="extended")
        for c, t, w, anc in (("keep", "Keep", 44, "center"), ("rank", "#", 32, "center"), ("time", "Time", 70, "w"),
                             ("len", "Length", 52, "center"), ("score", "Score", 84, "w"),
                             ("why", "Why", 330, "w"), ("words", "Words", 220, "w")):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor=anc, stretch=c in ("why", "words"))
        sb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tv.bind("<<TreeviewSelect>>", self._tree_sel)
        tv.bind("<Button-1>", self._tree_click, add="+")
        tv.bind("<Double-1>", lambda e: self.play())
        tv.bind("<Delete>", lambda e: self.remove_selected())
        tv.bind("<Button-3>", self._tree_menu)
        tv.tag_configure("kept", foreground=theme.current["kept"])

    def _tab_moment(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text=" Moment ")
        self.m_title = ttk.Label(f, text="Pick a moment", style="Head.TLabel")
        self.m_title.pack(anchor="w")
        self.thumbs = ttk.Frame(f)
        self.thumbs.pack(fill="x", pady=6)
        self.thumb_lbls = []
        for cap in ("Start", "Peak", "End"):
            col = ttk.Frame(self.thumbs)
            col.pack(side="left", padx=(0, 4))
            lb = tk.Label(col, width=18, height=6, bg=theme.current["canvas"], relief="sunken", bd=2)
            lb.pack()
            ttk.Label(col, text=cap, style="Muted.TLabel").pack()
            self.thumb_lbls.append(lb)
        b = ttk.Frame(f)
        b.pack(fill="x", pady=2)
        ttk.Button(b, text="Play clip", command=self.play).pack(side="left")
        ttk.Button(b, text="Play from peak", command=lambda: self.play(from_peak=True)).pack(side="left", padx=4)
        self.keep_btn = ttk.Button(b, text="Keep", command=self.toggle_keep)
        self.keep_btn.pack(side="left")
        ttk.Button(b, text="Remove", command=self.remove_selected).pack(side="left", padx=4)
        g = ttk.Frame(f)
        g.pack(fill="x", pady=6)
        self.start_var, self.end_var = tk.StringVar(), tk.StringVar()
        for row, (lbl, var, key) in enumerate((("Start", self.start_var, "start"), ("End", self.end_var, "end"))):
            ttk.Label(g, text=lbl, width=6).grid(row=row, column=0, sticky="w", pady=1)
            e = ttk.Entry(g, textvariable=var, width=12)
            e.grid(row=row, column=1, sticky="w")
            e.bind("<Return>", lambda ev, k=key: self._typed_time(k))
            e.bind("<FocusOut>", lambda ev, k=key: self._typed_time(k))
            for col, d in enumerate((-5, -1, 1, 5)):
                ttk.Button(g, text=f"{d:+d}s", style="Tool.TButton", width=4,
                           command=lambda k=key, dd=d: self._nudge(k, dd)).grid(row=row, column=2 + col, padx=1)
        ttk.Label(f, text="Why it was picked", style="Bold.TLabel").pack(anchor="w", pady=(6, 0))
        self.why_txt = tk.Text(f, height=5, wrap="word", font=theme.FONT)
        theme.style_text(self.why_txt)
        self.why_txt.pack(fill="x")
        ttk.Label(f, text="What's said", style="Bold.TLabel").pack(anchor="w", pady=(6, 0))
        self.words_txt = tk.Text(f, height=5, wrap="word", font=theme.FONT)
        theme.style_text(self.words_txt)
        self.words_txt.pack(fill="both", expand=True)

    def _tab_weights(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text=" What counts ")
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Label(row, text="Looking for:").pack(side="left")
        self.preset_var = tk.StringVar(value=A.PRESET_NAMES.get(self.settings.get("preset"), "Custom"))
        cb = ttk.Combobox(row, textvariable=self.preset_var, state="readonly", width=24,
                          values=list(A.PRESET_NAMES.values()) + ["Custom"])
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._preset())
        ttk.Label(f, text="Changes re-rank instantly. Ticked and edited moments stay put.",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        g = ttk.Frame(f)
        g.pack(fill="x", pady=(4, 2))
        self.wvars = {}
        for i, k in enumerate(WEIGHT_KEYS):
            ttk.Label(g, text=A.LABELS[k]).grid(row=i, column=0, sticky="w", pady=0)
            v = tk.DoubleVar(value=self.weights.get(k, 0))
            s = ttk.Scale(g, from_=0, to=1, variable=v, length=180, command=lambda _v, kk=k: self._weight(kk))
            s.grid(row=i, column=1, sticky="we", padx=6)
            lab = ttk.Label(g, text="", width=4, style="Muted.TLabel")
            lab.grid(row=i, column=2)
            self.wvars[k] = (v, lab)
        g.columnconfigure(1, weight=1)
        self._weight_labels()
        o = ttk.Frame(f)
        o.pack(fill="x", pady=6)
        ttk.Label(o, text="Clip length (s)").pack(side="left")
        self.len_var = tk.IntVar(value=int(self.settings.get("clip_length")))
        sp1 = ttk.Spinbox(o, from_=10, to=180, increment=5, textvariable=self.len_var, width=5, command=self._opts_changed)
        sp1.pack(side="left", padx=(4, 14))
        ttk.Label(o, text="Moments to find").pack(side="left")
        self.count_var = tk.IntVar(value=int(self.settings.get("max_moments")))
        sp2 = ttk.Spinbox(o, from_=5, to=100, increment=5, textvariable=self.count_var, width=5, command=self._opts_changed)
        sp2.pack(side="left", padx=4)
        for w in (sp1, sp2):
            w.bind("<Return>", lambda e: self._opts_changed())
            w.bind("<FocusOut>", lambda e: self._opts_changed())
        self.motion_var = tk.BooleanVar(value=bool(self.settings.get("use_motion")))
        ttk.Checkbutton(f, text="Check the video for big on-screen changes (when scanning)",
                        variable=self.motion_var, command=lambda: self.settings.set("use_motion", self.motion_var.get())
                        ).pack(anchor="w")
        self.speech_var = tk.BooleanVar(value=bool(self.settings.get("use_speech")))
        ttk.Checkbutton(f, text=f"Listen for words in the moments found (first use downloads ~{speech.MODEL_MB} MB)",
                        variable=self.speech_var, command=self._speech_toggled).pack(anchor="w", pady=(4, 0))
        kw = ttk.Frame(f)
        kw.pack(fill="x", pady=4)
        ttk.Label(kw, text="Extra words to listen for (comma separated):").pack(anchor="w")
        self.kw_var = tk.StringVar(value=self.settings.get("keywords"))
        e = ttk.Entry(kw, textvariable=self.kw_var)
        e.pack(fill="x")
        e.bind("<Return>", lambda ev: self._keywords())
        e.bind("<FocusOut>", lambda ev: self._keywords())

    def _tab_chat(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text=" Chat ")
        self.chat_lbl = ttk.Label(f, text="No chat added.", style="Bold.TLabel", wraplength=380)
        self.chat_lbl.pack(anchor="w")
        ttk.Label(f, text="A chat replay makes the picks much better: chat floods with KEKW, Pog or 'clip it' "
                          "right after the good bits.", wraplength=380).pack(anchor="w", pady=(4, 8))
        lf = ttk.LabelFrame(f, text="Twitch VOD", padding=6)
        lf.pack(fill="x")
        ttk.Label(lf, text="VOD link or ID (twitch.tv/videos/...)").pack(anchor="w")
        self.twitch_var = tk.StringVar()
        ttk.Entry(lf, textvariable=self.twitch_var).pack(fill="x", pady=2)
        ttk.Button(lf, text="Download chat", command=self.fetch_chat).pack(anchor="w", pady=2)
        lf2 = ttk.LabelFrame(f, text="From a file", padding=6)
        lf2.pack(fill="x", pady=8)
        ttk.Label(lf2, text="TwitchDownloader chat .json, yt-dlp .live_chat.json (YouTube), or a text file with "
                            "'1:23:45 message' lines.", wraplength=360).pack(anchor="w")
        b = ttk.Frame(lf2)
        b.pack(fill="x", pady=2)
        ttk.Button(b, text="Load chat file...", command=self.load_chat).pack(side="left")
        ttk.Button(b, text="Remove chat", command=self.remove_chat).pack(side="left", padx=6)
        d = ttk.Frame(f)
        d.pack(fill="x", pady=4)
        ttk.Label(d, text="Chat reacts about").pack(side="left")
        self.delay_var = tk.DoubleVar(value=float(self.settings.get("chat_delay")))
        sp = ttk.Spinbox(d, from_=0, to=30, increment=1, textvariable=self.delay_var, width=5, command=self._delay)
        sp.pack(side="left", padx=4)
        sp.bind("<Return>", lambda e: self._delay())
        ttk.Label(d, text="seconds after things happen").pack(side="left")

    def _bottom_bar(self):
        r = self.frame
        bar = ttk.Frame(r, padding=(6, 2, 6, 6))
        bar.pack(side="bottom", fill="x")
        ex = ttk.Frame(bar)
        ex.pack(fill="x")
        ttk.Button(ex, text="Add ticked to my clips", style="Accent.TButton", command=self.export).pack(side="left")
        self.mode_var = tk.StringVar(value="Exact cut" if self.settings.get("export_mode") == "exact" else "Fast cut")
        cb = ttk.Combobox(ex, textvariable=self.mode_var, values=["Exact cut", "Fast cut"], width=10, state="readonly")
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.settings.set(
            "export_mode", "exact" if self.mode_var.get() == "Exact cut" else "fast"))
        ttk.Button(ex, text="Copy timestamps", command=self.copy_timestamps).pack(side="left")
        self.post_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(ex, text="…and post them to the accounts ticked on Post to", variable=self.post_var).pack(
            side="left", padx=(14, 0))
        ttk.Button(ex, text="Open folder", style="Tool.TButton", command=self.open_out).pack(side="right")
        self.out_lbl = ttk.Label(ex, text=str(self._outdir()), style="Muted.TLabel")
        st = ttk.Frame(bar)
        st.pack(fill="x", pady=(4, 0))
        self.prog = ttk.Progressbar(st, length=260, mode="determinate", maximum=1000)
        self.prog.pack(side="left")
        self.status = ttk.Label(st, text="Ready.")
        self.status.pack(side="left", padx=8)
        self.cancel_btn = ttk.Button(st, text="Cancel", command=self._cancel_job, state="disabled")
        self.cancel_btn.pack(side="right")

    # ================================================================== jobs
    def _poll(self):
        try:
            while True:
                kind, *rest = self.q.get_nowait()
                if kind == "prog":
                    f, text = rest
                    self.prog["value"] = int(f * 1000)
                    if text:
                        self.status.configure(text=text)
                elif kind == "call":
                    rest[0]()
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def run_job(self, name, work, done=None, fail=None):
        """work(job, progress) runs in a thread; done(result) / fail(exc) run on the UI thread."""
        if self.job:
            messagebox.showinfo(APP_NAME, f"Wait for '{self.job.name}' to finish first (or cancel it).")
            return False
        job = self.job = Job(name)
        self.cancel_btn.configure(state="normal")
        self.prog["value"] = 0
        self.status.configure(text=name + "...")

        def progress(f, text=""):
            self.q.put(("prog", f, text))

        def body():
            try:
                res = work(job, progress)
            except Cancelled:
                self.q.put(("call", lambda: self._job_end(job, "Cancelled.")))
                return
            except Exception as e:
                log.error("%s failed: %s\n%s", name, e, traceback.format_exc())
                self.q.put(("call", lambda e=e: (self._job_end(job, f"{name} failed."),
                                                 fail(e) if fail else messagebox.showerror(APP_NAME, f"{name} failed:\n\n{e}"))))
                return
            self.q.put(("call", lambda: (self._job_end(job, "Ready."), done(res) if done else None)))

        threading.Thread(target=body, daemon=True).start()
        return True

    def _job_end(self, job, text):
        if self.job is job:
            self.job = None
        self.cancel_btn.configure(state="disabled")
        self.prog["value"] = 0 if text != "Ready." else 1000
        self.status.configure(text=text)

    def _cancel_job(self):
        if self.job:
            self.job.cancel()
            self.status.configure(text="Cancelling...")

    # ================================================================== first run / ffmpeg
    def _first_run(self):
        if ff.available():
            return
        if sys.platform != "win32":
            messagebox.showwarning(APP_NAME, "FFmpeg wasn't found. Install it and restart.")
            return
        if not messagebox.askyesno(APP_NAME, "VOD Scout needs FFmpeg to read videos (about 200 MB download, once).\n\n"
                                             "Download it now?"):
            return

        def work(job, progress):
            ff.download(lambda got, tot: progress(got / tot if tot else 0, f"Downloading FFmpeg... {got >> 20} MB"),
                        cancel=lambda: job.cancelled)

        self.run_job("Downloading FFmpeg", work, done=lambda r: self.status.configure(text="FFmpeg ready."))

    # ================================================================== opening / scanning
    def open_dialog(self):
        p = filedialog.askopenfilename(title="Open a VOD", filetypes=[("Videos", " ".join("*" + x for x in VIDEO_TYPES)),
                                                                       ("All files", "*.*")])
        if p:
            self.open_vod(p)

    def _drop(self, e):
        files = self.root.tk.splitlist(e.data)
        vids = [f for f in files if f.lower().endswith(VIDEO_TYPES)]
        jsons = [f for f in files if f.lower().endswith((".json", ".txt"))]
        if vids:
            self.open_vod(vids[0])
        elif jsons and self.scan:
            self._load_chat_path(jsons[0])

    def open_vod(self, path):
        if not ff.available():
            self.host.download_ffmpeg(then=lambda: self.open_vod(path))
            return
        if self.job:
            messagebox.showinfo(APP_NAME, "Wait for the current job to finish first.")
            return
        path = str(Path(path))
        if not Path(path).exists():
            messagebox.showerror(APP_NAME, "That file doesn't exist any more.")
            return
        self._add_recent(path)
        scan = A.Scan(path)
        if scan.exists():
            try:
                if scan.load():
                    self._show_scan(scan)
                    return
            except Exception as e:
                log.warning("cached scan unreadable: %s", e)
        try:
            info = ff.probe(path)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Couldn't read that video:\n\n{e}")
            return
        track = 0
        if len(info["audio_tracks"]) > 1:
            track = self._ask_track(info["audio_tracks"])
            if track is None:
                return
        self._scan(path, track, info)

    def rescan(self):
        if not self.scan:
            return
        try:
            info = ff.probe(self.scan.path)
        except Exception as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        track = int(self.scan.meta.get("track") or 0)
        if len(info["audio_tracks"]) > 1:
            t = self._ask_track(info["audio_tracks"], track)
            if t is None:
                return
            track = t
        self._scan(self.scan.path, track, info)

    def _scan(self, path, track, info):
        self.title_lbl.configure(text=Path(path).name)
        self.info_lbl.configure(text=f"{hms(info['duration'])} long - scanning")
        use_motion = self.motion_var.get()

        def work(job, progress):
            return A.run_scan(path, track, use_motion, progress, cancel=lambda: job.cancelled)

        self.run_job("Scanning", work, done=self._show_scan)

    def _ask_track(self, tracks, current=0):
        win = tk.Toplevel(self.root)
        win.title("Which audio track?")
        win.transient(self.root)
        win.configure(bg=theme.current["bg"])
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="This VOD has more than one audio track.", style="Bold.TLabel").pack(anchor="w")
        ttk.Label(f, text="Pick the one with everything mixed (usually Track 1), or your mic track if you only "
                          "want reactions.\nExported clips keep this track too.", wraplength=420).pack(anchor="w", pady=6)
        v = tk.IntVar(value=current)
        for i, t in enumerate(tracks):
            ttk.Radiobutton(f, text=t, variable=v, value=i).pack(anchor="w")
        out = {"v": None}
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(10, 0))

        def ok():
            out["v"] = v.get()
            win.destroy()

        ttk.Button(b, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(b, text="Scan", style="Accent.TButton", command=ok).pack(side="right", padx=6)
        win.bind("<Return>", lambda e: ok())
        win.grab_set()
        self.root.wait_window(win)
        return out["v"]

    def _show_scan(self, scan):
        self.scan = scan
        dur = scan.duration
        tr = scan.meta.get("tracks") or []
        extra = f" - audio {tr[int(scan.meta.get('track') or 0)]}" if len(tr) > 1 else ""
        self.title_lbl.configure(text=scan.meta.get("name") or Path(scan.path).name)
        self.info_lbl.configure(text=f"{hms(dur)} long{extra} - scanned {scan.meta.get('scanned', '')}")
        pass
        self._update_chat_label()
        self.sig = A.Signals(scan, float(self.delay_var.get() or 0))
        self.moments = scan.moments or []
        if not self.moments:
            self.rerank(fresh=True)
        else:
            self._refresh()
            self.start_words()

    # ================================================================== ranking
    def _weights_now(self):
        return {k: round(float(v.get()), 3) for k, (v, _) in self.wvars.items()}

    def rerank(self, fresh=False):
        if not self.scan or not self.sig:
            return
        self.weights = self._weights_now()
        keep = [m for m in self.moments if m.get("kept") or m.get("edited")]
        old = {(m["start"], m["end"]): m for m in self.moments}
        try:
            length = int(self.len_var.get())
            count = int(self.count_var.get())
        except (tk.TclError, ValueError):
            length, count = 30, 25
        ms = A.find_moments(self.scan, self.sig, self.weights, length, count, keep)
        for m in ms:
            o = old.get((m["start"], m["end"]))
            if o and o.get("text_done") and not m.get("text_done"):
                m["text"], m["text_done"] = o.get("text", ""), True
            if m in keep:
                user = [r for r in m.get("reasons", []) if r["k"] == "user"]
                m["reasons"] = user + A.reasons_at(self.sig, self.scan, self.weights, m["peak"], m["start"], m["end"])
        A.apply_words(ms, self.weights, self.kw_var.get())
        self.moments = ms
        self._save()
        sel = self.sel if any(m["id"] == self.sel for m in ms) else (ms[0]["id"] if ms else None)
        self.sel = None
        self._refresh(select=sel)
        self.start_words()

    def _schedule_rerank(self):
        if self._rerank_after:
            self.root.after_cancel(self._rerank_after)
        self._rerank_after = self.root.after(450, self._do_rerank)

    def _do_rerank(self):
        self._rerank_after = None
        self.rerank()

    def _preset(self):
        name = self.preset_var.get()
        key = next((k for k, v in A.PRESET_NAMES.items() if v == name), None)
        if not key:
            return
        for k, (v, _) in self.wvars.items():
            v.set(A.PRESETS[key].get(k, 0))
        self._weight_labels()
        self.settings.set("preset", key, save=False)
        self.settings.set("weights", None)
        self._schedule_rerank()

    def _weight(self, k):
        self._weight_labels()
        cur = self._weights_now()
        match = next((pk for pk, pv in A.PRESETS.items() if all(abs(pv.get(x, 0) - cur[x]) < 0.02 for x in cur)), None)
        self.preset_var.set(A.PRESET_NAMES[match] if match else "Custom")
        self.settings.set("weights", cur)
        self._schedule_rerank()

    def _weight_labels(self):
        for k, (v, lab) in self.wvars.items():
            lab.configure(text=f"{float(v.get()):.1f}")

    def _opts_changed(self):
        try:
            self.settings.set("clip_length", int(self.len_var.get()), save=False)
            self.settings.set("max_moments", int(self.count_var.get()))
        except (tk.TclError, ValueError):
            return
        self._schedule_rerank()

    def _keywords(self):
        if self.kw_var.get() != self.settings.get("keywords"):
            self.settings.set("keywords", self.kw_var.get())
            if self.moments:
                A.apply_words(self.moments, self._weights_now(), self.kw_var.get())
                self._save()
                self._refresh(select=self.sel)

    def _delay(self):
        try:
            d = float(self.delay_var.get())
        except (tk.TclError, ValueError):
            return
        self.settings.set("chat_delay", d)
        if self.scan:
            self.sig = A.Signals(self.scan, d)
            self._schedule_rerank()

    # ================================================================== words
    def _speech_toggled(self):
        self.settings.set("use_speech", self.speech_var.get())
        if self.speech_var.get():
            self.start_words()

    def start_words(self, force=False):
        if not self.scan or not self.moments or self.job:
            return
        if not (self.speech_var.get() or force):
            return
        todo = [m for m in self.moments if not m.get("text_done")]
        if not todo:
            return
        if not speech.installed():
            if not messagebox.askyesno(APP_NAME, f"Listening for words needs a speech model (about {speech.MODEL_MB} MB, "
                                                 "downloaded once).\n\nDownload it now?"):
                self.speech_var.set(False)
                self.settings.set("use_speech", False)
                return

            def dl(job, progress):
                speech.download(lambda g, t: progress(g / t if t else 0, f"Downloading speech model... {g >> 20} MB"),
                                cancel=lambda: job.cancelled)

            self.run_job("Downloading the speech model", dl, done=lambda r: self.start_words(force=True))
            return
        path, track = self.scan.path, int(self.scan.meta.get("track") or 0)
        moments = list(self.moments)

        def work(job, progress):
            speech.transcribe_moments(path, moments, track, progress, cancel=lambda: job.cancelled)

        def done(_):
            A.apply_words(self.moments, self._weights_now(), self.kw_var.get())
            self._save()
            self._refresh(select=self.sel)

        self.run_job("Listening for words", work, done=done,
                     fail=lambda e: messagebox.showerror(APP_NAME, f"Couldn't listen for words:\n\n{e}"))

    # ================================================================== list & selection
    def _sorted(self):
        if self.sort_by == "time":
            return sorted(self.moments, key=lambda m: m["start"])
        return sorted(self.moments, key=lambda m: -A.total_score(m))

    def _set_sort(self):
        self.sort_by = "time" if self.sort_var.get() == "By time" else "score"
        self._refresh(select=self.sel)

    def _refresh(self, select=None):
        tv = self.tree
        tv.delete(*tv.get_children())
        ranked = sorted(self.moments, key=lambda m: -A.total_score(m))
        rank = {m["id"]: i for i, m in enumerate(ranked, 1)}
        top = max([A.total_score(m) for m in self.moments] or [1]) or 1
        for m in self._sorted():
            sc = A.total_score(m)
            bars = int(round(sc / top * 5))
            why = "; ".join(r["label"] for r in m.get("reasons", [])[:3]) or "-"
            words = (m.get("text") or "").replace("\n", " ")
            pending = not m.get("text_done") and self.speech_var.get()
            words = (words[:80] + "...") if len(words) > 80 else (words or ("..." if pending else ""))
            tv.insert("", "end", iid=m["id"], tags=("kept",) if m.get("kept") else (),
                      values=("[x]" if m.get("kept") else "[ ]", rank[m["id"]], hms(m["start"]),
                              f"{m['end'] - m['start']:.0f}s", "#" * bars + "." * (5 - bars) + f" {sc:.2f}", why, words))
        kept = sum(1 for m in self.moments if m.get("kept"))
        self.count_lbl.configure(text=f"{len(self.moments)} found, {kept} ticked")
        self.score = self.sig.combined(self._weights_now()) if self.sig else None
        self.overview.set_data(self.sig, self.score, ranked, select)
        if select and tv.exists(select):
            tv.selection_set(select)
            tv.see(select)
        else:
            self._show_moment(None)

    def _tree_sel(self, e=None):
        s = self.tree.selection()
        if s and s[0] != self.sel:
            self._show_moment(s[0])

    def _tree_click(self, e):
        if self.tree.identify_column(e.x) == "#1" and self.tree.identify_region(e.x, e.y) == "cell":
            iid = self.tree.identify_row(e.y)
            if iid:
                m = self._m(iid)
                if m:
                    m["kept"] = not m.get("kept")
                    self._save()
                    self._update_row(m)
                    if iid == self.sel:
                        self._show_moment(iid, force=True)
                return "break"

    def _space(self, e):
        if isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Spinbox)):
            return
        self.toggle_keep()

    def select(self, mid):
        if self.tree.exists(mid):
            self.tree.selection_set(mid)
            self.tree.see(mid)

    def _m(self, mid):
        return next((m for m in self.moments if m["id"] == mid), None)

    def _update_row(self, m):
        if not self.tree.exists(m["id"]):
            return
        vals = list(self.tree.item(m["id"], "values"))
        vals[0] = "[x]" if m.get("kept") else "[ ]"
        vals[2] = hms(m["start"])
        vals[3] = f"{m['end'] - m['start']:.0f}s"
        self.tree.item(m["id"], values=vals, tags=("kept",) if m.get("kept") else ())
        kept = sum(1 for x in self.moments if x.get("kept"))
        self.count_lbl.configure(text=f"{len(self.moments)} found, {kept} ticked")
        self.overview.moments = sorted(self.moments, key=lambda x: -A.total_score(x))
        self.overview.set_selection(self.sel)

    def _show_moment(self, mid, force=False):
        self.sel = mid
        m = self._m(mid) if mid else None
        self.overview.set_selection(mid)
        self.detail.show(self.scan, self.sig, self.score, m)
        for t in (self.why_txt, self.words_txt):
            t.configure(state="normal")
            t.delete("1.0", "end")
        if not m:
            self.m_title.configure(text="Pick a moment")
            self.start_var.set("")
            self.end_var.set("")
            for lb in self.thumb_lbls:
                lb.configure(image="")
            for t in (self.why_txt, self.words_txt):
                t.configure(state="disabled")
            return
        ranked = sorted(self.moments, key=lambda x: -A.total_score(x))
        rank = next((i for i, x in enumerate(ranked, 1) if x["id"] == mid), 0)
        self.m_title.configure(text=f"#{rank}  at {hms(m['peak'])}" + ("   (kept)" if m.get("kept") else ""))
        self.keep_btn.configure(text="Untick" if m.get("kept") else "Keep")
        self.start_var.set(hms(m["start"], ms=True))
        self.end_var.set(hms(m["end"], ms=True))
        lines = [f"- {r['label']}  ({r['v']:.0%})" for r in m.get("reasons", [])] or ["- Nothing stood out much here."]
        if m.get("edited"):
            lines.append("- You edited this one.")
        self.why_txt.insert("1.0", "\n".join(lines))
        if m.get("text_done"):
            self.words_txt.insert("1.0", m.get("text") or "(nothing clear was said)")
        else:
            self.words_txt.insert("1.0", "Tick 'Listen for words' on the What counts tab to see what's said here."
                                  if not self.speech_var.get() else "Listening...")
        for t in (self.why_txt, self.words_txt):
            t.configure(state="disabled")
        self._load_thumbs(m)

    def _load_thumbs(self, m):
        self._thumb_token += 1
        tok = self._thumb_token
        path = self.scan.path
        times = [m["start"] + 0.5, m["peak"], max(m["start"], m["end"] - 0.5)]

        def work():
            imgs = []
            for t in times:
                if tok != self._thumb_token:
                    return
                try:
                    imgs.append(ff.thumbnail(path, t, 256))
                except Exception:
                    imgs.append(None)
            self.q.put(("call", lambda: self._set_thumbs(tok, imgs)))

        threading.Thread(target=work, daemon=True).start()

    def _set_thumbs(self, tok, imgs):
        if tok != self._thumb_token:
            return
        self._thumb_imgs = []
        avail = max(120, (self.thumbs.winfo_width() - 12) // 3)
        for lb, im in zip(self.thumb_lbls, imgs):
            if im is None:
                lb.configure(image="", width=18, height=6)
                continue
            w = min(avail, 256)
            im = im.resize((w, max(1, int(im.height * w / im.width))))
            ph = ImageTk.PhotoImage(im)
            self._thumb_imgs.append(ph)
            lb.configure(image=ph, width=ph.width(), height=ph.height())

    # ================================================================== editing moments
    def _moment_dragged(self, m):
        m["edited"] = True
        m["kept"] = True
        m["text_done"] = False
        m["text"] = ""
        self._save()
        self._update_row(m)
        self._show_moment(m["id"], force=True)

    def _typed_time(self, key):
        m = self._m(self.sel)
        if not m:
            return
        t = parse_time((self.start_var if key == "start" else self.end_var).get())
        if t is None or abs(t - m[key]) < 0.05:
            return
        t = max(0.0, min(self.scan.duration, t))
        if key == "start" and t < m["end"] - 2:
            m["start"] = round(t, 1)
        elif key == "end" and t > m["start"] + 2:
            m["end"] = round(t, 1)
        self._moment_dragged(m)

    def _nudge(self, key, d):
        m = self._m(self.sel)
        if not m:
            return
        t = max(0.0, min(self.scan.duration, m[key] + d))
        if (key == "start" and t < m["end"] - 2) or (key == "end" and t > m["start"] + 2):
            m[key] = round(t, 1)
            self._moment_dragged(m)

    def toggle_keep(self):
        sel = self.tree.selection()
        if not sel:
            return
        ms = [self._m(i) for i in sel if self._m(i)]
        val = not all(m.get("kept") for m in ms)
        for m in ms:
            m["kept"] = val
            self._update_row(m)
        self._save()
        if self.sel:
            self._show_moment(self.sel, force=True)

    def remove_selected(self):
        sel = set(self.tree.selection())
        if not sel:
            return
        self.moments = [m for m in self.moments if m["id"] not in sel]
        self._save()
        self._refresh()

    def _tick_top(self, n):
        for m in sorted(self.moments, key=lambda x: -A.total_score(x))[:n]:
            m["kept"] = True
        self._save()
        self._refresh(select=self.sel)

    def _untick_all(self):
        for m in self.moments:
            m["kept"] = False
        self._save()
        self._refresh(select=self.sel)

    def add_moment_at(self, t):
        if not self.scan:
            return
        L = float(self.len_var.get() or 30)
        start = max(0.0, t - L * 0.6)
        end = min(self.scan.duration, start + L)
        m = {"id": os.urandom(4).hex(), "peak": round(t, 2), "start": round(start, 1), "end": round(end, 1),
             "score": round(float(self.score[min(len(self.score) - 1, int(t / A.BIN))]) if self.score is not None else 0, 4),
             "kept": True, "edited": True,
             "reasons": A.reasons_at(self.sig, self.scan, self._weights_now(), t, start, end)}
        m["reasons"].insert(0, {"k": "user", "v": 1.0, "label": "Added by you", "w": 0})
        self.moments.append(m)
        self._save()
        self._refresh(select=m["id"])

    def _timeline_menu(self, e, t, mid):
        menu = tk.Menu(self.root, tearoff=0)
        if mid:
            self.select(mid)
            menu.add_command(label="Play this moment", command=self.play)
            menu.add_command(label="Keep / untick", command=self.toggle_keep)
            menu.add_command(label="Remove", command=self.remove_selected)
            menu.add_separator()
        menu.add_command(label=f"Add a moment at {hms(t)}", command=lambda: self.add_moment_at(t))
        menu.add_command(label=f"Play from {hms(t)}", command=lambda: self._play_range(t, t + 60))
        menu.tk_popup(e.x_root, e.y_root)

    def _tree_menu(self, e):
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="Play", command=self.play)
        menu.add_command(label="Keep / untick", command=self.toggle_keep)
        menu.add_command(label="Remove", command=self.remove_selected)
        menu.add_separator()
        menu.add_command(label="Export just these", command=lambda: self.export(only=list(self.tree.selection())))
        menu.tk_popup(e.x_root, e.y_root)

    def _save(self):
        if self.scan:
            self.scan.moments = self.moments
            try:
                self.scan.save()
            except Exception as e:
                log.warning("save failed: %s", e)

    # ================================================================== playback
    def play(self, from_peak=False):
        m = self._m(self.sel)
        if not m:
            return
        self._play_range(m["peak"] - 3 if from_peak else m["start"], m["end"])

    def _play_range(self, a, b):
        if not self.scan:
            return
        if self._player and self._player.poll() is None:
            try:
                self._player.kill()
            except OSError:
                pass
        if not ff.find("ffplay"):
            messagebox.showinfo(APP_NAME, "Preview needs ffplay (it comes with the FFmpeg Reel Studio downloads). "
                                          "Opening the video in your normal player instead.")
        self._player = ff.play(self.scan.path, max(0.0, a), b, int(self.scan.meta.get("track") or 0),
                               title=f"{Path(self.scan.path).name} @ {hms(a)}")

    # ================================================================== chat
    def _update_chat_label(self):
        if not self.scan or not self.scan.chat:
            self.chat_lbl.configure(text="No chat added.")
            return
        src = self.scan.state.get("chat_source") or ""
        self.chat_lbl.configure(text=f"{len(self.scan.chat):,} chat messages added{(' (' + src + ')') if src else ''}.")

    def load_chat(self):
        if not self.scan:
            messagebox.showinfo(APP_NAME, "Open a VOD first.")
            return
        p = filedialog.askopenfilename(title="Chat replay", filetypes=[("Chat files", "*.json *.txt"), ("All", "*.*")])
        if p:
            self._load_chat_path(p)

    def _load_chat_path(self, p):
        try:
            msgs = chatmod.load_file(p)
        except Exception as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        self._chat_added(msgs, Path(p).name)

    def _chat_added(self, msgs, source):
        if not msgs:
            messagebox.showinfo(APP_NAME, "That chat replay was empty.")
            return
        last = msgs[-1][0]
        if self.scan.duration and last > self.scan.duration * 1.15:
            if not messagebox.askyesno(APP_NAME, f"That chat runs to {hms(last)} but this VOD is {hms(self.scan.duration)}"
                                                 " long. It might be for a different VOD.\n\nUse it anyway?"):
                return
        self.scan.set_chat(msgs, source)
        self._update_chat_label()
        self.sig = A.Signals(self.scan, float(self.delay_var.get() or 0))
        self.rerank()

    def fetch_chat(self):
        if not self.scan:
            messagebox.showinfo(APP_NAME, "Open a VOD first.")
            return
        link = self.twitch_var.get().strip()
        if not chatmod.twitch_vod_id(link):
            messagebox.showinfo(APP_NAME, "Paste the Twitch VOD link first (twitch.tv/videos/1234567890).")
            return
        dur = self.scan.duration

        def work(job, progress):
            return chatmod.fetch_twitch(link, dur, lambda f: progress(f, f"Downloading chat... {hms(f * dur)}"),
                                        cancel=lambda: job.cancelled)

        def fail(e):
            messagebox.showerror(APP_NAME, f"{e}\n\nIf this keeps happening, download the chat with TwitchDownloader "
                                           "(Chat Download > JSON) and use 'Load chat file...' instead.")

        self.run_job("Downloading Twitch chat", work, done=lambda msgs: self._chat_added(msgs, "Twitch"), fail=fail)

    def remove_chat(self):
        if self.scan and self.scan.chat:
            self.scan.set_chat([], "")
            self._update_chat_label()
            self.sig = A.Signals(self.scan, float(self.delay_var.get() or 0))
            self.rerank()

    # ================================================================== export
    def _outdir(self):
        return Path(self.settings.get("output_dir") or paths.default_output_dir())

    def _choose_out(self):
        d = filedialog.askdirectory(title="Save clips to", initialdir=str(self._outdir()))
        if d:
            self.settings.set("output_dir", d)
            self.out_lbl.configure(text=d)

    def open_out(self):
        d = self._outdir()
        if self.scan:
            sub = d / _safe(Path(self.scan.path).stem)
            if sub.exists():
                d = sub
        d.mkdir(parents=True, exist_ok=True)
        self._open(d)

    def _open(self, p):
        p = Path(p)
        p.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(p))
        else:
            subprocess.Popen(["xdg-open", str(p)])

    def _targets(self, only=None):
        if only:
            return [m for m in self.moments if m["id"] in only]
        kept = [m for m in self.moments if m.get("kept")]
        if kept:
            return kept
        sel = list(self.tree.selection())
        if sel and messagebox.askyesno(APP_NAME, "Nothing is ticked. Export the selected moment(s)?"):
            return [m for m in self.moments if m["id"] in sel]
        if not sel:
            messagebox.showinfo(APP_NAME, "Tick the moments you want (click the Keep box, or press Space), then export.")
        return []

    def export(self, only=None):
        if not self.scan:
            return
        ms = sorted(self._targets(only), key=lambda m: m["start"])
        if not ms:
            return
        out = self._outdir() / _safe(Path(self.scan.path).stem)
        mode = "exact" if self.mode_var.get() == "Exact cut" else "fast"
        path, track = self.scan.path, int(self.scan.meta.get("track") or 0)
        all_audio = bool(self.settings.get("export_all_audio"))

        def work(job, progress):
            out.mkdir(parents=True, exist_ok=True)
            done = []
            total = sum(m["end"] - m["start"] for m in ms) or 1
            acc = 0.0
            for i, m in enumerate(ms, 1):
                tag = next((A.SHORT.get(r["k"], "") for r in m.get("reasons", []) if r["k"] in A.SHORT), "")
                name = f"{_safe(Path(path).stem)[:50]} {hms_file(m['start'])}{(' ' + tag) if tag else ''}.mp4"
                dst = out / name
                progress(acc / total, f"Exporting clip {i} of {len(ms)}...")
                ff.export_clip(path, dst, m["start"], m["end"], mode, track, all_audio, cancel=lambda: job.cancelled)
                acc += m["end"] - m["start"]
                m["exported"] = str(dst)
                done.append(dst)
            return done

        def finished(files):
            self._save()
            key = A.scan_key(path) if Path(path).exists() else Path(path).stem
            posting = bool(self.post_var.get())
            for m, f in zip(ms, files):
                text = (m.get("text") or "").strip()
                title = (" ".join(text.split()[:9]) if text else f"{Path(path).stem[:40]} {hms(m['start'])}")
                item = {"kind": "moment", "key": f"vodscout:{key}:{m.get('id')}", "title": title[:1].upper() + title[1:],
                        "name": Path(path).stem, "views": 0}
                importer.mark_imported(item["key"], {"title": item["title"], "path": str(f)})
                self.host.add_imported(str(f), item, post=posting)
            self.status.configure(text=f"Added {len(files)} clip(s) to Reel Studio"
                                       + (" — they'll be posted once they're ready." if posting else "."))

        self.run_job("Cutting the clips", work, done=finished)

    def copy_timestamps(self):
        ms = [m for m in self.moments if m.get("kept")] or self.moments
        if not ms:
            return
        lines = []
        for m in sorted(ms, key=lambda x: x["start"]):
            why = ", ".join(r["label"] for r in m.get("reasons", [])[:2])
            lines.append(f"{hms(m['start'])} - {hms(m['end'])}  {why}".rstrip())
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(lines))
        self.status.configure(text=f"Copied {len(lines)} timestamps.")

    # ================================================================== misc
    def _add_recent(self, p):
        rec = [x for x in self.settings.get("recent") or [] if x != p]
        rec.insert(0, p)
        self.settings.set("recent", rec[:10])
        self._fill_recent()

    def _fill_recent(self):
        self.recent_menu.delete(0, "end")
        rec = self.settings.get("recent") or []
        if not rec:
            self.recent_menu.add_command(label="(none yet)", state="disabled")
        for p in rec:
            self.recent_menu.add_command(label=p, command=lambda pp=p: self.open_vod(pp))

    def _theme(self):
        theme.sync()
        for t in (self.why_txt, self.words_txt):
            theme.style_text(t)
        for lb in self.thumb_lbls:
            lb.configure(bg=theme.current["canvas"])
        self.tree.tag_configure("kept", foreground=theme.current["kept"])
        self.overview.redraw()
        self.detail.redraw()

    def _help(self):
        p = paths.APP_ROOT.parent / "How to use.txt"
        if p.exists() and sys.platform == "win32":
            os.startfile(str(p))
        else:
            messagebox.showinfo(APP_NAME, "Open a VOD, wait for the scan, then look through the Moments list. "
                                          "Tick the good ones and click Export.")

    def _tk_error(self, exc, val, tb):
        log.error("UI error: %s", "".join(traceback.format_exception(exc, val, tb)))
        messagebox.showerror(APP_NAME, f"Something went wrong:\n\n{val}\n\nDetails are in the log (Help > Open the logs folder).")

    def close(self):
        """Called when Reel Studio closes."""
        if self.job:
            self.job.cancel()
        if self._player and self._player.poll() is None:
            try:
                self._player.kill()
            except OSError:
                pass


def _safe(name):
    s = re.sub(r"[^\w .-]+", " ", name, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip(" .") or "VOD"


