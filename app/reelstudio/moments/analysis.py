"""Scanning a VOD into signals, and turning signals into ranked clip moments.

Scanning (slow, done once per VOD and cached):
  - loudness every 0.1 s
  - YAMNet sound events every 0.48 s: laughing, screaming/shouting, cheering, explosions/gunfire
  - keyframe-only video pass: how much the picture changes
Chat replays are attached afterwards and don't need a rescan.

Ranking (instant, re-run whenever weights or clip length change):
  every signal is turned into a 0..1 "this is unusual for this stream" score per half second,
  combined with the preset's weights, then the best peaks become clip windows.
"""
import hashlib
import json
import math
import os
import time
import uuid
from pathlib import Path

import numpy as np

from . import chat as chatmod
from . import ffmpeg_tools as ff
from . import paths
from .util import Cancelled, log

SCAN_VERSION = 1
BIN = 0.5            # seconds per score bin
LOUD_STEP = 0.1      # seconds per loudness value
SR = 16000

SIGNALS = ["laugh", "scream", "jump", "loud", "boom", "cheer", "motion", "chat", "chat_funny", "chat_hype", "words"]
LABELS = {
    "laugh": "Laughing", "scream": "Screaming / shouting", "jump": "Sudden loud moment", "loud": "Loud",
    "boom": "Explosions / gunfire", "cheer": "Cheering / clapping", "motion": "Big change on screen",
    "chat": "Chat goes busy", "chat_funny": "Chat laughing", "chat_hype": "Chat hyped", "words": "Key words said",
}
SHORT = {"laugh": "Laugh", "scream": "Scream", "jump": "Jump", "loud": "Loud", "boom": "Boom", "cheer": "Cheer",
         "motion": "Screen", "chat": "Chat", "chat_funny": "Chat lol", "chat_hype": "Chat hype", "words": "Words"}
PRESETS = {
    "funny": dict(laugh=1.0, scream=0.6, jump=0.5, loud=0.25, boom=0.15, cheer=0.3, motion=0.1,
                  chat=0.45, chat_funny=1.0, chat_hype=0.3, words=0.6),
    "hype": dict(laugh=0.35, scream=0.85, jump=0.7, loud=0.45, boom=0.8, cheer=0.7, motion=0.55,
                 chat=0.6, chat_funny=0.25, chat_hype=1.0, words=0.5),
    "balanced": dict(laugh=0.8, scream=0.7, jump=0.6, loud=0.4, boom=0.5, cheer=0.5, motion=0.35,
                     chat=0.6, chat_funny=0.7, chat_hype=0.7, words=0.6),
    "loudest": dict(laugh=0.0, scream=0.0, jump=0.4, loud=1.0, boom=0.0, cheer=0.0, motion=0.0,
                    chat=0.0, chat_funny=0.0, chat_hype=0.0, words=0.0),
}
PRESET_NAMES = {"funny": "Funny (comedy reels)", "hype": "Hype / action", "balanced": "Balanced",
                "loudest": "Just the loudest parts"}

STRONG_WORDS = ["clip that", "clip it", "no way", "oh my god", "oh my gosh", "what the", "let's go", "lets go",
                "are you kidding", "i'm dead", "im dead", "i'm crying", "what was that", "did you see that",
                "oh no", "holy", "get out", "you're joking", "no no no", "why would you"]
WEAK_WORDS = ["bro", "dude", "bruh", "insane", "help", "run", "wtf", "fuck", "shit", "jesus", "oh god", "what"]


