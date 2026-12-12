"""A small video player panel: click the picture (or press the button) to play or pause, click the bar to
jump, scroll on the picture for volume. Used on Home, in the stream reviews and in Compare."""
import os
import tkinter as tk
from tkinter import ttk

from .player import Player


def _mmss(t):
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


class PlayerPanel:
    def __init__(self, parent, app, box=360, title=True, on_end=None, on_empty_click=None, on_time=None):
        self.app = app
        self.on_empty_click, self.on_time_cb = on_empty_click, on_time
        self.box = box
        self.on_end_cb = on_end
        self.frame = ttk.Frame(parent)
        if title:
            self.title = ttk.Label(self.frame, text="", style="Head.TLabel")
            self.title.pack(anchor="w")
            self.sub = ttk.Label(self.frame, text="", style="Muted.TLabel")
            self.sub.pack(anchor="w", pady=(0, 4))
        else:
            self.title = self.sub = None
        bar = ttk.Frame(self.frame)
        bar.pack(side="bottom", fill="x", pady=(6, 0))
        self.stage = tk.Frame(self.frame, bg="#0d0d10", width=box, height=box)
        self.stage.pack(fill="both", expand=True)
        self.stage.pack_propagate(False)
        self.canvas = tk.Canvas(self.stage, bg="#0d0d10", highlightthickness=0, cursor="hand2")
        self.canvas.place(relx=0.5, rely=0.5, anchor="center", width=box, height=box)
        self.player = Player(self.canvas, (box, box), on_time=self._time, on_end=self._ended)
        try:
            self.player.volume = float(app.settings.get("preview_volume") or 0.8)
        except Exception:
            pass
        self.canvas.bind("<Button-1>", lambda e: self.toggle())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.stage.bind("<Button-1>", lambda e: self.toggle())
        self.stage.bind("<Configure>", lambda e: self._fit())
        self.btn = ttk.Button(bar, text="▶", width=3, command=self.toggle)
        self.btn.pack(side="left")
        self.seekbar = tk.Canvas(bar, height=10, highlightthickness=0, bg="#2a2c33", cursor="hand2")
        self.seekbar.pack(side="left", fill="x", expand=True, padx=8)
        self.seekbar.bind("<Button-1>", self._seek_click)
        self.time = ttk.Label(bar, text="0:00 / 0:00", style="Muted.TLabel")
        self.time.pack(side="left")
        self.vol = ttk.Label(bar, text="", style="Muted.TLabel", width=5)
        self.vol.pack(side="left", padx=(8, 0))
        self.aspect = 9 / 16
        self.loaded = None
        self._pos = 0.0
        self.empty("Pick a clip to watch it here")

    # ------------------------------------------------------------------ loading
    def empty(self, text=""):
        self.player.stop()
        self.loaded = None
        self._empty_text = text
        self.aspect = 16 / 9
        self._fit()
        self._draw_empty()

    def _draw_empty(self):
        try:
            if not self.canvas.winfo_exists() or not self.time.winfo_exists():
                return
        except Exception:
            return
        self.canvas.delete("all")
        w, h = self.player.size
        text = getattr(self, "_empty_text", "")
        self.canvas.create_text(w / 2, h / 2, text=text, fill="#888", width=max(60, w - 20),
                                font=("Segoe UI", 10), justify="center")
        self.time.configure(text="")
        self._draw_seek(0)

    def _fit(self):
        """Size the picture to the space it has, keeping its shape."""
        W, H = max(40, self.stage.winfo_width()), max(40, self.stage.winfo_height())
        a = self.aspect
        w, h = (W, int(W / a)) if W / a <= H else (int(H * a), H)
        w, h = max(2, w // 2 * 2), max(2, h // 2 * 2)
        if (w, h) != tuple(self.player.size):
            self.canvas.place_configure(width=w, height=h)
            self.player.size = (w, h)
            if self.loaded and not self.player.playing:
                self._poster()
            elif not self.loaded:
                self._draw_empty()

    def load(self, path, title="", sub="", aspect=None, autoplay=False):
        if not path or not os.path.exists(str(path)):
            self.empty("Nothing to play yet")
            return False
        if self.title is not None:
            self.title.configure(text=title[:80])
            self.sub.configure(text=sub)
        if aspect is None:
            try:
                from .. import ffmpeg_tools
                info = ffmpeg_tools.probe(path)
                aspect = (info.get("width") or 9) / max(1, info.get("height") or 16)
            except Exception:
                aspect = 9 / 16
        self.aspect = aspect
        self._fit()
        if self.loaded == str(path) and not autoplay:
            return True
        try:
            self.player.load(path)
        except Exception as e:
            self.empty(f"Can't play this: {e}")
            return False
        self.loaded = str(path)
        self._pos = 0.0
        self._poster()
        self._time(0.0)
        if autoplay:
            self.play()
        return True

    def load_live(self, live, title="", sub="", aspect=9 / 16, autoplay=True):
        if self.title is not None:
            self.title.configure(text=title[:80])
            self.sub.configure(text=sub)
        self.aspect = aspect
        self._fit()
        self.player.load_live(live)
        self.loaded = "live"
        self._pos = 0.0
        if autoplay:
            self.play()

    def _poster(self):
        self.canvas.delete("all")
        w, h = self.player.size
        self.canvas.create_oval(w / 2 - 26, h / 2 - 26, w / 2 + 26, h / 2 + 26, fill="#000000", outline="#ffffff",
                                width=2, stipple="gray50")
        self.canvas.create_polygon(w / 2 - 8, h / 2 - 13, w / 2 - 8, h / 2 + 13, w / 2 + 14, h / 2,
                                   fill="#ffffff", outline="")
        self.canvas.create_text(w / 2, h / 2 + 44, text="click to play", fill="#cccccc", font=("Segoe UI", 9))

    # ------------------------------------------------------------------ playing
    def play(self):
        if not self.loaded:
            return
        t = self._pos if 0 < self._pos < self.player.duration - 0.3 else 0.0
        self.player.play(t)
        self.btn.configure(text="⏸")

    def pause(self):
        if self.player.playing:
            self._pos = self.player.pause()
        self.btn.configure(text="▶")

    def toggle(self):
        if not self.loaded and self.on_empty_click:
            self.on_empty_click()
            return
        if self.player.playing:
            self.pause()
        else:
            self.play()

    def stop(self):
        self.player.stop()
        self.btn.configure(text="▶")

    def close(self):
        try:
            self.player.close()
        except Exception:
            pass

    def _time(self, t):
        self._pos = t
        d = self.player.duration or 0
        self.time.configure(text=f"{_mmss(t)} / {_mmss(d)}")
        self._draw_seek(t / d if d else 0)
        if self.on_time_cb:
            self.on_time_cb(t)

    def _draw_seek(self, f):
        c = self.seekbar
        c.delete("all")
        W = max(10, c.winfo_width())
        c.create_rectangle(0, 3, W, 7, fill="#3a3d46", outline="")
        c.create_rectangle(0, 3, W * max(0.0, min(1.0, f)), 7, fill="#FFD400", outline="")
        c.create_oval(W * f - 5, 0, W * f + 5, 10, fill="#FFD400", outline="")

    def _seek_click(self, e):
        if not self.loaded or not self.player.duration:
            return
        f = max(0.0, min(1.0, e.x / max(1, self.seekbar.winfo_width())))
        self._pos = f * self.player.duration
        was = self.player.playing
        self.player.play(self._pos) if was else self._time(self._pos)
        if not was:
            self.play()

    def _ended(self):
        self._pos = 0.0
        self.btn.configure(text="▶")
        if self.loaded and self.loaded != "live":
            self._poster()
        if self.on_end_cb:
            self.on_end_cb()

    def _wheel(self, e):
        self.player.set_volume(self.player.volume + (0.05 if e.delta > 0 else -0.05))
        self.vol.configure(text=f"🔊{int(self.player.volume * 100)}%")
        try:
            self.app.settings.set("preview_volume", round(self.player.volume, 2))
        except Exception:
            pass
        return "break"
