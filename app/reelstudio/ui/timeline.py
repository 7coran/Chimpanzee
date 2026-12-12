"""Editor timeline: the clip's sound wave, every spoken word as a block (coloured by who said it),
the part that's kept (drag the handles to trim), the pauses that get cut, and a playhead you can
click or drag."""
import threading
import tkinter as tk

from .. import edit as edit_mod, ffmpeg_tools, paths
from ..util import fmt_time, log
from . import theme

RULER_H, WAVE_H, WORDS_H = 18, 44, 26
HEIGHT = RULER_H + WAVE_H + WORDS_H + 10
HANDLE_W = 7


def _dim(hex_col, k=0.45, bg=(17, 17, 17)):
    """A solid, darker version of a colour (so white word text stays readable on it)."""
    try:
        h = hex_col.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return "#3a4a60"
    return "#%02x%02x%02x" % tuple(int(c * k + o * (1 - k)) for c, o in zip((r, g, b), bg))


def _peaks(src, duration, n=1600):
    """Loudness per slice of the clip (0..1), from a quick low-rate decode."""
    import subprocess
    import numpy as np
    rate = 4000
    args = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1",
            "-ar", str(rate), "-f", "s16le", "-"]
    res = subprocess.run(args, capture_output=True, timeout=120,
                         creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    a = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if not len(a):
        return []
    per = max(1, int(len(a) / n))
    a = a[: per * (len(a) // per)].reshape(-1, per)
    p = np.sqrt((a ** 2).mean(axis=1))
    top = float(np.percentile(p, 99)) or 1.0
    return [min(1.0, float(x) / top) for x in p]


class Timeline(tk.Canvas):
    def __init__(self, parent, on_seek, on_trim, on_word=None):
        super().__init__(parent, height=HEIGHT, highlightthickness=0, bd=0, cursor="hand2")
        self.on_seek, self.on_trim, self.on_word = on_seek, on_trim, on_word
        self.proj = None
        self.t = 0.0
        self.peaks = []
        self._peaks_for = None
        self.summary = ""
        self.drag = None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Motion>", self._hover)
        self.bind("<Double-1>", self._double)
        self.bind("<Leave>", lambda e: self.delete("hover"))

    # ------------------------------------------------------------------ data
    def set_project(self, p):
        self.proj = p
        if p and self._peaks_for != (p["id"], p["source"]):
            self._peaks_for = (p["id"], p["source"])
            self.peaks = []
            src, dur, key = p["source"], p["info"]["duration"], self._peaks_for

            def work():
                try:
                    pk = _peaks(src, dur)
                except Exception as e:
                    log.warning("waveform failed: %s", e)
                    pk = []
                self.after(0, lambda: self._got_peaks(key, pk))

            threading.Thread(target=work, daemon=True).start()
        self.draw()

    def _got_peaks(self, key, pk):
        if key == self._peaks_for:
            self.peaks = pk
            self.draw()

    def set_time(self, t):
        self.t = t
        self._draw_head()

    # ------------------------------------------------------------------ geometry
    def _dur(self):
        return max(0.1, float(self.proj["info"]["duration"])) if self.proj else 1.0

    def _x(self, t):
        w = max(20, self.winfo_width()) - 2 * HANDLE_W
        return HANDLE_W + w * max(0.0, min(1.0, t / self._dur()))

    def _t(self, x):
        w = max(20, self.winfo_width()) - 2 * HANDLE_W
        return max(0.0, min(self._dur(), (x - HANDLE_W) / w * self._dur()))

    def _trim(self):
        tr = (self.proj.get("trim") or [0, None]) if self.proj else [0, None]
        return float(tr[0] or 0), float(tr[1] or self._dur())

    # ------------------------------------------------------------------ drawing
    def draw(self):
        self.delete("all")
        pal = theme.current
        self.configure(bg=pal.get("canvas", "#111111"))   # always dark, like the video areas
        if not self.proj:
            return
        W = self.winfo_width()
        if W < 60:
            return   # not on screen yet
        dur = self._dur()
        y0 = RULER_H
        wave_mid = y0 + WAVE_H / 2
        muted, text, accent = "#9a9a9a", "#ececec", pal.get("accent", "#4af")
        # ruler
        step = next((s for s in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if W / (dur / s) >= 48), 1200)
        k = 0.0
        while k <= dur + 1e-6:
            x = self._x(k)
            self.create_line(x, RULER_H - 5, x, RULER_H, fill=muted)
            self.create_text(x + 2, 2, text=fmt_time(k), anchor="nw", fill=muted, font=("Segoe UI", 8))
            k += step
        # sound wave
        if self.peaks:
            n = len(self.peaks)
            pts = []
            for px in range(int(HANDLE_W), int(W - HANDLE_W)):
                i = min(n - 1, int(self._t(px) / dur * n))
                a = self.peaks[i] * (WAVE_H / 2 - 2)
                pts.append((px, wave_mid - a, wave_mid + a))
            for px, a, b in pts:
                self.create_line(px, a, px, b + 1, fill="#4f6a8f")
        else:
            self.create_line(HANDLE_W, wave_mid, W - HANDLE_W, wave_mid, fill=muted, dash=(2, 3))
        # what gets cut: outside the trim, and the pauses / dead air the edit removes
        t0, t1 = self._trim()
        segs = edit_mod.segments(self.proj)
        ed = edit_mod.settings_of(self.proj)
        cold = ed.get("cold_open")
        keep = segs[1:] if cold and len(segs) > 1 else segs
        cur = t0
        for s, e in keep + [(t1, t1)]:
            if s - cur > 0.05:
                self.create_rectangle(self._x(cur), y0, self._x(s), y0 + WAVE_H + WORDS_H, fill="#000000",
                                      stipple="gray50", outline="", tags="cut")
            cur = max(cur, e)
        for a, b in ((0, t0), (t1, dur)):
            if b - a > 0.01:
                self.create_rectangle(self._x(a), y0, self._x(b), y0 + WAVE_H + WORDS_H, fill="#000000",
                                      stipple="gray75", outline="")
        if cold:
            cs, ce = (float(v) for v in cold)
            self.create_rectangle(self._x(cs), y0, self._x(ce), y0 + 4, fill="#FF9F1C", outline="")
            self.create_text(self._x(cs) + 2, y0 + 5, text="plays first", anchor="nw", fill="#FF9F1C",
                             font=("Segoe UI", 8))
        # words
        wy = y0 + WAVE_H + 2
        spk = (self.proj.get("transcript") or {}).get("speakers") or {}
        for i, w in enumerate(edit_mod._words(self.proj)):
            x0, x1 = self._x(float(w["s"])), self._x(float(w["e"]))
            if x1 - x0 < 2:
                x1 = x0 + 2
            col = (spk.get(w.get("spk")) or {}).get("color") or accent
            self.create_rectangle(x0, wy, x1 - 1, wy + WORDS_H - 4, fill=_dim(col), outline=col,
                                  tags=("word", f"w{i}"))
            if x1 - x0 > 26:
                self.create_text(x0 + 3, wy + (WORDS_H - 4) / 2, text=str(w.get("w") or w.get("t") or "").strip(), anchor="w", fill=text,
                                 font=("Segoe UI", 8), tags=("word", f"w{i}"))
        # trim handles
        for t, tag in ((t0, "h0"), (t1, "h1")):
            x = self._x(t)
            self.create_rectangle(x - HANDLE_W / 2 - 1, y0, x + HANDLE_W / 2, y0 + WAVE_H + WORDS_H,
                                  fill="#FFD400", outline="", tags=("handle", tag))
            self.create_line(x, y0 + 8, x, y0 + WAVE_H + WORDS_H - 8, fill="#000000", width=1, tags=("handle", tag))
        self.summary = f"Reel {fmt_time(edit_mod.duration(segs))} long"
        self._draw_head()

    def _draw_head(self):
        self.delete("head")
        if not self.proj:
            return
        x = self._x(self.t)
        self.create_line(x, 0, x, HEIGHT, fill="#FF3B5C", width=2, tags="head")
        self.create_polygon(x - 5, 0, x + 5, 0, x, 7, fill="#FF3B5C", outline="", tags="head")

    # ------------------------------------------------------------------ mouse
    def _near_handle(self, x):
        t0, t1 = self._trim()
        for t, which in ((t0, 0), (t1, 1)):
            if abs(self._x(t) - x) <= HANDLE_W + 2:
                return which
        return None

    def _word_at(self, x, y):
        if not self.proj or not (RULER_H + WAVE_H <= y <= HEIGHT):
            return None
        t = self._t(x)
        return next((w for w in edit_mod._words(self.proj) if float(w["s"]) <= t <= float(w["e"])), None)

    def _hover(self, e):
        if not self.proj or self.drag:
            return
        self.configure(cursor="sb_h_double_arrow" if self._near_handle(e.x) is not None else "hand2")
        self.delete("hover")
        x = e.x
        self.create_line(x, RULER_H, x, HEIGHT, fill="#ffffff", dash=(1, 3), tags="hover")
        self.create_text(x + 4, RULER_H + 2, anchor="nw", text=fmt_time(self._t(x), ms=True), fill="#ffffff",
                         font=("Segoe UI", 8), tags="hover")

    def _press(self, e):
        if not self.proj:
            return
        h = self._near_handle(e.x)
        self.drag = ("trim", h) if h is not None else ("seek", None)
        if h is None:
            self.on_seek(self._t(e.x), True)

    def _motion(self, e):
        if not self.drag or not self.proj:
            return
        kind, which = self.drag
        t = self._t(e.x)
        if kind == "seek":
            self.on_seek(t, False)
            return
        t0, t1 = self._trim()
        if which == 0:
            t0 = max(0.0, min(t, t1 - 0.5))
        else:
            t1 = min(self._dur(), max(t, t0 + 0.5))
        self.proj["trim"] = [round(t0, 2), None if t1 >= self._dur() - 0.01 else round(t1, 2)]
        self.on_seek(t0 if which == 0 else t1, False)
        self.draw()

    def _release(self, e):
        if self.drag and self.drag[0] == "trim":
            self.on_trim()
        elif self.drag and self.drag[0] == "seek":
            self.on_seek(self._t(e.x), True)
        self.drag = None

    def _double(self, e):
        w = self._word_at(e.x, e.y)
        if w is not None and self.on_word:
            self.on_word(w)
