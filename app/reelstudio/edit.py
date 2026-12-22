"""Timeline edits that make short-form videos hold attention:

- tight start/end: start on the first word, end just after the last (cleaner loops)
- cut pauses: jump-cut out silences longer than a set length
- cold open: show the best moment first, then play the clip from the start

The result is a list of (start, end) pieces of the source clip, played in order."""
import subprocess

import numpy as np

from . import ffmpeg_tools, paths

DEFAULT = {"tight": False, "cut_pauses": False, "pause": 0.8, "cold_open": None,
           "hook_text": "", "hook_dur": 2.5, "hook_style": "box",
           "zoom": "",          # "" none / "punch" (quick zoom-ins on the loudest moments) / "push" (slow push-in)
           "progress": False,   # thin bar across the top that fills up as the reel plays
           "speed": 1.0,        # play the whole reel faster (1.1 = 10% quicker; pitch stays the same)
           "removed": [],       # [start, end] parts of the clip deleted on the timeline (source time)
           "splits": []}        # where the timeline was split (source times) - pieces you can delete or trim


def settings_of(project):
    ed = dict(DEFAULT)
    ed.update(project.get("edit") or {})
    return ed


def _words(project):
    return [w for w in ((project.get("transcript") or {}).get("words") or []) if w.get("type", "word") == "word"]


def segments(project):
    info = project["info"]
    trim = project.get("trim") or [0, None]
    t0 = float(trim[0] or 0)
    t1 = float(trim[1] or info["duration"])
    ed = settings_of(project)
    words = [w for w in _words(project) if float(w["e"]) > t0 and float(w["s"]) < t1]
    segs = [(t0, t1)]
    if words and ed["tight"]:
        s = max(t0, float(words[0]["s"]) - 0.2)
        e = min(t1, float(words[-1]["e"]) + 0.35)
        if e - s > 1.0:
            segs = [(s, e)]
    if words and ed["cut_pauses"]:
        s, e = segs[0]
        pause = max(0.4, float(ed["pause"]))
        out, cur = [], s
        for a, b in zip(words[:-1], words[1:]):
            gap_s, gap_e = float(a["e"]), float(b["s"])
            if gap_e - gap_s > pause and gap_s > cur:
                out.append((cur, min(e, gap_s + 0.2)))
                cur = max(cur, gap_e - 0.2)
        out.append((cur, e))
        segs = [x for x in out if x[1] - x[0] > 0.25] or segs
    rem = _ranges(ed.get("removed"))
    if rem:
        segs = subtract(segs, rem) or segs[:1]
    return _cold(ed, rem) + segs


def _cold(ed, rem):
    """The preview played first, without any part that was deleted on the timeline."""
    if not ed.get("cold_open"):
        return []
    cs, ce = (float(v) for v in ed["cold_open"])
    return [x for x in (subtract([(cs, ce)], rem) if rem else [(cs, ce)]) if x[1] - x[0] > 0.3]


def _ranges(v):
    out = []
    for r in v or []:
        try:
            a, b = float(r[0]), float(r[1])
        except (TypeError, ValueError, IndexError):
            continue
        if b - a > 0.01:
            out.append((a, b))
    return merge(out)


def merge(ranges):
    out = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + 1e-3:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def subtract(segs, rem):
    """segs with the removed ranges taken out (bits under 0.1 s are dropped)."""
    out = []
    for s, e in segs:
        cur = [(s, e)]
        for a, b in rem:
            nxt = []
            for x, y in cur:
                if b <= x or a >= y:
                    nxt.append((x, y))
                    continue
                if a > x:
                    nxt.append((x, a))
                if b < y:
                    nxt.append((b, y))
            cur = nxt
        out += [c for c in cur if c[1] - c[0] >= 0.1]
    return out


def pieces(project):
    """The timeline's pieces, for the editor: the kept parts, also split at the user's split points.
    [{"s", "e", "cold": plays first}] in source time, in reel order."""
    ed = settings_of(project)
    segs = segments(project)
    cuts = sorted(float(x) for x in (ed.get("splits") or []))
    n_cold = len(_cold(ed, _ranges(ed.get("removed"))))
    out = []
    for i, (s, e) in enumerate(segs):
        cold = i < n_cold
        pts = [s] + [c for c in cuts if s + 0.05 < c < e - 0.05] + [e]
        for a, b in zip(pts[:-1], pts[1:]):
            out.append({"s": round(a, 3), "e": round(b, 3), "cold": cold})
    return out


def is_plain(project):
    """True when the timeline is just the trimmed clip (no cuts)."""
    segs = segments(project)
    trim = project.get("trim") or [0, None]
    t0 = float(trim[0] or 0)
    t1 = float(trim[1] or project["info"]["duration"])
    return len(segs) == 1 and abs(segs[0][0] - t0) < 1e-3 and abs(segs[0][1] - t1) < 1e-3


