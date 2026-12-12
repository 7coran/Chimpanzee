"""Effects on top of the reel: sound effects, stickers (reaction pictures, emotes, your own images/GIFs),
text pops, zoom punches and shakes.

They live on the project as edit["fx"], a list of dicts:
    {"id", "kind": "sfx"|"sticker"|"text"|"zoom"|"shake", "t": source time, "dur", "asset", "x", "y", "size",
     "text", "color", "vol", "amount", "auto": made by Auto effects}
Times are in the original clip's time, so cutting pieces out never moves them (an effect inside a cut-out
part is simply skipped). x, y are the centre on the 1080x1920 reel (0..1); size is the width (0..1).

The starter library is made here, by us: the sounds are synthesised with numpy and the stickers are drawn
with Pillow, so they're free to use anywhere. Users can add their own pictures, GIFs and sounds (the
"mine" folder) and use their channel's 7TV / BTTV / FFZ emotes."""
import hashlib
import json
import math
import random
import shutil
import threading
import time
import urllib.request
import uuid
import wave
import zlib
from pathlib import Path

import numpy as np

from . import paths

ROOT = paths.LOCAL_DIR / "effects"
BUILTIN = ROOT / "builtin"
MINE = ROOT / "mine"
EMOTES = ROOT / "emotes"
VERSION = "3"
SR = 48000
KINDS = ("sfx", "sticker", "text", "zoom", "shake")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
SOUND_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac", ".opus"}
LEVELS = {"off": 0, "subtle": 2, "normal": 4, "lots": 7}      # moments per 30 s of reel

_lock = threading.Lock()


# ============================================================================ sounds (all synthesised)
def _env(n, attack, decay, sr=SR):
    t = np.arange(n) / sr
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-np.maximum(t - attack, 0) / max(decay, 1e-4))


