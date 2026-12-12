"""Voice speed test: how fast each kind of voice is on this PC and how hard it works the hardware."""
import gc
import os
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk

from . import sherpa_voices as sv

LINES = [
    "lol",
    "Clive you absolute legend, that was the best play I've seen all week.",
    "Okay so hear me out: what if we went back to the first map, grabbed the loot, and then tried the boss again "
    "with the shotgun instead, because I think it'd be way easier that way.",
]
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def candidates(app):
    """[(label, entry, how_to_unload)] - one voice of every kind, preferring ones in the viewer list."""
    from . import chat_tts as ct
    pack = list(app.data["pack"].values())

    def first(pred, default):
        return next((dict(e) for e in pack if pred(e["voice"])), {"voice": default})
    out = [("Online (Microsoft)", first(lambda v: ct.voice_kind(v) == "Online (Microsoft)",
                                         "en-US-AvaMultilingualNeural"), None)]
    if app.speaker.hq.installed():   # the high-quality voices: the slow, heavy one
        out.append(("High quality (Chatterbox) - heavy", first(lambda v: v.startswith("hq:"), "hq:chatterbox"),
                    app.speaker.hq.shutdown))
    if ct.KOKORO_INSTALLED:
        out.append(("Kokoro", first(lambda v: v.startswith(ct.KOKORO_PREFIX), "kokoro:af_heart"),
                    lambda: setattr(app.kokoro, "model", None)))
    if ct.PIPER_INSTALLED:
        out.append(("Piper", first(lambda v: v.startswith(ct.PIPER_PREFIX),
                                   "piper:en_GB-northern_english_male-medium"), lambda: app.piper.loaded.clear()))
    for key, info in sv.MODELS.items():
        if key == "pocket":
            custom = app.sherpa.custom_voices()
            vid = sv.CLONE_PREFIX + (custom[0][0] if custom else "bria")
        else:
            vid = f"{sv.SHERPA_PREFIX}{key}:0"
        out.append((f"{info['label']} (new)", first(lambda v, k=key: sv.model_of(v) == k, vid),
                    lambda k=key: app.sherpa.unload(k)))
    win = next((v["id"] for v in app.library if v["id"].startswith(ct.WIN_PREFIX)), None)
    if win:
        out.append(("Windows", {"voice": win}, None))
    return out