def duration(segs):
    return sum(e - s for s, e in segs)


def timeline_words(words, segs):
    """Map source-time words onto the edited timeline."""
    out, off = [], 0.0
    for s, e in segs:
        for w in words:
            ws, we = float(w["s"]), float(w["e"])
            if we <= s or ws >= e:
                continue
            nw = dict(w)
            nw["s"] = round(max(ws, s) - s + off, 3)
            nw["e"] = round(min(we, e) - s + off, 3)
            out.append(nw)
        off += e - s
    return out


def loud_moments(project, n=4, gap=3.0):
    """Source times of the n loudest moments (reactions, shouts, laughs), at least gap s apart, for punch-in
    zooms. Cached on the project's analysis so it's only worked out once per trim."""
    info = project["info"]
    if not info.get("has_audio"):
        return []
    trim = project.get("trim") or [0, None]
    t0 = float(trim[0] or 0)
    t1 = float(trim[1] or info["duration"])
    key = f"{t0:.2f}-{t1:.2f}-{n}"
    cache = (project.get("analysis") or {}).get("loud") or {}
    if cache.get("key") == key:
        return cache["times"]
    rate = 8000
    args = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}",
            "-i", str(project["source"]), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
    try:
        res = subprocess.run(args, capture_output=True, timeout=120,
                             creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    except Exception:
        return []
    a = np.frombuffer(res.stdout, np.int16).astype(np.float32) / 32768
    hop = rate // 10
    if len(a) < hop * 20:
        return []
    rms = np.sqrt(np.convolve(a ** 2, np.ones(hop) / hop, mode="valid")[::hop] + 1e-9)
    db = 20 * np.log10(rms)
    jump = np.diff(np.convolve(db, np.ones(3) / 3, mode="same"), prepend=db[0])   # sudden loudness = reaction
    score = db + 0.6 * np.clip(jump, 0, None)
    order = np.argsort(-score)
    picked = []
    for i in order:
        t = t0 + i / 10
        if t < t0 + 1.0 or t > t1 - 1.0:
            continue
        if all(abs(t - p) >= gap for p in picked):
            picked.append(round(float(t), 2))
        if len(picked) >= n:
            break
    picked.sort()
    if isinstance(project.get("analysis"), dict):
        project["analysis"]["loud"] = {"key": key, "times": picked}
    return picked


def to_timeline(t, segs):
    """Where a source time lands on the edited timeline (None if it was cut out)."""
    off = 0.0
    for s, e in segs:
        if s <= t < e:
            return off + t - s
        off += e - s
    return None


def find_highlight(project, length=2.6):
    """Best moment for a cold open: the loudest stretch (shouting, laughing,
    reactions), snapped to whole words. Returns (start, end) or None."""
    info = project["info"]
    if not info.get("has_audio"):
        return None
    trim = project.get("trim") or [0, None]
    t0 = float(trim[0] or 0)
    t1 = float(trim[1] or info["duration"])
    rate = 8000
    args = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}",
            "-i", str(project["source"]), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
    res = subprocess.run(args, capture_output=True, timeout=120,
                         creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    a = np.frombuffer(res.stdout, np.int16).astype(np.float32) / 32768
    hop = rate // 10
    if len(a) < hop * 30:
        return None
    rms = np.sqrt(np.convolve(a ** 2, np.ones(hop) / hop, mode="valid")[::hop] + 1e-9)
    db = 20 * np.log10(rms)
    win = max(5, int(length * 10))
    score = np.convolve(db, np.ones(win) / win, mode="valid")
    skip = 30  # never pick the first 3 s: that's already the opening
    if len(score) <= skip + 5:
        return None
    for a0, b0 in _ranges(settings_of(project).get("removed")):      # never a part you deleted
        lo, hi = max(0, int((a0 - t0) * 10) - win), max(0, int((b0 - t0) * 10) + 1)
        score[lo:hi] = -np.inf
    i = int(np.argmax(score[skip:])) + skip
    if not np.isfinite(score[i]):
        return None
    s, e = t0 + i / 10, t0 + (i + win) / 10
    words = [w for w in _words(project) if t0 <= float(w["s"]) < t1]
    if words:
        starts = [float(w["s"]) for w in words if float(w["s"]) <= s + 0.6]
        ends = [float(w["e"]) for w in words if float(w["e"]) >= e - 0.6]
        if starts:
            s = max(t0, max(starts) - 0.1) if max(starts) >= s - 1.2 else s
        if ends:
            e = min(t1, min(ends) + 0.15) if min(ends) <= e + 1.2 else e
    if e - s < 1.0:
        e = min(t1, s + length)
    return round(s, 2), round(e, 2)
