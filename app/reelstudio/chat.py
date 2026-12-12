"""Finds a Twitch chat overlay in a clip, so it can be shown in the reel.

A chat overlay is a column of small text near the edge of the screen: lines that start at the same x,
coloured usernames, often on a dark see-through panel, and it keeps changing as messages come in.
Gameplay HUD text stays the same, a browser window is big and sits in the middle, captions are centred.

It looks at a handful of frames only (the clip's keyframes, which decode almost for free, topped up with
a few seeks), so it takes about a second."""
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import ffmpeg_tools, paths
from .layout import clamp_box
from .util import load_json, log

VERSION = 1
AW = 960            # analysis width
N_FRAMES = 8        # frames to look at
MIN_CONF = 0.55     # below this it's "no chat found"
SEEK_BUDGET = 1.6   # seconds for the extra frames


# ---------------------------------------------------------------------------- frames
def _decode(args, w, h, timeout=60):
    """Raw frames from ffmpeg, and the times showinfo printed for them."""
    try:
        proc = subprocess.run([str(a) for a in args], capture_output=True, timeout=timeout,
                              creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    except subprocess.TimeoutExpired:
        return [], []
    size = w * h * 3
    buf = proc.stdout
    times = [float(m) for m in re.findall(rb"pts_time:\s*([-\d.]+)", proc.stderr)]
    return [np.frombuffer(buf[i:i + size], np.uint8).reshape(h, w, 3) for i in range(0, len(buf) - size + 1, size)], times


def frames(src, info, n=N_FRAMES):
    """[(t, bgr frame)] at AW wide, spread over the clip, in time order."""
    sw, sh = info["width"], info["height"]
    w = min(AW, sw)
    h = int(round(sh * w / sw / 2)) * 2
    ff = ffmpeg_tools.ffmpeg()
    vf = f"scale={w}:{h}:flags=area"
    # keyframes only: almost free to decode
    got, kts = _decode([ff, "-hide_banner", "-nostats", "-loglevel", "info", "-skip_frame", "nokey", "-i", src, "-an",
                        "-vf", "showinfo," + vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                       w, h)
    out = list(zip(kts, got)) if len(kts) == len(got) else [(i * 2.0, f) for i, f in enumerate(got)]
    dur = float(info.get("duration") or 0) or (out[-1][0] if out else 1.0)
    # keep at most n, evenly spread
    if len(out) > n:
        idx = np.linspace(0, len(out) - 1, n).round().astype(int)
        out = [out[i] for i in sorted(set(idx))]
    # too few keyframes: top up with frames in the biggest gaps
    want = []
    have = [t for t, _ in out]
    while len(have) + len(want) < n:
        pts = sorted(have + want + [0.0, dur])
        gaps = [(b - a, (a + b) / 2) for a, b in zip(pts[:-1], pts[1:])]
        g, mid = max(gaps)
        if g < 0.6:
            break
        want.append(mid)

    start = time.time()

    def one(t):     # a seek decodes from the keyframe before t: slow on clips with few keyframes, so time-boxed
        left = SEEK_BUDGET - (time.time() - start)
        if left < 0.3:
            return None
        r, _ = _decode([ff, "-hide_banner", "-loglevel", "error", "-skip_loop_filter", "all", "-flags2", "+fast",
                        "-ss", f"{t:.3f}", "-i", src, "-an", "-frames:v", "1",
                        "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], w, h, timeout=left)
        return (t, r[0]) if r else None

    if want:
        with ThreadPoolExecutor(max_workers=4) as ex:
            out += [x for x in ex.map(one, want) if x]
    out.sort(key=lambda x: x[0])
    return out


# ---------------------------------------------------------------------------- text
def _text_lines(frame):
    """Edge pixels of small text, and boxes of the words / lines they make (x, y, w, h)."""
    import cv2
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    edges = (grad > 60).astype(np.uint8)
    joined = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((1, 7), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    boxes = []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if not (5 <= h <= 24 and w >= h * 1.1 and w <= frame.shape[1] * 0.4):
            continue
        fill = a / float(w * h)
        if not 0.3 <= fill <= 0.92:
            continue
        boxes.append((int(x), int(y), int(w), int(h)))
    return edges, boxes


def _colourful(frame, edges):
    """Bright, saturated text pixels (coloured usernames)."""
    import cv2
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    return (edges > 0) & (hsv[:, :, 1] > 110) & (hsv[:, :, 2] > 130)


def find(src, info, debug=False):
    """Look for a chat overlay. Returns {"box": [x, y, w, h] source px or None, "conf": 0-1, "v": VERSION}."""
    import cv2
    fr = frames(src, info)
    res = {"box": None, "conf": 0.0, "v": VERSION, "frames": len(fr)}
    if len(fr) < 2:
        return res
    h, w = fr[0][1].shape[:2]
    sx = info["width"] / w
    sy = info["height"] / h
    masks, edges_l, colour_l, boxes_l = [], [], [], []
    for _, f in fr:
        e, bx = _text_lines(f)
        m = np.zeros((h, w), np.uint8)
        for x, y, bw, bh in bx:
            m[y:y + bh, x:x + bw] = 1
        masks.append(m)
        edges_l.append(e & m)
        colour_l.append(_colourful(f, e) & (m > 0))
        boxes_l.append(bx)
    P = np.mean(masks, axis=0)                       # how often there's text here
    D = np.mean([np.abs(a.astype(np.int8) - b.astype(np.int8)) for a, b in zip(edges_l[:-1], edges_l[1:])], axis=0)
    C = np.mean(colour_l, axis=0)
    occupied = (P > 0).astype(np.uint8)
    # join the lines of one chat into one block
    block = cv2.morphologyEx(occupied, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 15)))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(block, connectivity=8)
    cands = []
    for i in range(1, n):
        x, y, bw, bh, _ = stats[i]
        if bw < w * 0.06 or bh < h * 0.035:
            continue
        inside = (lab[y:y + bh, x:x + bw] == i)
        p = P[y:y + bh, x:x + bw] * inside
        text_px = float((p > 0).sum())
        if text_px < 50:
            continue
        # rows of text
        rows = (p.max(axis=1) > 0).astype(np.int8)
        n_rows = int(((np.diff(np.concatenate(([0], rows, [0]))) == 1).sum()))
        change = float((D[y:y + bh, x:x + bw] * inside).sum() /
                       max(1.0, (np.mean(edges_l, axis=0)[y:y + bh, x:x + bw] * inside).sum()))
        colour = float((C[y:y + bh, x:x + bw] * inside).sum() / max(1.0, (np.mean(edges_l, axis=0)[y:y + bh, x:x + bw] * inside).sum()))
        # lines starting at the same x
        lefts = [bx_[0] for bxs in boxes_l for bx_ in bxs
                 if x <= bx_[0] < x + bw and y <= bx_[1] < y + bh]
        firsts = []
        for bxs in boxes_l:
            byrow = {}
            for bx_ in bxs:
                if x <= bx_[0] < x + bw and y <= bx_[1] < y + bh:
                    r = bx_[1] // 6
                    byrow[r] = min(byrow.get(r, 1e9), bx_[0])
            firsts += list(byrow.values())
        align = 0.0
        if len(firsts) >= 3:
            m0 = np.median(sorted(firsts)[:max(1, len(firsts) // 3)])
            align = float(np.mean(np.abs(np.array(firsts) - m0) <= w * 0.012))
        edge = min(x, w - (x + bw)) / w
        density = text_px / float(bw * bh)
        cands.append({"rect": [int(x), int(y), int(bw), int(bh)], "rows": n_rows, "change": change,
                      "colour": colour, "align": align, "edge": edge, "density": density,
                      "wf": bw / w, "hf": bh / h, "n_lefts": len(lefts)})
    best = None
    for c in cands:
        s_edge = 1.0 if c["edge"] <= 0.05 else max(0.0, 1 - (c["edge"] - 0.05) / 0.2)
        s_change = min(1.0, c["change"] / 0.35)
        col = c["colour"]       # some coloured names among white text; all-colour is a picture, not chat
        s_colour = col / 0.06 if col <= 0.06 else 1.0 if col <= 0.5 else max(0.0, 1 - (col - 0.5) / 0.3)
        s_align = max(0.0, min(1.0, (c["align"] - 0.25) / 0.5))
        s_rows = max(0.0, min(1.0, (c["rows"] - 1) / 4))
        s_density = max(0.0, min(1.0, (c["density"] - 0.25) / 0.3))
        conf = 0.2 * s_edge + 0.15 * s_change + 0.2 * s_colour + 0.2 * s_align + 0.1 * s_rows + 0.15 * s_density
        if col < 0.01:
            conf *= 0.75
        if not (0.06 <= c["wf"] <= 0.45) or c["wf"] * c["hf"] > 0.22 or c["rows"] < 2:
            conf *= 0.3
        conf *= min(1.0, c["hf"] / 0.08)      # a line or two of HUD text in a corner isn't a chat
        c["conf"] = round(conf, 3)
        if best is None or conf > best["conf"]:
            best = c
    if debug:
        res["cands"] = sorted(cands, key=lambda c: -c["conf"])[:6]
    if best and best["conf"] >= MIN_CONF:
        x, y, bw, bh = best["rect"]
        px, py = w * 0.02, w * 0.012      # a little extra across: a longer message is wider than the ones seen
        res["box"] = clamp_box([(x - px) * sx, (y - py) * sy, (bw + 2 * px) * sx, (bh + 2 * py) * sy],
                               info["width"], info["height"])
    res["conf"] = round(best["conf"], 3) if best else 0.0
    return res


# ---------------------------------------------------------------------------- the project side
_settings = {"mtime": None, "data": {}}


def _saved_settings():
    """settings.json (read from the file, so renders and previews follow a new ★ look straight away)."""
    try:
        mt = paths.SETTINGS_FILE.stat().st_mtime
    except OSError:
        return {}
    if mt != _settings["mtime"]:
        _settings["mtime"] = mt
        _settings["data"] = load_json(paths.SETTINGS_FILE, {}) or {}
    return _settings["data"]


def look_on(project):
    """Whether the clip's look shows the stream chat (Look → Stream chat). Clips given a look carry it
    (stream_chat); older ones follow the look they were given, else the ★ default look."""
    v = project.get("stream_chat")
    if isinstance(v, bool):
        return v
    from . import presets
    try:
        p = presets.get(project.get("look") or "") or presets.get(_saved_settings().get("default_preset") or "")
    except Exception:
        p = None
    if p:
        return (p.get("settings") or {}).get("stream_chat") != "off"
    return _saved_settings().get("show_chat", True) is not False


def scanned(project):
    """The cached search result, or None when it hasn't been looked for yet."""
    r = (project.get("analysis") or {}).get("chat")
    return r if isinstance(r, dict) and r.get("v") == VERSION else None


def find_safe(project):
    """find() for a project. Never raises."""
    try:
        res = find(str(project["source"]), project["info"])
    except Exception as e:
        log.warning("chat search failed: %s", e)
        res = {"box": None, "conf": 0.0, "v": VERSION, "error": str(e)}
    res.pop("cands", None)
    return res


def scan(project):
    """Look for chat and cache the result on the project's analysis."""
    res = find_safe(project)
    keep(project, res)
    return res


def keep(project, res):
    if not isinstance(project.get("analysis"), dict):
        project["analysis"] = {}
    project["analysis"]["chat"] = res


MIN_ASPECT = 1.0    # a tall chat column shows its newest (bottom) messages, square, so the text isn't tiny


def visible(box):
    """The part of the chat box that goes in the reel: all of it, or the bottom of a tall one."""
    x, y, w, h = (int(v) for v in box)
    if w / max(1, h) >= MIN_ASPECT:
        return [x, y, w, h]
    nh = int(w / MIN_ASPECT)
    return [x, y + h - nh, w, nh]


def state(project):
    """(box in source px or None, on: shown in the reel, auto: on / off as the clip's look says).
    The clip's own choice (Edit, Review: layout.chat_on) wins over the look; no chat box = always off."""
    lay = project.get("layout") or {}
    found = (scanned(project) or {}).get("box")
    box = lay.get("chat_box") if lay.get("chat_manual") and lay.get("chat_box") else found
    on = lay.get("chat_on")
    auto = on is None
    if auto:
        on = bool(found) and look_on(project)
    return (list(box) if box else None), bool(on and box), auto
