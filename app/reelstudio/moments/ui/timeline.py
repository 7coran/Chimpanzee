"""The whole-VOD overview strip and the zoomed editor for one moment."""
import math
import tkinter as tk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

from ..analysis import BIN, LOUD_STEP
from ..util import hms
from . import theme

LANES = [("laugh", "Laughing"), ("scream", "Shouting"), ("boom", "Boom/guns"), ("loud", "Loud/jump"),
         ("chat", "Chat"), ("motion", "Screen")]
LABEL_W = 78


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _ticks(span, px):
    for step in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200):
        if span / step * 70 <= px:
            return step
    return 14400


def lane_values(sig, key):
    if key == "loud":
        return np.maximum(sig.s["loud"], sig.s["jump"])
    if key == "chat":
        return np.maximum.reduce([sig.s["chat"], sig.s["chat_funny"], sig.s["chat_hype"]])
    return sig.s[key]


class Overview:
    """Heat-strip lanes for the whole VOD plus the combined score, with moment boxes on top."""

    def __init__(self, parent, on_select, on_menu):
        self.on_select, self.on_menu = on_select, on_menu
        self.cv = tk.Canvas(parent, height=168, highlightthickness=0, bd=2, relief="sunken")
        self.sig = None
        self.score = None
        self.moments = []
        self.sel = None
        self.cursor = None
        self._img = None
        self._after = None
        self._geom = (16, 54)
        self.cv.bind("<Configure>", lambda e: self._later())
        self.cv.bind("<Button-1>", self._click)
        self.cv.bind("<Button-3>", self._right)
        self.cv.bind("<Motion>", self._hover)
        self.cv.bind("<Leave>", lambda e: self.cv.delete("hover"))

    def pack(self, **kw):
        self.cv.pack(**kw)

    def set_data(self, sig, score, moments, sel=None):
        self.sig, self.score, self.moments, self.sel = sig, score, moments, sel
        self._later(10)

    def set_selection(self, mid):
        self.sel = mid
        self._draw_moments()

    def _later(self, ms=60):
        if self._after:
            self.cv.after_cancel(self._after)
        self._after = self.cv.after(ms, self.redraw)

    # geometry
    def _w(self):
        return max(100, self.cv.winfo_width() - 4)

    def _x(self, t):
        return LABEL_W + (t / max(1e-6, self.sig.dur)) * (self._w() - LABEL_W - 4)

    def _t(self, x):
        return max(0.0, min(self.sig.dur, (x - LABEL_W) / max(1, self._w() - LABEL_W - 4) * self.sig.dur))

    def redraw(self):
        self._after = None
        c = theme.current
        cv = self.cv
        cv.configure(bg=c["canvas"])
        cv.delete("all")
        W, H = self._w(), max(60, cv.winfo_height() - 4)
        if not self.sig:
            cv.create_text(W // 2, H // 2, text="Open a VOD (File > Open, or drag it onto this window)",
                           fill=c["muted"], font=theme.FONT)
            return
        pw = W - LABEL_W - 4
        top, score_h, lane_h = 16, 54, (H - 16 - 54 - 6) // len(LANES)
        img = Image.new("RGB", (pw, H), _hex(c["canvas"]))
        d = ImageDraw.Draw(img)
        n = self.sig.n
        cols = np.minimum(n - 1, (np.arange(pw + 1) * n / pw).astype(int))

        def colmax(arr):
            out = np.zeros(pw)
            for i in range(pw):
                a, b = cols[i], max(cols[i] + 1, cols[i + 1])
                out[i] = arr[a:b].max()
            return out

        # score area
        bgc, gc = _hex(c["canvas"]), _hex(c["grid"])
        d.rectangle([0, top, pw, top + score_h], fill=_mix(bgc, gc, 0.6))
        sc = colmax(np.clip(self.score / 1.2, 0, 1))
        scol = _hex(c["score"])
        for i, v in enumerate(sc):
            if v > 0.01:
                d.line([(i, top + score_h), (i, top + score_h - v * (score_h - 2))], fill=_mix(bgc, scol, 0.75))
        # lanes
        y = top + score_h + 6
        for key, _ in LANES:
            vals = colmax(lane_values(self.sig, key))
            lc = _hex(theme.LANE[key])
            has = self.sig.has.get(key, True) if key != "loud" else True
            base = _mix(bgc, gc, 0.9 if has else 0.4)
            d.rectangle([0, y, pw, y + lane_h - 2], fill=base)
            if has:
                for i, v in enumerate(vals):
                    if v > 0.05:
                        d.line([(i, y), (i, y + lane_h - 2)], fill=_mix(base, lc, min(1.0, 0.25 + v * 0.75)))
            y += lane_h
        self._img = ImageTk.PhotoImage(img)
        cv.create_image(LABEL_W + 2, 2, image=self._img, anchor="nw")
        # labels
        cv.create_text(6, top + score_h // 2 + 2, text="Score", anchor="w", fill=c["fg"], font=theme.FONT_B)
        y = top + score_h + 6
        for key, label in LANES:
            has = self.sig.has.get(key, True) if key != "loud" else True
            cv.create_text(6, y + lane_h // 2 + 1, text=label, anchor="w",
                           fill=c["fg"] if has else c["disabled"], font=theme.FONT)
            y += lane_h
        # ticks
        step = _ticks(self.sig.dur, pw)
        t = 0
        while t <= self.sig.dur:
            x = self._x(t) + 2
            cv.create_line(x, 2, x, 8, fill=c["muted"])
            cv.create_text(x + 2, 9, text=hms(t), anchor="w", fill=c["muted"], font=(theme.FONT[0], 7))
            t += step
        self._geom = (top, score_h)
        self._draw_moments()

    def _draw_moments(self):
        cv, c = self.cv, theme.current
        cv.delete("mom")
        if not self.sig:
            return
        top, score_h = self._geom
        for rank, m in enumerate(self.moments, 1):
            x0, x1 = self._x(m["start"]) + 2, max(self._x(m["start"]) + 5, self._x(m["end"]) + 2)
            sel = m["id"] == self.sel
            col = c["sel"] if sel else (c["kept"] if m.get("kept") else c["muted"])
            cv.create_rectangle(x0, top + 1, x1, top + score_h, outline=col, width=3 if sel else 1,
                                tags=("mom", f"m:{m['id']}"))
            cv.create_text((x0 + x1) / 2, top + 9, text=str(rank), fill=col, font=(theme.FONT[0], 7, "bold"),
                           tags=("mom", f"m:{m['id']}"))
        if self.cursor is not None:
            x = self._x(self.cursor) + 2
            cv.create_line(x, 2, x, cv.winfo_height(), fill=c["warn"], dash=(3, 2), tags="mom")

    def _hit(self, x):
        best, bd = None, 1e9
        for m in self.moments:
            x0, x1 = self._x(m["start"]) + 2, self._x(m["end"]) + 2
            if x0 - 3 <= x <= x1 + 3:
                dd = abs((x0 + x1) / 2 - x)
                if dd < bd:
                    best, bd = m, dd
        return best

    def _click(self, e):
        if not self.sig or e.x < LABEL_W:
            return
        m = self._hit(e.x)
        if m:
            self.on_select(m["id"])
        else:
            self.cursor = self._t(e.x - 2)
            self._draw_moments()

    def _right(self, e):
        if not self.sig or e.x < LABEL_W:
            return
        m = self._hit(e.x)
        self.on_menu(e, self._t(e.x - 2), m["id"] if m else None)

    def _hover(self, e):
        cv, c = self.cv, theme.current
        cv.delete("hover")
        if not self.sig or e.x < LABEL_W:
            return
        t = self._t(e.x - 2)
        cv.create_line(e.x, 2, e.x, cv.winfo_height(), fill=c["shadow"], tags="hover")
        x = e.x + 6 if e.x < self._w() - 60 else e.x - 6
        cv.create_text(x, 24, text=hms(t), anchor="w" if x > e.x else "e", fill=c["fg"],
                       font=theme.FONT_B, tags="hover")


class DetailView:
    """Zoomed view of one moment. Drag the edges to change the clip; mouse wheel zooms."""

    def __init__(self, parent, on_change):
        self.on_change = on_change
        self.cv = tk.Canvas(parent, height=130, highlightthickness=0, bd=2, relief="sunken", cursor="arrow")
        self.sig = self.scan = self.m = None
        self.score = None
        self.v0 = self.v1 = 0.0
        self.drag = None
        self._img = None
        self.cv.bind("<Configure>", lambda e: self.redraw())
        self.cv.bind("<Button-1>", self._press)
        self.cv.bind("<B1-Motion>", self._move)
        self.cv.bind("<ButtonRelease-1>", self._release)
        self.cv.bind("<Motion>", self._cursor)
        self.cv.bind("<MouseWheel>", self._wheel)
        self.cv.bind("<Button-4>", lambda e: self._zoom(0.8))
        self.cv.bind("<Button-5>", lambda e: self._zoom(1.25))

    def pack(self, **kw):
        self.cv.pack(**kw)

    def show(self, scan, sig, score, m):
        self.scan, self.sig, self.score, self.m = scan, sig, score, m
        if m:
            pad = max(8.0, (m["end"] - m["start"]) * 0.35)
            self.v0, self.v1 = max(0.0, m["start"] - pad), min(sig.dur, m["end"] + pad)
        self.redraw()

    def _w(self):
        return max(50, self.cv.winfo_width() - 4)

    def _x(self, t):
        return 2 + (t - self.v0) / max(1e-6, self.v1 - self.v0) * self._w()

    def _t(self, x):
        return self.v0 + (x - 2) / self._w() * (self.v1 - self.v0)

    def redraw(self):
        c = theme.current
        cv = self.cv
        cv.configure(bg=c["canvas"])
        cv.delete("all")
        W, H = self._w(), max(40, cv.winfo_height() - 4)
        if not self.m:
            cv.create_text(W // 2, H // 2, text="Pick a moment to edit it here", fill=c["muted"], font=theme.FONT)
            return
        img = Image.new("RGB", (W, H), _hex(c["canvas"]))
        d = ImageDraw.Draw(img)
        bgc = _hex(c["canvas"])
        # loudness waveform-ish bars from 0.1 s loudness
        ldb = self.scan.arrays["loud_db"]
        span = self.v1 - self.v0
        wave_top, wave_bot = 18, H - 36
        for x in range(W):
            t0 = self.v0 + x / W * span
            t1 = self.v0 + (x + 1) / W * span
            a, b = int(t0 / LOUD_STEP), max(int(t0 / LOUD_STEP) + 1, int(t1 / LOUD_STEP))
            if a >= len(ldb):
                break
            v = float(ldb[a:b].max())
            h = np.clip((v + 60) / 60, 0, 1) * (wave_bot - wave_top) / 2
            mid = (wave_top + wave_bot) / 2
            d.line([(x, mid - h), (x, mid + h)], fill=_mix(bgc, _hex(c["muted"]), 0.45))
        # lane blobs along the bottom
        y = H - 33
        for key in ("laugh", "scream", "boom", "chat", "motion"):
            vals = (np.maximum.reduce([self.sig.s["chat"], self.sig.s["chat_funny"], self.sig.s["chat_hype"]])
                    if key == "chat" else self.sig.s[key])
            lc = _hex(theme.LANE[key])
            for x in range(W):
                i = int((self.v0 + x / W * span) / BIN)
                if 0 <= i < len(vals) and vals[i] > 0.1:
                    d.point((x, y), fill=_mix(bgc, lc, float(min(1, 0.3 + vals[i]))))
                    d.point((x, y + 1), fill=_mix(bgc, lc, float(min(1, 0.3 + vals[i]))))
            y += 4
        # score line
        pts = []
        for x in range(W):
            i = int((self.v0 + x / W * span) / BIN)
            if 0 <= i < len(self.score):
                pts.append((x, wave_bot - min(1.0, self.score[i] / 1.2) * (wave_bot - wave_top)))
        if len(pts) > 1:
            d.line(pts, fill=_hex(c["score"]), width=2)
        self._img = ImageTk.PhotoImage(img)
        cv.create_image(2, 2, image=self._img, anchor="nw")
        # clip region
        m = self.m
        xs, xe = self._x(m["start"]), self._x(m["end"])
        cv.create_rectangle(2, 2, xs, H + 2, fill=c["shadow"], stipple="gray50", outline="")
        cv.create_rectangle(xe, 2, W + 2, H + 2, fill=c["shadow"], stipple="gray50", outline="")
        col = c["kept"] if m.get("kept") else c["sel"]
        for x, tag in ((xs, "start"), (xe, "end")):
            cv.create_line(x, 2, x, H + 2, fill=col, width=3, tags=tag)
            cv.create_rectangle(x - 5, 2, x + 5, 14, fill=col, outline=col, tags=tag)
        xp = self._x(m["peak"])
        cv.create_line(xp, 14, xp, H + 2, fill=c["warn"], dash=(2, 3))
        cv.create_text(xp + 3, 16, text="peak", anchor="nw", fill=c["warn"], font=(theme.FONT[0], 7))
        # ticks
        step = _ticks(span, W)
        t = math.ceil(self.v0 / step) * step
        while t <= self.v1:
            x = self._x(t)
            cv.create_line(x, H - 6, x, H + 2, fill=c["muted"])
            cv.create_text(x + 2, H - 2, text=hms(t), anchor="sw", fill=c["muted"], font=(theme.FONT[0], 7))
            t += step
        cv.create_text(W - 2, 4, anchor="ne", fill=c["fg"], font=theme.FONT_B,
                       text=f"{hms(m['start'])} - {hms(m['end'])}  ({m['end'] - m['start']:.0f} s)")

    def _which(self, x):
        if not self.m:
            return None
        xs, xe = self._x(self.m["start"]), self._x(self.m["end"])
        if abs(x - xs) <= 7:
            return "start"
        if abs(x - xe) <= 7:
            return "end"
        if xs < x < xe:
            return "move"
        return None

    def _cursor(self, e):
        w = self._which(e.x)
        self.cv.configure(cursor="sb_h_double_arrow" if w in ("start", "end") else ("fleur" if w == "move" else "arrow"))

    def _press(self, e):
        self.drag = self._which(e.x)
        self._grab = (self._t(e.x), self.m["start"], self.m["end"]) if self.m else None

    def _move(self, e):
        if not self.drag or not self.m:
            return
        t = max(0.0, min(self.sig.dur, self._t(e.x)))
        m = self.m
        if self.drag == "start":
            m["start"] = round(min(t, m["end"] - 3), 1)
        elif self.drag == "end":
            m["end"] = round(max(t, m["start"] + 3), 1)
        else:
            t0, s0, e0 = self._grab
            dt = t - t0
            dt = max(-s0, min(self.sig.dur - e0, dt))
            m["start"], m["end"] = round(s0 + dt, 1), round(e0 + dt, 1)
        self.redraw()

    def _release(self, e):
        if self.drag and self.m:
            self.on_change(self.m)
        self.drag = None

    def _wheel(self, e):
        self._zoom(0.8 if e.delta > 0 else 1.25, e.x)

    def _zoom(self, f, x=None):
        if not self.m:
            return
        center = self._t(x) if x is not None else (self.m["start"] + self.m["end"]) / 2
        span = max(6.0, min(self.sig.dur, (self.v1 - self.v0) * f))
        self.v0 = max(0.0, center - span * (center - self.v0) / max(1e-6, self.v1 - self.v0))
        self.v1 = min(self.sig.dur, self.v0 + span)
        self.redraw()