class Sampler:
    """Samples this app's CPU and memory, and the NVIDIA GPU, while a voice is being made."""

    def __init__(self):
        try:
            import psutil
            self.proc = psutil.Process()
            self.proc.cpu_percent(None)
        except Exception:
            self.proc = None
        self.cores = os.cpu_count() or 1
        self.smi = shutil.which("nvidia-smi")
        self.cpu, self.gpu, self.vram, self.rss = [], [], [], []
        self.stop = threading.Event()

    def rss_mb(self):
        try:
            return self.proc.memory_info().rss / 1e6
        except Exception:
            return None

    def __enter__(self):
        self.stop.clear()
        self.cpu, self.gpu, self.vram, self.rss = [], [], [], []
        self.t = threading.Thread(target=self.run, daemon=True)
        if self.proc:
            self.proc.cpu_percent(None)
        self.t.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        self.t.join(2)

    def run(self):
        last_gpu = 0
        while not self.stop.wait(0.1):
            if self.proc:
                try:
                    self.cpu.append(self.proc.cpu_percent(None) / self.cores)
                    self.rss.append(self.proc.memory_info().rss / 1e6)
                except Exception:
                    pass
            if self.smi and time.time() - last_gpu > 0.5:
                last_gpu = time.time()
                try:
                    r = subprocess.run([self.smi, "--query-gpu=utilization.gpu,memory.used",
                                        "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                       timeout=3, creationflags=NO_WINDOW)
                    u, m = r.stdout.strip().splitlines()[0].split(",")
                    self.gpu.append(float(u))
                    self.vram.append(float(m))
                except Exception:
                    pass


def audio_seconds(path):
    if path.endswith(".wav"):
        return sv.wav_seconds(path)
    return os.path.getsize(path) * 8 / 48000.0  # online voices are 48 kbit/s mp3


class BenchWindow:
    def __init__(self, app):
        self.app = app
        self.samples = {}
        self.running = False
        win = tk.Toplevel(app.root)
        self.win = win
        win.title("Voice speed test - Chat TTS")
        win.geometry(app.px(1180, 520))
        win.transient(app.root.winfo_toplevel())
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="How each kind of voice runs on this PC", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(f, wraplength=1140, justify="left", foreground="#8a8a8a", text=(
            "Makes a short, a medium and a long chat message with one voice of each kind (yours if they're in the "
            "list) while watching the CPU, memory and graphics card. 'Starts after': how long a typical message "
            "takes before it can be heard. 'CPU making': % of the whole processor while a message is being made. "
            "'CPU while talking': the average cost while chat is being read non-stop. Run it while the game is open to see "
            "the real effect. Voices that aren't downloaded are skipped.")).pack(anchor="w", pady=(2, 8))
        cols = (("kind", "Kind", 130), ("voice", "Voice", 150), ("load", "First load", 75),
                ("latency", "Starts after", 85), ("speed", "Speed", 85), ("cpu", "CPU making", 85),
                ("talk", "CPU while talking", 105),
                ("ram", "Memory", 75), ("gpu", "GPU", 90), ("verdict", "While streaming", 220))
        self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", height=11)
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.play())
        self.tree.tag_configure("good", foreground="#2e9d4f")
        self.tree.tag_configure("ok", foreground="#c58a00")
        self.tree.tag_configure("bad", foreground="#d0453c")
        self.tree.tag_configure("skip", foreground="#8a8a8a")
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(8, 0))
        self.go_btn = ttk.Button(b, text="Run the test", style="Accent.TButton", command=self.start)
        self.go_btn.pack(side="left")
        ttk.Button(b, text="▶ Play selected", command=self.play).pack(side="left", padx=6)
        ttk.Button(b, text="Copy results", command=self.copy).pack(side="left")
        self.status = tk.StringVar(value="")
        ttk.Label(b, textvariable=self.status).pack(side="left", padx=12)
        ttk.Button(b, text="Close", command=win.destroy).pack(side="right")
        for label, entry, _ in candidates(app):
            self.tree.insert("", "end", iid=label, values=(label, app.describe_voice(entry["voice"]).split("  ·")[0],
                                                           "", "", "", "", "", "", "", ""))
        app.dark_title_bar(win)

    def put(self, iid, **vals):
        def do():
            if not self.tree.exists(iid):
                return
            cur = dict(zip(("kind", "voice", "load", "latency", "speed", "cpu", "talk", "ram", "gpu", "verdict"),
                           self.tree.item(iid, "values")))
            tag = vals.pop("tag", None)
            cur.update(vals)
            self.tree.item(iid, values=tuple(cur.values()), tags=(tag,) if tag else ())
        self.app.events.put(("call", do))

    def start(self):
        if self.running:
            return
        self.running = True
        self.go_btn.state(["disabled"])
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        app = self.app
        try:
            for label, entry, unload in candidates(app):
                if not self.win.winfo_exists():
                    return
                self.app.events.put(("call", lambda l=label: self.status.set(f"Testing {l}…")))
                key = app.dl_key(entry["voice"])
                if key and not app.is_ready(key):
                    self.put(label, verdict="not downloaded - skipped", tag="skip")
                    continue
                try:
                    self.test_one(label, dict(entry, rate=0, pitch=0), unload)
                except Exception as e:
                    self.put(label, verdict=f"✗ {str(e)[:60] or e.__class__.__name__}", tag="bad")
            self.app.events.put(("call", lambda: self.status.set("Done. Double-click a row to hear it.")))
        finally:
            self.running = False
            self.app.events.put(("call", lambda: self.win.winfo_exists() and self.go_btn.state(["!disabled"])))

    def test_one(self, label, entry, unload):
        app = self.app
        smp = Sampler()
        if unload:
            unload()
        gc.collect()
        before = smp.rss_mb()
        t0 = time.time()
        p = app.speaker.make_audio(entry, "Hi.")
        load = time.time() - t0
        app.speaker.remove(p)
        after = smp.rss_mb()
        made, took, first = 0.0, 0.0, None
        with smp:
            for i, line in enumerate(LINES):
                t0 = time.time()
                p = app.speaker.make_audio(entry, line)
                dt = time.time() - t0
                if i == 1:
                    first = dt
                    old = self.samples.pop(label, None)
                    if old:
                        app.speaker.remove(old)
                    self.samples[label] = p
                else:
                    pass
                made += audio_seconds(p)
                took += dt
                if i != 1:
                    app.speaker.remove(p)
        online = label.startswith("Online")
        cpu_avg = sum(smp.cpu) / len(smp.cpu) if smp.cpu else None
        cpu_peak = max(smp.cpu) if smp.cpu else None
        ram = (after - before) if (before and after and unload) else None
        speed = made / took if took else 0
        gpu = (f"{max(smp.gpu):.0f}% · {max(smp.vram) / 1000:.1f} GB" if smp.gpu else
               ("no NVIDIA card" if not smp.smi else "—"))
        # The CPU only works while a message is being made: 1/speed of each second of speech.
        load_talk = cpu_avg / speed if (cpu_avg is not None and speed) else None
        # plain verdict: is this one fine to leave running during a stream?
        if online:
            verdict, tag = "✓ almost no load (uses the internet)", "good"
        elif label == "Windows":  # made by Windows itself, outside this app, so its CPU isn't counted here
            verdict, tag = "✓ light (robotic, built into Windows)", "good"
        elif load_talk is None:
            verdict, tag = "", None
        elif first < 1.0 and load_talk < 8:
            verdict, tag = "✓ light - fine while gaming", "good"
        elif first < 2.5 and load_talk < 20:
            verdict, tag = "OK - small hit while it talks", "ok"
        else:
            verdict, tag = "heavy - slow or may cost frames", "bad"
        self.put(label, load=f"{load:.1f} s", latency=f"{first:.2f} s", speed=f"{speed:.1f}× realtime",
                 cpu="—" if cpu_avg is None else f"{cpu_avg:.0f}% / {cpu_peak:.0f}%",
                 talk="—" if load_talk is None else f"{load_talk:.0f}%",
                 ram="—" if ram is None else f"{max(ram, 0):.0f} MB", gpu=gpu, verdict=verdict, tag=tag)

    def play(self):
        sel = self.tree.selection()
        p = self.samples.get(sel[0]) if sel else None
        if p and os.path.exists(p):
            threading.Thread(target=self.app.speaker.play, args=(p,), daemon=True).start()

    def copy(self):
        rows = ["\t".join(self.tree.heading(c, "text") for c in self.tree["columns"])]
        rows += ["\t".join(str(v) for v in self.tree.item(i, "values")) for i in self.tree.get_children()]
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append("\n".join(rows))
        self.status.set("Copied")