def _shaped_noise(dur, center, width, seed=1):
    """Noise whose frequency band moves over time: center(tt) -> Hz for tt in 0..1."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    hop, win = 512, 2048
    x = rng.standard_normal(n + win)
    out = np.zeros(n + win)
    w = np.hanning(win)
    freqs = np.fft.rfftfreq(win, 1 / SR)
    for i in range(0, n, hop):
        c = center(i / n)
        spec = np.fft.rfft(x[i:i + win] * w)
        spec *= np.exp(-0.5 * ((freqs - c) / (width * max(c, 60) / 1000 + 1)) ** 2)
        out[i:i + win] += np.fft.irfft(spec, win) * w
    out = out[:n]
    return out / (np.abs(out).max() + 1e-9)


def _sweep(f0, f1, dur, shape="sine", curve=1.0):
    n = int(dur * SR)
    tt = np.linspace(0, 1, n, endpoint=False)
    f = f0 + (f1 - f0) * tt ** curve
    ph = 2 * np.pi * np.cumsum(f) / SR
    if shape == "saw":
        return 2 * ((ph / (2 * np.pi)) % 1) - 1
    if shape == "square":
        return np.sign(np.sin(ph))
    return np.sin(ph)


def _lowpass(x, hz):
    a = math.exp(-2 * math.pi * hz / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):      # short sounds only, so a plain loop is fine
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def _verb(x, amount=0.25, size=0.06):
    y = np.concatenate([x, np.zeros(int(SR * 0.6))])
    for k, g in ((1.0, 1), (1.37, 0.8), (1.83, 0.6), (2.41, 0.45)):
        d = int(SR * size * k)
        y[d:] += amount * g * y[:-d] * 0.5
    return y


def _s_whoosh():
    d = 0.7
    n = _shaped_noise(d, lambda u: 300 + 3200 * math.sin(math.pi * u) ** 2, 900)
    e = np.sin(np.pi * np.linspace(0, 1, len(n))) ** 2
    return n * e * 0.9


def _s_boom():
    d = 1.6
    s = _sweep(120, 38, d, curve=0.35)
    s = np.tanh(2.2 * s) * _env(len(s), 0.004, 0.55)
    click = _shaped_noise(0.05, lambda u: 2500, 1500) * np.exp(-np.arange(int(0.05 * SR)) / (SR * 0.008))
    s[:len(click)] += 0.5 * click
    return _verb(s, 0.2, 0.05) * 0.95


def _s_pop():
    s = _sweep(380, 1300, 0.12, curve=0.6) * _env(int(0.12 * SR), 0.002, 0.035)
    return s * 0.8


def _s_ding():
    d = 1.6
    n = int(d * SR)
    t = np.arange(n) / SR
    s = sum(a * np.sin(2 * np.pi * 1318 * r * t) * np.exp(-t / dec)
            for r, a, dec in ((1, 1, 0.7), (2.76, 0.45, 0.3), (5.4, 0.25, 0.12), (8.93, 0.1, 0.06)))
    return s / 1.6 * _env(n, 0.002, 10)


def _s_scratch():
    d = 0.55
    n = int(d * SR)
    t = np.arange(n) / SR
    wob = 900 + 700 * np.sin(2 * np.pi * 7.5 * t) * np.exp(-t * 1.5)
    ph = 2 * np.pi * np.cumsum(wob) / SR
    saw = 2 * ((ph / (2 * np.pi)) % 1) - 1
    noise = _shaped_noise(d, lambda u: 1800 - 1200 * u, 1200, seed=3)
    s = 0.5 * _lowpass(saw, 2500) + 0.6 * noise
    return s * np.minimum(1, t * 80) * np.exp(-np.maximum(t - 0.3, 0) * 10) * 0.9


def _s_riser():
    d = 1.6
    n = int(d * SR)
    u = np.linspace(0, 1, n)
    s = 0.5 * _sweep(180, 1900, d, curve=1.8) + 0.6 * _shaped_noise(d, lambda v: 400 + 5000 * v ** 2, 700, seed=5)
    return s * u ** 2.2 * np.minimum(1, (1 - u) * 60) * 0.9


def _s_glitch():
    rng = random.Random(7)
    parts = []
    for _ in range(14):
        dd = rng.uniform(0.015, 0.05)
        f = rng.choice([180, 330, 660, 1200, 2400, 90])
        sq = _sweep(f, f * rng.uniform(0.6, 1.6), dd, shape="square") * rng.uniform(0.3, 0.8)
        parts.append(sq if rng.random() > 0.25 else np.zeros_like(sq))
    return np.concatenate(parts) * 0.6


def _s_snap():
    a = _shaped_noise(0.04, lambda u: 4000, 3000, seed=9) * np.exp(-np.arange(int(0.04 * SR)) / (SR * 0.006))
    b = _shaped_noise(0.06, lambda u: 2200, 2000, seed=11) * np.exp(-np.arange(int(0.06 * SR)) / (SR * 0.012))
    return np.concatenate([a, np.zeros(int(0.07 * SR)), b]) * 0.9


def _s_horn():
    d = 0.9
    n = int(d * SR)
    t = np.arange(n) / SR
    vib = 1 + 0.004 * np.sin(2 * np.pi * 6 * t)
    s = 0
    for f in (466, 470, 698, 702):
        ph = 2 * np.pi * np.cumsum(np.full(n, f) * vib) / SR
        s = s + (2 * ((ph / (2 * np.pi)) % 1) - 1)
    s = np.tanh(1.5 * _lowpass(s / 4, 3200))
    return s * np.minimum(1, t * 40) * np.minimum(1, (d - t) * 15) * 0.8


def _s_rimshot():
    def tom(f0, f1, dur):
        return _sweep(f0, f1, dur, curve=0.4) * _env(int(dur * SR), 0.002, 0.09)
    gap = np.zeros(int(0.09 * SR))
    cym_n = int(1.1 * SR)
    cym = _shaped_noise(1.1, lambda u: 8000, 4000, seed=13) * _env(cym_n, 0.002, 0.35)
    return np.concatenate([tom(210, 140, 0.16), gap, tom(160, 100, 0.2), gap * 0.5, 0.7 * cym]) * 0.9


def _s_sad():
    notes = [(196.0, 0.42), (185.0, 0.42), (174.6, 0.42), (164.8, 1.3)]
    out = []
    for i, (f, d) in enumerate(notes):
        n = int(d * SR)
        t = np.arange(n) / SR
        vib = 1 + (0.02 * np.sin(2 * np.pi * 5.5 * t) * np.minimum(1, t * 2) if i == 3 else 0)
        ph = 2 * np.pi * np.cumsum(f * vib * (1 - 0.03 * (t / d if i < 3 else 0))) / SR
        saw = 2 * ((ph / (2 * np.pi)) % 1) - 1
        wah = _lowpass(saw, 900) * np.minimum(1, t * 25) * np.minimum(1, (d - t) * 12)
        out.append(np.tanh(2 * wah))
    return np.concatenate(out) * 0.7


def _s_boing():
    d = 0.7
    n = int(d * SR)
    t = np.arange(n) / SR
    f = 260 + 140 * np.sin(2 * np.pi * 11 * t) * np.exp(-t * 5) + 120 * (1 - t / d)
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.003, 0.28)
    return s * 0.9


def _s_tension():
    d = 1.4
    n = int(d * SR)
    t = np.arange(n) / SR
    s = sum(np.sin(2 * np.pi * f * t) for f in (55, 58.3, 110.6))
    s = s / 3 * np.minimum(1, t * 4) * np.minimum(1, (d - t) * 6)
    return np.tanh(2 * s) * 0.8


SOUNDS = {      # id: (label, maker, tags)
    "whoosh": ("Whoosh", _s_whoosh, "transition swipe"),
    "boom": ("Bass boom", _s_boom, "hit impact punchline"),
    "pop": ("Pop", _s_pop, "sticker appear bubble"),
    "ding": ("Ding", _s_ding, "correct idea bell"),
    "scratch": ("Record scratch", _s_scratch, "wait what stop"),
    "riser": ("Riser", _s_riser, "build up tension"),
    "glitch": ("Glitch", _s_glitch, "error broken"),
    "snap": ("Camera snap", _s_snap, "photo click"),
    "horn": ("Party horn", _s_horn, "airhorn win hype"),
    "rimshot": ("Ba-dum-tss", _s_rimshot, "joke drum"),
    "sad": ("Sad trombone", _s_sad, "fail lose"),
    "boing": ("Boing", _s_boing, "spring bounce funny"),
    "tension": ("Uh-oh drone", _s_tension, "suspense dark"),
}


def _write_wav(path, x):
    x = np.asarray(x, np.float64)
    pk = np.abs(x).max() or 1
    x = x / max(pk, 1.0) * 0.98 if pk > 1 else x
    x = np.concatenate([np.linspace(0, 1, 48) * x[:48], x[48:-200], x[-200:] * np.linspace(1, 0, 200)])
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    st = np.repeat(pcm[:, None], 2, axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(st.tobytes())


# ============================================================================ stickers (all drawn here)
S = 512          # sticker size
K = 2            # drawn at 2x, then shrunk (smooth edges)


def _font(size, name="LuckiestGuy-Regular.ttf"):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(str(paths.FONTS_DIR / name), size)
    except OSError:
        return ImageFont.load_default()


def _canvas():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (S * K, S * K), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def _face(d, base=(255, 204, 51), rim=(232, 150, 20)):
    """A round yellow face with a little shading."""
    c, r = S * K // 2, int(S * K * 0.42)
    for i in range(24):           # radial shading, light top-left
        k = i / 23
        col = tuple(int(rim[j] + (base[j] - rim[j]) * k) for j in range(3))
        rr = int(r * (1 - 0.55 * k))
        off = int(r * 0.18 * k)
        d.ellipse([c - rr - off, c - rr - off, c + rr - off, c + rr - off], fill=col)
    return c, r


def _die_cut(im, border=22, shadow=True):
    """White sticker edge + soft shadow, like a real die-cut sticker."""
    from PIL import Image, ImageFilter
    inner = int(S * 0.86)
    art = im.resize((inner, inner), Image.LANCZOS)
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    im.alpha_composite(art, ((S - inner) // 2, (S - inner) // 2 - 6))
    a = im.getchannel("A")
    # round (not square) white edge: blur the shape, then make everything it touches solid
    edge = a.filter(ImageFilter.GaussianBlur(border * 0.55)).point(lambda v: min(255, v * 10))
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    if shadow:
        sh = edge.filter(ImageFilter.GaussianBlur(9)).point(lambda v: int(v * 0.45))
        sl = Image.new("RGBA", im.size, (0, 0, 0, 255))
        sl.putalpha(sh)
        out.alpha_composite(sl, (0, 8))
    white = Image.new("RGBA", im.size, (255, 255, 255, 255))
    white.putalpha(edge)
    out.alpha_composite(white)
    out.alpha_composite(im)
    return out


def _st_laugh():
    im, d = _canvas()
    c, r = _face(d)
    u = S * K / 512
    for sx in (-1, 1):            # happy squeezed eyes ^ ^
        x = c + sx * 80 * u
        d.line([(x - 38 * u, c - 40 * u), (x, c - 75 * u), (x + 38 * u, c - 40 * u)], fill=(90, 50, 10), width=int(16 * u), joint="curve")
    d.chord([c - 120 * u, c - 30 * u, c + 120 * u, c + 150 * u], 0, 180, fill=(110, 30, 30))
    d.chord([c - 70 * u, c + 70 * u, c + 70 * u, c + 150 * u], 180, 360, fill=(240, 90, 100))
    d.rectangle([c - 112 * u, c + 58 * u, c + 112 * u, c + 74 * u], fill=(255, 255, 255))
    for sx in (-1, 1):            # tears flying out
        x = c + sx * 150 * u
        d.ellipse([x - 34 * u, c - 50 * u, x + 34 * u, c + 30 * u], fill=(90, 180, 255))
        d.polygon([(x - 30 * u, c - 30 * u), (x + sx * 50 * u, c - 95 * u), (x + 30 * u, c - 30 * u)], fill=(90, 180, 255))
    return _die_cut(im)


def _st_skull():
    im, d = _canvas()
    u = S * K / 512
    c = S * K // 2
    bone = (245, 242, 232)
    d.ellipse([c - 170 * u, c - 200 * u, c + 170 * u, c + 110 * u], fill=bone)
    d.rounded_rectangle([c - 100 * u, c + 40 * u, c + 100 * u, c + 190 * u], radius=int(30 * u), fill=bone)
    for sx in (-1, 1):
        x = c + sx * 72 * u
        d.ellipse([x - 55 * u, c - 75 * u, x + 55 * u, c + 35 * u], fill=(30, 28, 35))
    d.polygon([(c, c + 45 * u), (c - 25 * u, c + 95 * u), (c + 25 * u, c + 95 * u)], fill=(30, 28, 35))
    for k in range(-2, 3):
        d.line([(c + k * 34 * u, c + 125 * u), (c + k * 34 * u, c + 185 * u)], fill=(170, 165, 150), width=int(7 * u))
    return _die_cut(im)


def _st_shocked():
    im, d = _canvas()
    c, r = _face(d)
    u = S * K / 512
    for sx in (-1, 1):
        x = c + sx * 78 * u
        d.ellipse([x - 48 * u, c - 110 * u, x + 48 * u, c - 2 * u], fill=(255, 255, 255))
        d.ellipse([x - 17 * u, c - 70 * u, x + 17 * u, c - 36 * u], fill=(40, 25, 10))
        d.arc([x - 55 * u, c - 175 * u, x + 55 * u, c - 105 * u], 200, 340, fill=(90, 50, 10), width=int(13 * u))
    d.ellipse([c - 45 * u, c + 45 * u, c + 45 * u, c + 150 * u], fill=(110, 30, 30))
    return _die_cut(im)


def _st_cool():
    im, d = _canvas()
    c, r = _face(d)
    u = S * K / 512
    for sx in (-1, 1):
        x = c + sx * 82 * u
        d.rounded_rectangle([x - 72 * u, c - 80 * u, x + 72 * u, c + 5 * u], radius=int(26 * u), fill=(20, 20, 26))
        d.line([(x - 40 * u, c - 60 * u), (x - 10 * u, c - 60 * u)], fill=(120, 130, 150), width=int(8 * u))
    d.rectangle([c - 20 * u, c - 70 * u, c + 20 * u, c - 52 * u], fill=(20, 20, 26))
    d.arc([c - 70 * u, c + 20 * u, c + 90 * u, c + 120 * u], 15, 150, fill=(90, 50, 10), width=int(14 * u))
    return _die_cut(im)


def _st_cry():
    im, d = _canvas()
    c, r = _face(d, base=(255, 214, 80))
    u = S * K / 512
    for sx in (-1, 1):
        x = c + sx * 78 * u
        d.arc([x - 40 * u, c - 75 * u, x + 40 * u, c - 15 * u], 200, 340, fill=(90, 50, 10), width=int(14 * u))
        d.rounded_rectangle([x - 22 * u, c - 30 * u, x + 22 * u, c + 190 * u], radius=int(20 * u), fill=(90, 180, 255))
    d.arc([c - 70 * u, c + 75 * u, c + 70 * u, c + 175 * u], 200, 340, fill=(90, 50, 10), width=int(14 * u))
    return _die_cut(im)


def _heart_poly(cx, cy, s):
    pts = []
    for i in range(120):
        a = 2 * math.pi * i / 120
        x = 16 * math.sin(a) ** 3
        y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
        pts.append((cx + x * s, cy - y * s))
    return pts


def _st_heart():
    im, d = _canvas()
    u = S * K / 512
    c = S * K // 2
    d.polygon(_heart_poly(c, c + 10 * u, 13 * u), fill=(235, 40, 80))
    d.polygon(_heart_poly(c, c + 2 * u, 10.5 * u), fill=(255, 70, 110))
    d.ellipse([c - 120 * u, c - 110 * u, c - 60 * u, c - 60 * u], fill=(255, 190, 205))
    return _die_cut(im)


def _st_fire():
    im, d = _canvas()
    u = S * K / 512
    c = S * K // 2

    def flame(s, col, dy=0):
        pts = [(c, c - 215 * s * u + dy), (c + 60 * s * u, c - 120 * s * u + dy), (c + 85 * s * u, c - 170 * s * u + dy),
               (c + 150 * s * u, c - 30 * s * u + dy), (c + 140 * s * u, c + 90 * s * u + dy), (c + 60 * s * u, c + 170 * s * u + dy),
               (c - 60 * s * u, c + 170 * s * u + dy), (c - 140 * s * u, c + 90 * s * u + dy), (c - 150 * s * u, c - 20 * s * u + dy),
               (c - 95 * s * u, c - 100 * s * u + dy), (c - 70 * s * u, c - 40 * s * u + dy), (c - 40 * s * u, c - 140 * s * u + dy)]
        d.polygon(pts, fill=col)
        d.ellipse([c - 145 * s * u, c - 20 * s * u + dy, c + 145 * s * u, c + 175 * s * u + dy], fill=col)
    flame(1.0, (240, 70, 20), 20 * u)
    flame(0.72, (255, 150, 20), 60 * u)
    flame(0.42, (255, 225, 90), 105 * u)
    return _die_cut(im)


def _st_eyes():
    im, d = _canvas()
    u = S * K / 512
    c = S * K // 2
    for sx in (-1, 1):
        x = c + sx * 105 * u
        d.ellipse([x - 95 * u, c - 140 * u, x + 95 * u, c + 140 * u], fill=(250, 250, 250), outline=(40, 40, 50), width=int(8 * u))
        d.ellipse([x - 85 * u, c - 50 * u, x - 5 * u, c + 40 * u], fill=(25, 25, 30))
        d.ellipse([x - 62 * u, c - 35 * u, x - 40 * u, c - 13 * u], fill=(255, 255, 255))
    return _die_cut(im)


def _st_hundred():
    from PIL import Image
    im, d = _canvas()
    u = S * K / 512
    f = _font(int(250 * u), "Bangers-Regular.ttf")
    tx = Image.new("RGBA", im.size, (0, 0, 0, 0))
    from PIL import ImageDraw
    td = ImageDraw.Draw(tx)
    td.text((S * K / 2, S * K / 2 - 40 * u), "100", font=f, fill=(230, 30, 40), anchor="mm")
    for k, w in ((0, 22), (1, 16)):
        y = S * K / 2 + (75 + k * 45) * u
        td.line([(90 * u, y), (S * K - 90 * u, y - 18 * u)], fill=(230, 30, 40), width=int(w * u))
    tx = tx.rotate(8, resample=Image.BICUBIC)
    im.alpha_composite(tx)
    return _die_cut(im)


def _badge(text, bg, fg=(255, 255, 255), tilt=-6):
    """A chunky word sticker (W, L, BRUH...)."""
    from PIL import Image, ImageDraw
    big = S * K
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    pad = big * 0.08
    size = int(big * (0.62 if len(text) <= 2 else 0.4))
    while True:       # as big as fits (the sticker gets tilted, so leave room at the corners)
        f = _font(size)
        l, t_, r, b = probe.textbbox((0, 0), text, font=f, anchor="mm", stroke_width=int(big * 0.012))
        w, hh = r - l, b - t_
        if w + 2 * pad <= big * 0.86 or size < 40:
            break
        size = int(size * 0.92)
    bw, bh = w + 2 * pad, hh + 2 * pad
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0, y0 = (big - bw) / 2, (big - bh) / 2
    dark = tuple(int(v * 0.72) for v in bg)
    d.rounded_rectangle([x0, y0 + big * 0.02, x0 + bw, y0 + bh + big * 0.02], radius=int(big * 0.07), fill=dark)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=int(big * 0.07), fill=bg)
    d.text((big / 2, big / 2 + big * 0.01), text, font=f, fill=fg, anchor="mm", stroke_width=int(big * 0.012),
           stroke_fill=dark)
    return _die_cut(im.rotate(tilt, resample=Image.BICUBIC))


STICKERS = {    # id: (label, maker, tags)
    "laugh": ("Crying laughing", _st_laugh, "lol funny lmao kekw"),
    "skull": ("Skull", _st_skull, "dead im dead"),
    "shocked": ("Shocked", _st_shocked, "omg wow surprised"),
    "cool": ("Cool", _st_cool, "sunglasses deal with it"),
    "cry": ("Crying", _st_cry, "sad tears"),
    "heart": ("Heart", _st_heart, "love cute"),
    "fire": ("Fire", _st_fire, "hot lit insane"),
    "eyes": ("Eyes", _st_eyes, "look sus side eye"),
    "hundred": ("100", _st_hundred, "perfect"),
    "w": ("W", lambda: _badge("W", (40, 190, 90)), "win"),
    "l": ("L", lambda: _badge("L", (225, 50, 60)), "lose fail"),
    "bruh": ("BRUH", lambda: _badge("BRUH", (130, 70, 220)), "bruh"),
    "gg": ("GG", lambda: _badge("GG", (30, 140, 240), tilt=5), "good game"),
    "omg": ("OMG", lambda: _badge("OMG", (255, 140, 20)), "wow"),
    "noway": ("NO WAY", lambda: _badge("NO WAY", (240, 60, 150), tilt=4), "what"),
    "huh": ("?!", lambda: _badge("?!", (255, 205, 0), fg=(30, 30, 30)), "what huh confused"),
}


def ensure_builtin():
    """Make the starter sounds and stickers (once - they're kept in the effects folder)."""
    with _lock:
        stamp = BUILTIN / "version.txt"
        if stamp.exists() and stamp.read_text().strip() == VERSION and \
                all((BUILTIN / f"{k}.wav").exists() for k in SOUNDS) and all((BUILTIN / f"{k}.png").exists() for k in STICKERS):
            return
        BUILTIN.mkdir(parents=True, exist_ok=True)
        for k, (_, make, _) in SOUNDS.items():
            _write_wav(BUILTIN / f"{k}.wav", make())
        for k, (_, make, _) in STICKERS.items():
            make().save(BUILTIN / f"{k}.png")
        stamp.write_text(VERSION)


_warmed = False


def warm():
    """Make the starter library in the background (first time only), so it's ready when Effects opens."""
    global _warmed
    if not _warmed:
        _warmed = True
        threading.Thread(target=ensure_builtin, name="fx-library", daemon=True).start()


# ============================================================================ the library
def _mine_items():
    MINE.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(MINE.iterdir(), key=lambda x: x.name.lower()):
        ext = f.suffix.lower()
        if ext in IMAGE_EXT:
            out.append({"asset": "mine:" + f.name, "kind": "sticker", "label": f.stem, "anim": ext in (".gif",)})
        elif ext in SOUND_EXT:
            out.append({"asset": "mine:" + f.name, "kind": "sfx", "label": f.stem})
    return out


def library(channel=None):
    ensure_builtin()
    lib = {"sounds": [{"asset": "builtin:" + k, "kind": "sfx", "label": v[0], "tags": v[2]} for k, v in SOUNDS.items()],
           "stickers": [{"asset": "builtin:" + k, "kind": "sticker", "label": v[0], "tags": v[2]} for k, v in STICKERS.items()],
           "mine": _mine_items(), "folder": str(MINE), "channel": channel or "",
           "emotes": channel_emotes(channel, fetch=False) if channel else []}
    return lib


def add_files(paths_in):
    """Copy the user's own pictures / GIFs / sounds into the library."""
    MINE.mkdir(parents=True, exist_ok=True)
    added = []
    for p in paths_in:
        p = Path(p)
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXT | SOUND_EXT:
            continue
        dest = MINE / p.name
        n = 2
        while dest.exists() and dest.stat().st_size != p.stat().st_size:
            dest = MINE / f"{p.stem} ({n}){p.suffix}"
            n += 1
        if p.suffix.lower() == ".webp":      # FFmpeg can't read animated WebP: keep it as a PNG / GIF
            dest = _webp_to_supported(p, dest)
        elif p.suffix.lower() in SOUND_EXT and p.suffix.lower() != ".wav":    # sounds are kept as plain .wav
            from . import ffmpeg_tools
            dest = dest.with_suffix(".wav")
            res = ffmpeg_tools.run([ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(p),
                                    "-vn", "-ac", "2", "-ar", str(SR), "-t", "20", "-c:a", "pcm_s16le", str(dest)], timeout=60)
            if res.returncode != 0:
                continue
        else:
            shutil.copyfile(p, dest)
        added.append(dest.name)
    return added


def _webp_to_supported(src, dest):
    from PIL import Image
    im = Image.open(src)
    if getattr(im, "is_animated", False):
        out = dest.with_suffix(".gif")
        frames = []
        for i in range(im.n_frames):
            im.seek(i)
            frames.append(im.convert("RGBA"))
        frames[0].save(out, save_all=True, append_images=frames[1:], loop=0, disposal=2,
                       duration=im.info.get("duration", 50))
        return out
    out = dest.with_suffix(".png")
    im.convert("RGBA").save(out)
    return out


def remove_mine(name):
    f = MINE / Path(name).name
    if f.exists():
        f.unlink()
        return True
    return False


# ---------------------------------------------------------------------------- channel emotes (7TV, BTTV, FFZ)
def _http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Chimpanzee/1"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def channel_emotes(channel, fetch=True):
    """[{asset, label, url, anim}] for a Twitch channel's 7TV / BTTV / FFZ emotes (kept for a day)."""
    channel = (channel or "").lower().strip()
    if not channel:
        return []
    cache = EMOTES / f"{channel}.json"
    if cache.exists():
        try:
            j = json.loads(cache.read_text(encoding="utf-8"))
            if not fetch or time.time() - j.get("at", 0) < 86400:
                return j["emotes"]
        except (OSError, ValueError, KeyError):
            pass
    if not fetch:
        return []
    try:
        from .moments import chat as chatmod
        d = chatmod._gql([{"query": 'query{user(login:"%s"){id}}' % channel.replace('"', "")}])
        d = d[0] if isinstance(d, list) else d
        uid = (((d or {}).get("data") or {}).get("user") or {}).get("id")
    except Exception:
        uid = None
    out, seen = [], set()

    def add(provider, eid, name, url, anim):
        if name and name not in seen:
            seen.add(name)
            out.append({"asset": f"emote:{provider}:{eid}:{'gif' if anim else 'png'}", "kind": "sticker",
                        "label": name, "url": url, "anim": bool(anim)})
    if uid:
        try:
            j = _http_json(f"https://7tv.io/v3/users/twitch/{uid}")
            for e in ((j.get("emote_set") or {}).get("emotes") or []):
                anim = bool((e.get("data") or {}).get("animated"))
                add("7tv", e["id"], e["name"], f"https://cdn.7tv.app/emote/{e['id']}/4x.{'gif' if anim else 'png'}", anim)
        except Exception:
            pass
        try:
            j = _http_json(f"https://api.betterttv.net/3/cached/users/twitch/{uid}")
            for e in (j.get("channelEmotes") or []) + (j.get("sharedEmotes") or []):
                anim = e.get("imageType") == "gif" or e.get("animated")
                add("bttv", e["id"], e["code"], f"https://cdn.betterttv.net/emote/{e['id']}/3x.{'gif' if anim else 'png'}", anim)
        except Exception:
            pass
        try:
            j = _http_json(f"https://api.frankerfacez.com/v1/room/id/{uid}")
            for st in (j.get("sets") or {}).values():
                for e in st.get("emoticons") or []:
                    urls = e.get("animated") or e.get("urls") or {}
                    u = urls.get("4") or urls.get("2") or urls.get("1")
                    if u:
                        add("ffz", e["id"], e["name"], u if u.startswith("http") else "https:" + u, bool(e.get("animated")))
        except Exception:
            pass
    EMOTES.mkdir(parents=True, exist_ok=True)
    if out:          # nothing back (offline?): don't remember that, try again next time
        cache.write_text(json.dumps({"at": time.time(), "emotes": out}), encoding="utf-8")
    return out


def _emote_file(asset):
    _, provider, eid, ext = asset.split(":", 3)
    f = EMOTES / "files" / f"{provider}-{eid}.{ext}"
    if f.exists() and f.stat().st_size > 0:
        return f
    url = None
    for c in EMOTES.glob("*.json"):
        try:
            for e in json.loads(c.read_text(encoding="utf-8")).get("emotes", []):
                if e["asset"] == asset:
                    url = e["url"]
                    break
        except (OSError, ValueError):
            continue
        if url:
            break
    if not url:
        return None
    f.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Chimpanzee/1"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read()
    tmp = f.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(f)
    if ext == "gif":     # FFmpeg handles GIFs, but a broken one would stop the render: check it opens
        try:
            from PIL import Image
            Image.open(f).verify()
        except Exception:
            f.unlink(missing_ok=True)
            return None
    return f


def asset_path(asset):
    """The file behind an asset id (None if it's gone)."""
    if not asset:
        return None
    kind, _, name = asset.partition(":")
    if kind == "builtin":
        ensure_builtin()
        stem = Path(name).name
        f = BUILTIN / (stem + (".wav" if stem in SOUNDS else ".png"))
    elif kind == "mine":
        f = MINE / Path(name).name
    elif kind == "emote":
        try:
            f = _emote_file(asset)
        except Exception:
            return None
    else:
        return None
    return f if f and f.exists() else None


def label_of(asset):
    kind, _, name = (asset or "").partition(":")
    if kind == "builtin":
        return (SOUNDS.get(name) or STICKERS.get(name) or (name,))[0]
    if kind == "mine":
        return Path(name).stem
    if kind == "emote":
        for c in EMOTES.glob("*.json"):
            try:
                for e in json.loads(c.read_text(encoding="utf-8")).get("emotes", []):
                    if e["asset"] == asset:
                        return e["label"]
            except (OSError, ValueError):
                continue
        return "emote"
    return name


# ============================================================================ the fx list
def new_id():
    return uuid.uuid4().hex[:8]


def sound_len(path):
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return 1.0


def make(kind, t, asset=None, **kw):
    it = {"id": new_id(), "kind": kind, "t": round(float(t), 3), "auto": False}
    if kind == "sfx":
        it.update(asset=asset or "builtin:pop", vol=0.8)
        f = asset_path(it["asset"])
        it["dur"] = round(min(10.0, sound_len(f)), 2) if f else 0.8
    elif kind == "sticker":
        it.update(dur=1.6, asset=asset or "builtin:laugh", x=0.75, y=0.16, size=0.3)     # clear of the captions
    elif kind == "text":
        it.update(dur=1.4, text="NO WAY", color="#FFD400", x=0.5, y=0.62, size=0.7)
    elif kind == "zoom":
        it.update(dur=1.0, amount=0.14)
    elif kind == "shake":
        it.update(dur=0.5, amount=0.6)
    it.update({k: v for k, v in kw.items() if v is not None})
    return clean(it)


def clean(it):
    """Keep an effect's values sensible (anything the page sends goes through here)."""
    out = {"id": str(it.get("id") or new_id())[:16], "kind": it.get("kind") if it.get("kind") in KINDS else "sticker",
           "t": round(max(0.0, float(it.get("t") or 0)), 3), "auto": bool(it.get("auto"))}
    k = out["kind"]
    out["dur"] = round(min(10.0, max(0.1, float(it.get("dur") or 1.0))), 3)
    if k in ("sfx", "sticker"):
        out["asset"] = str(it.get("asset") or "")[:200]
    if k == "sfx":
        out["vol"] = round(min(2.0, max(0.0, float(it.get("vol", 0.8)))), 2)
    if k in ("sticker", "text"):
        out["x"] = round(min(1.0, max(0.0, float(it.get("x", 0.5)))), 4)
        out["y"] = round(min(1.0, max(0.0, float(it.get("y", 0.3)))), 4)
        out["size"] = round(min(1.0, max(0.05, float(it.get("size", 0.32)))), 4)
    if k == "text":
        out["text"] = str(it.get("text") or "")[:60]
        c = str(it.get("color") or "#FFD400")
        out["color"] = c if len(c) == 7 and c.startswith("#") else "#FFD400"
    if k in ("zoom", "shake"):
        out["amount"] = round(min(1.0, max(0.02, float(it.get("amount", 0.14 if k == "zoom" else 0.6)))), 3)
    return out


def items(project):
    return [clean(x) for x in ((project.get("edit") or {}).get("fx") or []) if isinstance(x, dict)]


def placed(project, segs, shift=0.0):
    """Effects that are in the reel, with their time on the reel's timeline ("at") and their file."""
    from . import edit as edit_mod
    out = []
    total = edit_mod.duration(segs)
    for it in items(project):
        at = edit_mod.to_timeline(it["t"], segs)
        if at is None:
            continue
        x = dict(it, at=round(at + shift, 3), dur=min(it["dur"], max(0.1, total - at)))
        if it["kind"] in ("sfx", "sticker"):
            f = asset_path(it.get("asset"))
            if not f:
                continue
            x["file"] = str(f)
        out.append(x)
    return out


# ============================================================================ Auto effects
SOUND_FOR = {"laugh": ["boom", "rimshot", "boing"], "loud": ["boom", "whoosh", "scratch"], "punch": ["boom", "scratch", "ding"],
             "fail": ["sad", "boing"]}
STICKER_FOR = {"laugh": ["laugh", "skull", "laugh"], "loud": ["shocked", "omg", "fire", "noway"],
               "punch": ["huh", "eyes", "bruh"], "fail": ["l", "cry", "skull"]}
PUNCH_WORDS = {"what", "why", "bro", "bruh", "no", "nah", "wait", "huh", "seriously", "really", "dude", "oh", "omg"}
FAIL_WORDS = {"died", "dead", "lost", "fail", "failed", "noooo", "nooo", "missed", "rip"}


def _moments(project, n):
    """Candidate moments: (source time, kind, score)."""
    from . import edit as edit_mod
    tr = project.get("transcript") or {}
    words = tr.get("words") or []
    cands = []
    for w in words:
        if w.get("type") == "event":
            lab = (w.get("w") or "").strip("() ").lower()
            if lab in ("laughing", "giggling", "chuckles", "snickers"):
                cands.append((float(w["s"]) + 0.15, "laugh", 3.0))
            elif lab in ("screaming", "shouting", "yelling"):
                cands.append((float(w["s"]) + 0.1, "loud", 2.4))
    plain = [w for w in words if w.get("type", "word") == "word"]
    for i, w in enumerate(plain):
        txt = "".join(ch for ch in (w.get("w") or "").lower() if ch.isalnum())
        end_q = (w.get("w") or "").rstrip().endswith(("?", "!"))
        if txt in FAIL_WORDS:
            cands.append((float(w["e"]), "fail", 1.8))
        elif txt in PUNCH_WORDS and end_q:
            cands.append((float(w["e"]), "punch", 1.6))
        elif end_q and (w.get("w") or "").rstrip().endswith("!"):
            cands.append((float(w["e"]), "punch", 1.0))
    for k, t in enumerate(edit_mod.loud_moments(project, n=max(4, n), gap=3.0)):
        cands.append((t, "loud", 2.2 - 0.2 * k))
    return cands


def auto(project, level="normal", seed=None):
    """A tasteful handful of effects on the clip's big moments: laughs, shouts, punchlines. Keeps the
    effects you placed yourself; replaces the ones it made before."""
    from . import edit as edit_mod
    keep = [x for x in items(project) if not x["auto"]]
    per30 = LEVELS.get(level, 4)
    if not per30:
        return keep
    segs = edit_mod.segments(project)
    total = edit_mod.duration(segs)
    n = max(1, round(per30 * total / 30))
    rng = random.Random(seed if seed is not None else zlib.crc32(str(project.get("id", "")).encode()))
    gap = {2: 6.0, 4: 3.5, 7: 2.2}.get(per30, 3.5)
    picked = []
    taken = [x["t"] for x in keep]
    for t, kind, score in sorted(_moments(project, n), key=lambda c: -c[2] - rng.random() * 0.3):
        at = edit_mod.to_timeline(t, segs)
        if at is None or at < 0.6 or at > total - 0.8:
            continue
        if any(abs(t - p) < gap for p, _ in picked) or any(abs(t - p) < 1.2 for p in taken):
            continue
        picked.append((t, kind))
        if len(picked) >= n:
            break
    out = list(keep)
    used_st, used_sd = set(), set()

    def choose(options, used):
        free = [o for o in options if o not in used] or options
        c = rng.choice(free)
        used.add(c)
        return c
    for i, (t, kind) in enumerate(sorted(picked)):
        sd = choose(SOUND_FOR[kind], used_sd)
        out.append(make("sfx", t - (0.05 if sd != "whoosh" else 0.35), "builtin:" + sd, auto=True,
                        vol=0.7 if per30 <= 2 else 0.8))
        visual = rng.random()
        if kind in ("loud", "punch") and (visual < 0.45 or per30 <= 2):
            out.append(make("zoom", t - 0.1, auto=True, dur=1.1, amount=0.12 if per30 <= 2 else 0.16))
            if per30 >= 7 and kind == "loud":
                out.append(make("shake", t, auto=True, dur=0.45, amount=0.5))
        else:
            st = choose(STICKER_FOR[kind], used_st)
            side = 0.27 if i % 2 == 0 else 0.73
            out.append(make("sticker", t, "builtin:" + st, auto=True, dur=1.5, x=side, y=0.12 + 0.08 * rng.random(),
                            size=0.28 if per30 <= 2 else 0.32))
    return sorted(out, key=lambda x: x["t"])


# ============================================================================ rendering helpers
def text_png(it, out_png):
    """A text pop as a picture: chunky letters with a dark outline, slightly tilted."""
    from PIL import Image, ImageDraw
    from .layout import OUT_W
    w = int(OUT_W * it.get("size", 0.7))
    txt = (it.get("text") or "").upper() or " "
    f = _font(200)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    l, t_, r, b = probe.textbbox((0, 0), txt, font=f, anchor="lt", stroke_width=14)
    im = Image.new("RGBA", (r - l + 40, b - t_ + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    col = it.get("color") or "#FFD400"
    d.text((20 - l, 26 - t_), txt, font=f, fill=(0, 0, 0, 150), anchor="lt", stroke_width=14, stroke_fill=(0, 0, 0, 150))
    d.text((20 - l, 20 - t_), txt, font=f, fill=col, anchor="lt", stroke_width=12, stroke_fill=(10, 10, 14))
    im = im.rotate(-4, resample=Image.BICUBIC, expand=True)
    h_ = max(1, int(im.height * w / im.width))
    im.resize((w, h_), Image.LANCZOS).save(out_png)
    return w, h_


def image_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return 512, 512


def hash_key(project):
    return hashlib.md5(json.dumps(items(project), sort_keys=True).encode()).hexdigest()[:8]
