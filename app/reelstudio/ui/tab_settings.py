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
        self.frame = ttk.Frame(parent, padding=12)
        f = self.frame
        r = 0

        def row(label):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4)
            r += 1
            return r - 1

        rr = row("I use Reel Studio as")
        roles = {"streamer": "The streamer (Chat TTS + my own clips)", "clipper": "A clipper (I clip someone's streams)"}
        self.role = tk.StringVar(value=roles.get(s.get("role") or "streamer"))
        cb = ttk.Combobox(f, textvariable=self.role, values=list(roles.values()), state="readonly", width=40)
        cb.grid(row=rr, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: (s.set("role", next(k for k, v in roles.items()
                                                                      if v == self.role.get())),
                                                    app._layout_tabs()))

        rr = row("Appearance")
        from .theme import NAMES as names
        self.theme = tk.StringVar(value=names.get(s.get("theme"), names["system"]))
        cb = ttk.Combobox(f, textvariable=self.theme, values=list(names.values()), state="readonly", width=24)
        cb.grid(row=rr, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: (s.set("theme", next(k for k, v in names.items()
                                                                       if v == self.theme.get())),
                                                    app.retheme()))

        rr = row("Save videos to")
        self.out = tk.StringVar(value=s.get("output_dir"))
        ttk.Entry(f, textvariable=self.out, width=60, state="readonly").grid(row=rr, column=1, sticky="w", padx=8)
        ttk.Button(f, text="Change…", command=self._pick_out).grid(row=rr, column=2, sticky="w")
        ttk.Button(f, text="Open", command=lambda: (paths.Path(s.get("output_dir")).mkdir(parents=True, exist_ok=True),
                                                    open_path(s.get("output_dir")))).grid(row=rr, column=3, sticky="w",
                                                                                          padx=4)

        rr = row("Video quality")
        self.q = tk.StringVar(value={"high": "High", "balanced": "Balanced", "small": "Smaller files"}[s.get("quality")])
        cb = ttk.Combobox(f, textvariable=self.q, values=["High", "Balanced", "Smaller files"], state="readonly", width=16)
        cb.grid(row=rr, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("quality", {"High": "high", "Balanced": "balanced"}
                                                         .get(self.q.get(), "small")))

        rr = row("Encoder")
        self.enc = tk.StringVar(value={"auto": "Automatic (NVIDIA if available)", "nvenc": "NVIDIA NVENC",
                                       "x264": "Processor (x264)"}[s.get("encoder")])
        cb = ttk.Combobox(f, textvariable=self.enc, state="readonly", width=32,
                          values=["Automatic (NVIDIA if available)", "NVIDIA NVENC", "Processor (x264)"])
        cb.grid(row=rr, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("encoder", {"NVIDIA NVENC": "nvenc", "Processor (x264)": "x264"}
                                                         .get(self.enc.get(), "auto")))
        self.enc_lbl = ttk.Label(f, style="Muted.TLabel")
        self.enc_lbl.grid(row=rr, column=2, columnspan=2, sticky="w")

        rr = row("Frame rate")
        self.fps = tk.StringVar(value={"source": "Same as the clip (max 60)", "30": "30 fps", "60": "60 fps"}[s.get("fps")])
        cb = ttk.Combobox(f, textvariable=self.fps, state="readonly", width=24,
                          values=["Same as the clip (max 60)", "30 fps", "60 fps"])
        cb.grid(row=rr, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("fps", {"30 fps": "30", "60 fps": "60"}.get(self.fps.get(), "source")))

        rr = row("Renders at once")
        self.par = tk.StringVar(value=str(s.get("parallel_renders")))
        cb = ttk.Combobox(f, textvariable=self.par, values=["1", "2", "3"], state="readonly", width=6)
        cb.grid(row=rr, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: s.set("parallel_renders", int(self.par.get())))
        ttk.Label(f, text="(takes effect after a restart; 2 suits most NVIDIA cards)", style="Muted.TLabel"
                  ).grid(row=rr, column=2, columnspan=2, sticky="w")

        self.loud = tk.BooleanVar(value=bool(s.get("loudnorm")))
        rr = row("")
        ttk.Checkbutton(f, text="Even out the volume (social-media loudness, -14 LUFS)", variable=self.loud,
                        command=lambda: s.set("loudnorm", self.loud.get())).grid(row=rr, column=1, columnspan=3, sticky="w", padx=8)
        self.srt = tk.BooleanVar(value=bool(s.get("save_srt")))
        rr = row("")
        ttk.Checkbutton(f, text="Also save a subtitle file (.srt) next to each video", variable=self.srt,
                        command=lambda: s.set("save_srt", self.srt.get())).grid(row=rr, column=1, columnspan=3, sticky="w", padx=8)

        rr = row("Chat TTS")
        self.chat_tts = tk.BooleanVar(value=bool(s.get("chat_tts", True)))
        c = ttk.Checkbutton(f, text="The stream reads chat out loud: show those lines as chat messages, with the "
                                    "exact text the viewer typed", variable=self.chat_tts,
                            command=lambda: s.set("chat_tts", bool(self.chat_tts.get())))
        c.grid(row=rr, column=1, columnspan=3, sticky="w", padx=8)
        from .tooltip import tip
        tip(c, "For Twitch clips and stream moments, Reel Studio gets the chat replay and finds the messages a "
               "text-to-speech app read out. Those words are replaced with what the viewer actually typed (TTS "
               "voices often mispronounce things) and shown in a chat card with the viewer's name and colour.")
        from .speech_picker import SpeechPicker
        self.picker = SpeechPicker(f, app)
        self.picker.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        r += 1

        ttk.Separator(f).grid(row=r, column=0, columnspan=4, sticky="ew", pady=10)
        r += 1
        rr = row("FFmpeg")
        self.ff_lbl = ttk.Label(f)
        self.ff_lbl.grid(row=rr, column=1, sticky="w", padx=8)
        ttk.Button(f, text="Download / update FFmpeg", command=lambda: app.download_ffmpeg(then=self.refresh)
                   ).grid(row=rr, column=2, columnspan=2, sticky="w")
        rr = row("Folders")
        b = ttk.Frame(f)
        b.grid(row=rr, column=1, columnspan=3, sticky="w", padx=8)
        ttk.Button(b, text="Settings folder", command=lambda: open_path(paths.CONFIG_DIR)).pack(side="left")
        ttk.Button(b, text="Engines and models", command=lambda: open_path(paths.LOCAL_DIR)).pack(side="left", padx=6)
        ttk.Button(b, text="Logs", command=lambda: open_path(paths.LOG_DIR)).pack(side="left")
        rr = row("Version")
        ttk.Label(f, text=f"Reel Studio {VERSION}").grid(row=rr, column=1, sticky="w", padx=8)
        self.refresh()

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
                    text="NVIDIA encoder found — fast renders" if ok else "No NVIDIA encoder found — using the processor"))
            threading.Thread(target=work, daemon=True).start()
