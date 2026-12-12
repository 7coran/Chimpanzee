"""Settings tab."""
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from .. import VERSION, ffmpeg_tools, paths
from ..util import open_path


class SettingsTab:
    def __init__(self, parent, app):
        self.app = app
        s = app.settings
        self.frame = ttk.Frame(parent, padding=10)
        f = self.frame
        f.columnconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)
        from .tooltip import tip
        from .theme import NAMES as names

        def box(title, row, col, colspan=1):
            b = ttk.LabelFrame(f, text=f" {title} ")
            b.grid(row=row, column=col, columnspan=colspan, sticky="nsew", padx=(0, 10) if col == 0 else 0,
                   pady=(0, 10))
            b.columnconfigure(1, weight=1)
            return b

        def line(b, r, label):
            ttk.Label(b, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))

        # ---- videos
        v = box("Videos", 0, 0)
        line(v, 0, "Save to")
        of = ttk.Frame(v)
        of.grid(row=0, column=1, sticky="ew")
        self.out = tk.StringVar(value=s.get("output_dir"))
        ttk.Entry(of, textvariable=self.out, state="readonly").pack(side="left", fill="x", expand=True)
        ttk.Button(of, text="Change…", command=self._pick_out).pack(side="left", padx=(6, 0))
        ttk.Button(of, text="Open", command=lambda: (paths.Path(s.get("output_dir")).mkdir(parents=True,
                                                                                           exist_ok=True),
                                                     open_path(s.get("output_dir")))).pack(side="left", padx=4)
        line(v, 1, "Quality")
        qf = ttk.Frame(v)
        qf.grid(row=1, column=1, sticky="w")
        self.q = tk.StringVar(value=s.get("quality"))
        for val, txt in (("high", "High"), ("balanced", "Balanced"), ("small", "Smaller files")):
            ttk.Radiobutton(qf, text=txt, value=val, variable=self.q, style="Toolbutton",
                            command=lambda: s.set("quality", self.q.get())).pack(side="left", padx=(0, 4))
        line(v, 2, "Frame rate")
        ff = ttk.Frame(v)
        ff.grid(row=2, column=1, sticky="w")
        self.fps = tk.StringVar(value=s.get("fps"))
        for val, txt in (("source", "Same as the clip"), ("30", "30"), ("60", "60")):
            ttk.Radiobutton(ff, text=txt, value=val, variable=self.fps, style="Toolbutton",
                            command=lambda: s.set("fps", self.fps.get())).pack(side="left", padx=(0, 4))
        line(v, 3, "Made with")
        ef = ttk.Frame(v)
        ef.grid(row=3, column=1, sticky="w")
        self.enc = tk.StringVar(value=s.get("encoder"))
        for val, txt in (("auto", "Automatic"), ("nvenc", "NVIDIA card"), ("x264", "Processor")):
            ttk.Radiobutton(ef, text=txt, value=val, variable=self.enc, style="Toolbutton",
                            command=lambda: s.set("encoder", self.enc.get())).pack(side="left", padx=(0, 4))
        self.enc_lbl = ttk.Label(v, style="Muted.TLabel")
        self.enc_lbl.grid(row=4, column=1, sticky="w")
        line(v, 5, "At once")
        pf = ttk.Frame(v)
        pf.grid(row=5, column=1, sticky="w")
        self.par = tk.StringVar(value=str(s.get("parallel_renders")))
        for val in ("1", "2", "3"):
            ttk.Radiobutton(pf, text=val, value=val, variable=self.par, style="Toolbutton",
                            command=lambda: s.set("parallel_renders", int(self.par.get()))).pack(side="left",
                                                                                                padx=(0, 4))
        ttk.Label(pf, text="  videos (after a restart; 2 suits most NVIDIA cards)", style="Muted.TLabel").pack(
            side="left")
        self.loud = tk.BooleanVar(value=bool(s.get("loudnorm")))
        ttk.Checkbutton(v, text="Even out the volume (social-media loudness)", variable=self.loud,
                        command=lambda: s.set("loudnorm", self.loud.get())).grid(row=6, column=1, sticky="w",
                                                                                 pady=(4, 0))
        self.srt = tk.BooleanVar(value=bool(s.get("save_srt")))
        ttk.Checkbutton(v, text="Also save a subtitle file (.srt) next to each video", variable=self.srt,
                        command=lambda: s.set("save_srt", self.srt.get())).grid(row=7, column=1, sticky="w")

        # ---- the app
        a = box("Reel Studio", 0, 1)
        line(a, 0, "Look")
        self.theme = tk.StringVar(value=names.get(s.get("theme"), names["system"]))
        cb = ttk.Combobox(a, textvariable=self.theme, values=list(names.values()), state="readonly", width=22)
        cb.grid(row=0, column=1, sticky="w")
        cb.bind("<<ComboboxSelected>>", lambda e: (s.set("theme", next(k for k, v in names.items()
                                                                       if v == self.theme.get())),
                                                    app.retheme()))
        line(a, 1, "Updates")
        uf = ttk.Frame(a)
        uf.grid(row=1, column=1, sticky="w")
        self.upd = tk.BooleanVar(value=bool(s.get("update_check", True)))
        ttk.Checkbutton(uf, text="Tell me when there's a new version", variable=self.upd,
                        command=lambda: s.set("update_check", bool(self.upd.get()))).pack(side="left")
        ttk.Button(uf, text="Check now", command=lambda: app.corner.check(quiet=False)).pack(side="left", padx=6)
        line(a, 2, "Gemini key")
        gf = ttk.Frame(a)
        gf.grid(row=2, column=1, sticky="ew")
        self.gem = tk.StringVar(value=s.api_key("gemini"))
        ge = ttk.Entry(gf, textvariable=self.gem, show="•", width=28)
        ge.pack(side="left")
        ge.bind("<FocusOut>", lambda e: self._save_key("gemini", self.gem.get()))
        lk = ttk.Label(gf, text="get a free one", style="Link.TLabel", cursor="hand2")
        lk.pack(side="left", padx=8)
        lk.bind("<Button-1>", lambda e: open_path("https://aistudio.google.com/apikey"))
        tip(ge, "Optional. Lets ✨ Write them for me (editor) have Google's Gemini write titles and captions. "
                "Free with a Google account - no payment. There's no way to use Gemini without a key.")
        line(a, 3, "Settings")
        bf = ttk.Frame(a)
        bf.grid(row=3, column=1, sticky="w")
        ttk.Button(bf, text="Back up…", command=app.backup_settings).pack(side="left")
        ttk.Button(bf, text="Restore…", command=app.restore_settings).pack(side="left", padx=6)
        ttk.Label(bf, text="kept automatically when you update", style="Muted.TLabel").pack(side="left", padx=4)
        line(a, 4, "FFmpeg")
        fff = ttk.Frame(a)
        fff.grid(row=4, column=1, sticky="ew")
        self.ff_lbl = ttk.Label(fff)
        self.ff_lbl.pack(side="left")
        ttk.Button(fff, text="Update", command=lambda: app.download_ffmpeg(then=self.refresh)).pack(side="right")
        line(a, 5, "Folders")
        b = ttk.Frame(a)
        b.grid(row=5, column=1, sticky="w")
        ttk.Button(b, text="Settings", command=lambda: open_path(paths.CONFIG_DIR)).pack(side="left")
        ttk.Button(b, text="Engines", command=lambda: open_path(paths.LOCAL_DIR)).pack(side="left", padx=6)
        ttk.Button(b, text="Logs", command=lambda: open_path(paths.LOG_DIR)).pack(side="left")
        line(a, 6, "Version")
        ttk.Label(a, text=f"Reel Studio {VERSION}").grid(row=6, column=1, sticky="w")

        # ---- captions
        from .speech_picker import SpeechPicker
        self.picker = SpeechPicker(f, app)
        self.picker.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.chat_tts = tk.BooleanVar(value=bool(s.get("chat_tts", True)))
        c = ttk.Checkbutton(f, text="My stream has TTS: find the chat lines it read out and show them as typed "
                                    "(where they go: Clips → Look)", variable=self.chat_tts,
                            command=lambda: s.set("chat_tts", bool(self.chat_tts.get())))
        c.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        tip(c, "For Twitch clips and stream moments, Reel Studio gets the chat replay and finds the messages a "
               "text-to-speech app read out. Those words are replaced with what the viewer actually typed (TTS "
               "voices often mispronounce things) and shown in a chat card with the viewer's name and colour.")
        self.refresh()

    def _save_key(self, name, val):
        keys = dict(self.app.settings.get("api_keys") or {})
        keys[name] = (val or "").strip()
        self.app.settings.set("api_keys", keys)

    def _pick_out(self):
        d = filedialog.askdirectory(initialdir=self.app.settings.get("output_dir"))
        if d:
            self.app.settings.set("output_dir", d)
            self.out.set(d)

    def refresh(self):
        self.picker.refresh()
        ff, _ = ffmpeg_tools.find_ffmpeg()
        self.ff_lbl.configure(text=ff or "Not installed", style="TLabel" if ff else "Warn.TLabel")
        if ff:
            def work():
                ok = ffmpeg_tools.encoder_works("h264_nvenc")
                self.app.jobs.call(lambda: self.enc_lbl.configure(
                    text="NVIDIA card found - fast" if ok else "No NVIDIA card found - using the processor"))
            threading.Thread(target=work, daemon=True).start()