# --------------------------------------------------------------------------- small numeric helpers
def _rolling(x, win, fn=np.median):
    """Fast approximate rolling statistic: block statistics, then a rolling statistic over blocks."""
    n = len(x)
    if n == 0:
        return x.copy()
    k = 17
    blk = max(1, int(win // k))
    nb = int(math.ceil(n / blk))
    pad = np.concatenate([x, np.repeat(x[-1:], nb * blk - n)])
    bm = fn(pad.reshape(nb, blk), axis=1)
    bp = np.pad(bm, (k // 2, k // 2), mode="edge")
    sw = np.lib.stride_tricks.sliding_window_view(bp, k)
    m = fn(sw, axis=1)
    centers = (np.arange(nb) + 0.5) * blk
    return np.interp(np.arange(n), centers, m)


def _movavg(x, w):
    w = max(1, int(w))
    if w == 1 or len(x) == 0:
        return x.copy()
    c = np.cumsum(np.concatenate([[0.0], x]))
    half = w // 2
    i = np.arange(len(x))
    lo = np.clip(i - half, 0, len(x))
    hi = np.clip(i - half + w, 0, len(x))
    return (c[hi] - c[lo]) / np.maximum(1, hi - lo)


def _movmax(x, w):
    w = max(1, int(w))
    if w == 1 or len(x) == 0:
        return x.copy()
    half = w // 2
    p = np.pad(x, (half, w - 1 - half), mode="edge")
    return np.lib.stride_tricks.sliding_window_view(p, w).max(axis=1)


def _shift(x, bins):
    """Positive bins moves the signal earlier in time."""
    bins = int(round(bins))
    if bins <= 0 or len(x) == 0:
        return x
    return np.concatenate([x[bins:], np.zeros(min(bins, len(x)))])


# --------------------------------------------------------------------------- scan storage
def scan_key(path):
    p = Path(path).resolve()
    st = p.stat()
    return hashlib.sha1(f"{str(p).lower()}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]


class Scan:
    """Raw per-VOD measurements plus the user's moment list. Saved under SCANS_DIR."""

    def __init__(self, path):
        self.path = str(Path(path).resolve())
        self.key = scan_key(path)
        self.meta = {}
        self.arrays = {}
        self.chat = []          # [(t, text)]
        self.moments = []
        self.state = {}         # transcripts, settings used, etc.

    # files
    @property
    def npz(self):
        return paths.SCANS_DIR / f"{self.key}.npz"

    @property
    def jsonf(self):
        return paths.SCANS_DIR / f"{self.key}.json"

    def exists(self):
        return self.npz.exists() and self.jsonf.exists()

    def load(self):
        with np.load(self.npz) as z:
            self.arrays = {k: z[k].astype(np.float32) for k in z.files}
        d = json.loads(self.jsonf.read_text(encoding="utf-8"))
        self.meta = d.get("meta", {})
        self.moments = d.get("moments", [])
        self.state = d.get("state", {})
        cf = paths.SCANS_DIR / f"{self.key}.chat.json"
        if cf.exists():
            self.chat = [tuple(x) for x in json.loads(cf.read_text(encoding="utf-8"))]
        return self.meta.get("version") == SCAN_VERSION

    def save_arrays(self):
        paths.SCANS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = self.npz.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, **{k: v.astype(np.float16) for k, v in self.arrays.items()})
        os.replace(tmp, self.npz)

    def save(self):
        paths.SCANS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = self.jsonf.with_suffix(".tmp")
        tmp.write_text(json.dumps({"meta": self.meta, "moments": self.moments, "state": self.state}, indent=1),
                       encoding="utf-8")
        os.replace(tmp, self.jsonf)

    def set_chat(self, msgs, source=""):
        self.chat = sorted((float(t), str(x)) for t, x in msgs)
        cf = paths.SCANS_DIR / f"{self.key}.chat.json"
        if self.chat:
            cf.write_text(json.dumps(self.chat), encoding="utf-8")
        else:
            cf.unlink(missing_ok=True)
        self.state["chat_source"] = source if self.chat else ""
        self.save()

    @property
    def duration(self):
        return float(self.meta.get("duration") or 0)


# --------------------------------------------------------------------------- scanning
def run_scan(path, track=0, use_motion=True, progress=None, cancel=None):
    """Measures the whole VOD. progress(fraction, text). Returns a saved Scan."""
    from .sound_events import PATCH, PATCH_HOP, Tagger, log_mel

    def prog(f, text):
        if progress:
            progress(max(0.0, min(1.0, f)), text)

    def check():
        if cancel and cancel():
            raise Cancelled()

    info = ff.probe(path)
    dur = info["duration"]
    if not info["audio_tracks"]:
        raise RuntimeError("This video has no audio track.")
    track = min(track, len(info["audio_tracks"]) - 1)
    scan = Scan(path)
    t0 = time.time()
    prog(0, "Loading the sound model...")
    tagger = Tagger()

    reader = ff.AudioReader(path, track, SR)
    step = int(SR * LOUD_STEP)
    chunk = SR * 30
    rms, lcarry = [], np.zeros(0, np.float32)
    mcarry = np.zeros(0, np.float32)
    mel_parts, mel_start, total_frames, next_patch = [], 0, 0, 0
    ev_scores, ev_times = [], []
    decoded = 0.0
    try:
        while True:
            check()
            x = reader.read(chunk)
            if len(x) == 0:
                break
            decoded += len(x) / SR
            # loudness
            lc = np.concatenate([lcarry, x])
            n = len(lc) // step
            if n:
                blk = lc[: n * step].reshape(n, step)
                rms.append(np.sqrt(np.mean(blk * blk, axis=1)))
            lcarry = lc[n * step:]
            # mel frames
            mc = np.concatenate([mcarry, x])
            if len(mc) >= 400:
                nf = 1 + (len(mc) - 400) // 160
                mel_parts.append(log_mel(np.ascontiguousarray(mc[: (nf - 1) * 160 + 400])))
                mcarry = mc[nf * 160:]
                total_frames += nf
            else:
                mcarry = mc
            # patches
            if total_frames - next_patch >= PATCH:
                frames = np.concatenate(mel_parts) if len(mel_parts) > 1 else mel_parts[0]
                starts = np.arange(next_patch, total_frames - PATCH + 1, PATCH_HOP)
                local = starts - mel_start
                batch = np.stack([frames[i:i + PATCH] for i in local])
                ev_scores.append(tagger.patch_scores(batch))
                ev_times.append((starts + PATCH / 2) * 160 / SR)
                next_patch = int(starts[-1] + PATCH_HOP)
                keep_from = next_patch - mel_start
                mel_parts = [frames[keep_from:]]
                mel_start = next_patch
            frac = decoded / dur if dur else 0
            el = time.time() - t0
            eta = (el / frac - el) if frac > 0.02 else None
            span = 0.8 if (use_motion and info["has_video"]) else 0.97
            prog(frac * span, f"Listening... {int(decoded // 60)} of {int(dur // 60)} min"
                 + (f"  (about {int(eta // 60) + 1} min left)" if eta else ""))
    finally:
        reader.close()
    if not rms:
        raise RuntimeError("Couldn't read any audio. " + " ".join(reader.err[-2:]))
    if decoded > 0 and dur <= 0:
        dur = decoded
    rms = np.concatenate(rms)
    loud_db = 20 * np.log10(rms + 1e-5)
    ev = np.concatenate(ev_scores) if ev_scores else np.zeros((0, len(tagger.groups)))
    ev_t = np.concatenate(ev_times) if ev_times else np.zeros(0)
    arrays = {"loud_db": loud_db.astype(np.float32), "ev_t": ev_t.astype(np.float32)}
    for i, g in enumerate(tagger.group_order):
        arrays["ev_" + g] = ev[:, i].astype(np.float32) if len(ev) else np.zeros(0, np.float32)

    if use_motion and info["has_video"]:
        prog(0.8, "Watching keyframes for big changes on screen...")
        kt, frames = ff.keyframes(path, cancel=cancel, duration=dur,
                                  progress=lambda f: prog(0.8 + 0.17 * f, "Watching keyframes for big changes on screen..."))
        if len(kt) >= 3:
            fr = frames.astype(np.float32)
            diff = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2)) / 255.0
            bright = fr.mean(axis=(1, 2)) / 255.0
            flash = np.abs(np.diff(bright))
            arrays["kf_t"] = kt[1:].astype(np.float32)
            arrays["kf_diff"] = diff.astype(np.float32)
            arrays["kf_flash"] = flash.astype(np.float32)
            gaps = np.diff(kt)
            scan.meta["keyframe_gap"] = float(np.median(gaps)) if len(gaps) else 0.0

    scan.arrays = arrays
    scan.meta.update({"version": SCAN_VERSION, "duration": dur, "track": track, "tracks": info["audio_tracks"],
                      "width": info["width"], "height": info["height"], "fps": info["fps"],
                      "scanned": time.strftime("%Y-%m-%d %H:%M"), "scan_seconds": round(time.time() - t0, 1),
                      "name": Path(path).name})
    old = Scan(path)
    if old.jsonf.exists():
        try:
            old.load()
            scan.chat = old.chat
            scan.state = {k: v for k, v in old.state.items() if k in ("chat_source",)}
        except Exception:
            pass
    scan.save_arrays()
    scan.save()
    prog(1.0, "Done")
    log.info("Scanned %s (%.0f s) in %.1f s", path, dur, time.time() - t0)
    return scan


# --------------------------------------------------------------------------- signals
class Signals:
    """All 0..1 signals at BIN resolution, plus raw extras used for explanations."""

    def __init__(self, scan, chat_delay=6.0):
        dur = scan.duration
        n = max(1, int(math.ceil(dur / BIN)))
        self.n, self.dur = n, dur
        self.t = (np.arange(n) + 0.5) * BIN
        a = scan.arrays
        s = {}
        # loudness (0.1 s -> 0.5 s bins, peak)
        ldb = a["loud_db"]
        per = int(round(BIN / LOUD_STEP))
        m = int(math.ceil(len(ldb) / per)) * per
        lp = np.concatenate([ldb, np.full(m - len(ldb), -100.0)]).reshape(-1, per).max(axis=1)
        lp = np.concatenate([lp, np.full(max(0, n - len(lp)), -100.0)])[:n]
        typical = _rolling(lp, 300 / BIN, fn=lambda x, axis: np.percentile(x, 90, axis=axis))
        s["loud"] = np.clip((lp - typical - 1) / 10, 0, 1) * (lp > -50)
        c = np.cumsum(np.concatenate([[0.0], lp]))
        i = np.arange(n)
        lo, hi = np.clip(i - 12, 0, n), np.clip(i - 2, 0, n)
        pre = np.where(hi > lo, (c[hi] - c[lo]) / np.maximum(1, hi - lo), lp)
        post = _movmax(lp, 3)
        post = np.concatenate([post[1:], post[-1:]])
        # a jump only counts if it goes clearly above this stream's usual talking/game level
        self.jump_db = post - np.maximum(pre, typical - 6)
        above = np.clip((post - typical - 2) / 6, 0, 1)
        s["jump"] = np.clip((self.jump_db - 6) / 12, 0, 1) * above
        self.loud_db = lp
        # sound events
        et = a.get("ev_t", np.zeros(0))
        for g in ("laugh", "scream", "cheer", "boom", "speech", "music"):
            v = a.get("ev_" + g)
            if v is None or len(v) == 0 or len(et) == 0:
                x = np.zeros(n)
            else:
                x = np.interp(self.t, et, v)
            if g in ("laugh", "scream", "cheer", "boom"):
                x = _movmax(x, 3)
                b = _rolling(x, 300 / BIN)
                scale = {"laugh": 0.3, "scream": 0.3, "cheer": 0.4, "boom": 0.4}[g]
                s[g] = np.clip((x - b - 0.03) / scale, 0, 1)
            else:
                setattr(self, g, x)
        # motion
        if "kf_t" in a and len(a["kf_t"]) >= 3:
            kt, kd, kfl = a["kf_t"], a["kf_diff"], a["kf_flash"]
            med = _rolling(kd, 61)
            mad = _rolling(np.abs(kd - med), 61)
            z = (kd - med) / (1.4826 * mad + 0.01)
            zf = kfl / (np.median(kfl) * 3 + 0.03)
            ms = np.clip(np.maximum((z - 1.5) / 5, (zf - 1) / 3), 0, 1)
            idx = np.clip(np.searchsorted(kt, self.t) - 0, 0, len(kt) - 1)
            gap = float(scan.meta.get("keyframe_gap") or 2.0)
            near = np.abs(kt[idx] - self.t) <= max(1.0, gap)
            s["motion"] = _movmax(np.where(near, ms[idx], 0.0), 3)
        else:
            s["motion"] = np.zeros(n)
        # chat
        self.chat_ratio = np.zeros(n)
        for k in ("chat", "chat_funny", "chat_hype"):
            s[k] = np.zeros(n)
        self.chat_clip = np.zeros(n)
        if scan.chat:
            ts = np.array([x[0] for x in scan.chat], dtype=np.float64)
            flags = np.array([chatmod.classify(x[1]) for x in scan.chat], dtype=bool).reshape(-1, 3)
            bi = np.clip((ts / BIN).astype(int), 0, n - 1)
            tot = np.bincount(bi, minlength=n).astype(float)
            fun = np.bincount(bi, weights=flags[:, 0], minlength=n)
            hyp = np.bincount(bi, weights=flags[:, 1], minlength=n)
            clp = np.bincount(bi, weights=flags[:, 2], minlength=n)
            w = int(8 / BIN)
            T, F, H, C = (_movavg(x, w) * w for x in (tot, fun, hyp, clp))
            B = _rolling(T, 300 / BIN)
            ratio = (T + 1) / (B + 1)
            act = np.clip(np.log2(ratio) / 2, 0, 1)
            fun_frac = F / np.maximum(T, 1e-9)
            hyp_frac = H / np.maximum(T, 1e-9)
            boost = np.clip(act * 1.5, 0, 1)
            chat = np.maximum(act, np.clip(C / 2, 0, 1))
            cf = np.clip(fun_frac * 1.6, 0, 1) * np.clip(boost + (F >= 3) * 0.35, 0, 1)
            ch = np.clip(hyp_frac * 1.6, 0, 1) * np.clip(boost + (H >= 3) * 0.35, 0, 1)
            d = chat_delay / BIN
            s["chat"], s["chat_funny"], s["chat_hype"] = _shift(chat, d), _shift(cf, d), _shift(ch, d)
            self.chat_ratio, self.chat_clip = _shift(ratio, d), _shift(C, d)
        s["words"] = np.zeros(n)
        self.s = s
        self.has = {k: bool(np.any(v > 0)) for k, v in s.items()}
        self.has["chat"] = self.has["chat_funny"] = self.has["chat_hype"] = bool(scan.chat)
        self.has["motion"] = "kf_t" in a

    def combined(self, weights):
        wsum = max(1e-6, max((weights.get(k, 0) for k in SIGNALS if k != "words"), default=1))
        stack = np.stack([self.s[k] * weights.get(k, 0) for k in SIGNALS if k != "words"])
        mx = stack.max(axis=0)
        tot = stack.sum(axis=0)
        sc = (mx + 0.35 * (tot - mx)) / wsum
        return _movavg(sc, int(2 / BIN))


# --------------------------------------------------------------------------- moments
def _quiet_point(sig, t, lo, hi):
    """Time near t (within [lo, hi]) where the audio is quietest, so cuts land between words."""
    lo, hi = max(0.0, lo), min(sig.dur, hi)
    if hi - lo < BIN:
        return max(0.0, min(sig.dur, t))
    a, b = int(lo / BIN), max(int(lo / BIN) + 1, int(hi / BIN))
    seg = sig.loud_db[a:b] + 6 * getattr(sig, "speech", np.zeros(sig.n))[a:b]
    dist = np.abs(np.arange(a, b) * BIN - t) / max(1e-6, (hi - lo))
    j = int(np.argmin(seg + dist * 3))
    return (a + j) * BIN


def reasons_at(sig, scan, weights, peak, start, end):
    a, b = int(max(0, peak - 5) / BIN), int(min(sig.dur, peak + 5) / BIN) + 1
    out = []
    for k in SIGNALS:
        if k == "words":
            continue
        v = float(sig.s[k][a:b].max()) if b > a else 0.0
        if v < 0.3 or weights.get(k, 0) <= 0:
            continue
        label = LABELS[k]
        if k == "jump":
            label = f"Sudden +{int(round(float(sig.jump_db[a:b].max())))} dB"
        elif k == "chat":
            r = float(sig.chat_ratio[a:b].max())
            label = f"Chat x{r:.0f} busier" if r >= 1.5 else "Chat goes busy"
            if sig.chat_clip[a:b].max() >= 1:
                label += ", someone said 'clip'"
        elif k in ("chat_funny", "chat_hype") and scan.chat:
            tok = top_tokens(scan.chat, start, end + 10, k)
            if tok:
                label += f" ({tok})"
        out.append({"k": k, "v": round(v, 2), "label": label, "w": round(v * weights.get(k, 0), 3)})
    out.sort(key=lambda r: -r["w"])
    return out


def top_tokens(chat, t0, t1, kind):
    import bisect
    ts = [c[0] for c in chat]
    i, j = bisect.bisect_left(ts, t0), bisect.bisect_right(ts, t1)
    pool = chatmod.FUNNY if kind == "chat_funny" else chatmod.HYPE
    counts = {}
    for _, text in chat[i:j]:
        for w in set(chatmod.WORD_RX.findall(text)):
            if w.lower() in pool and len(w) > 1:
                counts[w] = counts.get(w, 0) + 1
    best = sorted(counts.items(), key=lambda x: -x[1])[:2]
    return ", ".join(w for w, _ in best)


def find_moments(scan, sig, weights, length=30, count=25, keep=(), extra=None, max_len=None):
    """Ranks peaks into clip windows. `keep` = existing moments to preserve (ticked or edited).
    `extra` = an already-weighted curve added to the score (chat clip requests, a topic); `max_len` caps how far
    a long reaction may stretch the window (default +50%)."""
    dur = sig.dur
    length = float(max(8, min(180, length)))
    grow = max(1.0, min(1.5, float(max_len) / length)) if max_len else 1.5
    score = sig.combined(weights)
    if extra is not None:
        score = score + extra
    taken = np.zeros(sig.n, bool)
    out = []
    for m in keep:
        a, b = int(m["start"] / BIN), int(m["end"] / BIN) + 1
        taken[max(0, a):b] = True
    work = score.copy()
    work[taken] = -1
    floor = 0.06
    while len(out) + len(keep) < count:
        i = int(np.argmax(work))
        peak_v = float(work[i])
        if peak_v < floor:
            break
        peak = (i + 0.5) * BIN
        start = peak - 0.62 * length
        end = start + length
        # let a long reaction run on, up to +50%
        j = i
        while j < sig.n - 1 and (j + 1) * BIN < start + length * grow and score[j + 1] > 0.5 * peak_v:
            j += 1
        end = max(end, min(start + length * grow, (j + 1) * BIN + 3))
        if start < 0:
            end, start = end - start, 0.0
        if end > dur:
            start, end = max(0.0, start - (end - dur)), dur
        start = _quiet_point(sig, start, start - 2.5, start + 2.5)
        end = _quiet_point(sig, end, end - 2.5, end + 2.5)
        a, b = int(start / BIN), int(math.ceil(end / BIN))
        overlap = taken[a:b].mean() if b > a else 1
        work[max(0, i - int(length * 0.5 / BIN)): i + int(length * 0.5 / BIN) + 1] = -1
        if overlap > 0.35:
            continue
        taken[a:b] = True
        work[a:b] = -1
        out.append({"id": uuid.uuid4().hex[:8], "peak": round(peak, 2), "start": round(start, 2),
                    "end": round(end, 2), "score": round(peak_v, 4), "kept": False, "edited": False,
                    "reasons": reasons_at(sig, scan, weights, peak, start, end)})
    allm = list(keep) + out
    return allm


def apply_words(moments, weights, keywords=""):
    """Boosts moments whose transcript contains strong words. Adds 'words' reasons."""
    extra = [w.strip().lower() for w in (keywords or "").split(",") if w.strip()]
    w = weights.get("words", 0)
    for m in moments:
        text = (m.get("text") or "").lower()
        m["reasons"] = [r for r in m.get("reasons", []) if r["k"] != "words"]
        m["word_boost"] = 0.0
        if not text:
            continue
        hits = [k for k in STRONG_WORDS + extra if k in text]
        weak = [k for k in WEAK_WORDS if f" {k} " in f" {text} "]
        asked = "clip that" in text or "clip it" in text or "clip this" in text
        v = min(1.0, 0.45 * len(hits) + 0.12 * len(weak) + (0.6 if asked else 0))
        if v > 0 and w > 0:
            m["word_boost"] = round((0.6 * v + (0.4 if asked else 0)) * w, 4)
            shown = (hits or weak)[:3]
            m["reasons"].append({"k": "words", "v": round(v, 2), "label": "Said: " + ", ".join(f"'{x}'" for x in shown),
                                 "w": round(v * w, 3)})
            m["reasons"].sort(key=lambda r: -r["w"])
    return moments


def total_score(m):
    return float(m.get("score", 0)) + float(m.get("word_boost", 0))
