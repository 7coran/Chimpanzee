"""Finds the separate panels in a stream layout (webcam, a shared image, a browser
window, gameplay...) so you can pick which one goes in the bottom pane.

Works on a median frame of the clip (moving things blur out, panel borders stay)
plus how much each pixel changes over time. A panel border is a long straight
line where the colour changes on either side; each panel is a rectangle whose four
sides all sit on such lines (or the frame edge)."""
import numpy as np

from .layout import clamp_box

KINDS = {"browser": "Browser / web page", "image": "Picture", "video": "Gameplay / video", "cam": "Webcam",
         "panel": "Panel"}


def _grad(med):
    """Colour change between neighbouring pixels, per axis (max over channels)."""
    m = med.astype(np.int16)
    gx = np.zeros(m.shape[:2], np.float32)
    gy = np.zeros(m.shape[:2], np.float32)
    gx[:, 1:-1] = np.abs(m[:, 2:] - m[:, :-2]).max(axis=2)
    gy[1:-1, :] = np.abs(m[2:, :] - m[:-2, :]).max(axis=2)
    return gx, gy


def _runs(mask, min_len):
    """Keep only runs of True at least min_len long along axis 1."""
    out = np.zeros_like(mask)
    for i in range(mask.shape[0]):
        row = mask[i]
        d = np.diff(np.concatenate(([0], row.view(np.int8), [0])))
        starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
        for st, en in zip(starts, ends):
            if en - st >= min_len:
                out[i, st:en] = True
    return out


def _cands(total, n, limit=28):
    """Strongest line positions, one per cluster."""
    idx = [i for i in np.argsort(-total) if total[i] > 0][:limit * 4]
    picked = []
    for i in idx:
        if all(abs(i - j) > 3 for j in picked):
            picked.append(int(i))
        if len(picked) >= limit:
            break
    return sorted(set(picked + [0, n - 1]))


def _rectangles(gx, gy, thr=12):
    """Rectangles whose four sides are all long straight borders (or the frame edge)."""
    h, w = gx.shape
    gxm = np.maximum(gx, np.roll(gx, 1, axis=1)) > thr
    gym = np.maximum(gy, np.roll(gy, 1, axis=0)) > thr
    V = _runs(gxm.T.copy(), int(h * 0.15)).T
    H = _runs(gym, int(w * 0.12))
    V = V | np.roll(V, 1, axis=1) | np.roll(V, -1, axis=1)
    H = H | np.roll(H, 1, axis=0) | np.roll(H, -1, axis=0)
    Vc = np.vstack([np.zeros((1, w)), np.cumsum(V, axis=0)])   # prefix sums down columns
    Hc = np.hstack([np.zeros((h, 1)), np.cumsum(H, axis=1)])   # prefix sums along rows
    xs = _cands(V.sum(axis=0), w)
    ys = _cands(H.sum(axis=1), h)

    def vcov(x, y0, y1):
        if x <= 1 or x >= w - 2:
            return 1.0
        return (Vc[y1, x] - Vc[y0, x]) / max(1, y1 - y0)

    def hcov(y, x0, x1):
        if y <= 1 or y >= h - 2:
            return 1.0
        return (Hc[y, x1] - Hc[y, x0]) / max(1, x1 - x0)

    found = []
    for i, x0 in enumerate(xs):
        for x1 in xs[i + 1:]:
            if x1 - x0 < w * 0.15:
                continue
            for j, y0 in enumerate(ys):
                for y1 in ys[j + 1:]:
                    if y1 - y0 < h * 0.15:
                        continue
                    area = (x1 - x0) * (y1 - y0)
                    if area > w * h * 0.85:
                        continue
                    edges = sum(1 for v in (x0, x1) if 1 < v < w - 2) + sum(1 for v in (y0, y1) if 1 < v < h - 2)
                    if edges < 2:
                        continue
                    if (hcov(y0, x0, x1) >= 0.72 and hcov(y1, x0, x1) >= 0.72 and
                            vcov(x0, y0, y1) >= 0.72 and vcov(x1, y0, y1) >= 0.72):
                        found.append([x0, y0, x1 - x0, y1 - y0])
    # keep the outermost ones (drop rectangles inside a bigger valid one)
    found.sort(key=lambda r: -r[2] * r[3])
    keep = []
    for r in found:
        if any(r[0] >= q[0] - 2 and r[1] >= q[1] - 2 and r[0] + r[2] <= q[0] + q[2] + 2 and
               r[1] + r[3] <= q[1] + q[3] + 2 for q in keep):
            continue
        if any(_iou(r, q) > 0.5 for q in keep):
            continue
        keep.append(r)
    return keep


def _iou(a, b):
    ax0, ay0, aw, ah = a
    bx0, by0, bw, bh = b
    ix = max(0, min(ax0 + aw, bx0 + bw) - max(ax0, bx0))
    iy = max(0, min(ay0 + ah, by0 + bh) - max(ay0, by0))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0


def _kind(med, var, rect, face_boxes_small, cam_small=None):
    """Guess what a panel is. Web pages are low-colour with lots of horizontal
    structure (text lines, rows, bars); pictures are colourful and still; gameplay moves.
    A panel much bigger than the webcam isn't the webcam, even with the webcam laid over it."""
    x, y, w, h = rect
    if cam_small and w * h > 2.5 * cam_small[2] * cam_small[3]:
        face_boxes_small = []
    sub = med[y:y + h, x:x + w].astype(np.float32)
    motion = float(np.mean(var[y:y + h, x:x + w]))
    g = sub.mean(axis=2)
    hx = float(np.mean(np.abs(np.diff(g, axis=1)) > 30))
    hy = float(np.mean(np.abs(np.diff(g, axis=0)) > 30))
    sat = float(np.mean(sub.max(axis=2) - sub.min(axis=2)))
    for fx, fy, fw, fh in face_boxes_small:
        cx, cy = fx + fw / 2, fy + fh / 2
        if x <= cx <= x + w and y <= cy <= y + h:
            return "cam", motion
    if sat < 30 and hy >= hx * 0.9:
        return "browser", motion
    if motion > 14:
        return "video", motion
    if sat >= 30 and motion < 10:
        return "image", motion
    return "panel", motion


def _halves(edges, keep, w, h):
    """Side-by-side panels (a game on one side, a web page on the other): a lasting line from top to bottom
    splits the picture in two, even when that line is each panel's only border inside the frame."""
    xs = [x for x in range(int(w * 0.15), int(w * 0.85)) if edges.vcov(x, 0, h) >= 0.92]
    lines = []
    for x in xs:
        if not lines or x - lines[-1][-1] > 3:
            lines.append([x])
        else:
            lines[-1].append(x)
    for grp in lines[:3]:
        x = grp[len(grp) // 2]
        for r in ([0, 0, x, h], [x, 0, w - x, h]):
            if not any(_iou(r, q) > 0.8 for q in keep):
                keep.append(r)
    keep.sort(key=lambda r: -r[2] * r[3])
    out = []
    for r in keep:     # outermost ones only, as in _rectangles
        if any(_inside(q, r, 0.97) for q in out):
            continue
        out.append(r)
    return out


def find_regions(colors, grays, sw, sh, faces=None, game=None, edges=None, cam=None):
    """colors: list of small BGR frames (same size). Returns regions as dicts
    {rect (source px), kind, label, motion} sorted best-for-bottom-pane first.
    game: find_game()'s result - its game windows go first, in place of the panels they match."""
    if len(colors) < 3:
        return []
    stack = np.stack(colors)
    med = np.median(stack, axis=0).astype(np.uint8)
    var = np.std(np.stack(grays).astype(np.float32), axis=0)
    gx, gy = _grad(med)
    h, w = gx.shape
    s = w / sw
    fsmall = [[v * s for v in f["box"]] for f in (faces or [])[:1]]
    keep = _rectangles(gx, gy)
    if edges is not None and (edges.w, edges.h) == (w, h):
        keep = _halves(edges, keep, w, h)
    keep = [r for r in keep if r[2] * r[3] >= w * h * 0.08]
    csmall = [v * s for v in cam] if cam else None
    out = []
    for r in keep:
        kind, motion = _kind(med, var, r, fsmall, csmall)
        src = [int(round(r[0] / s)), int(round(r[1] / s)), int(round(r[2] / s)), int(round(r[3] / s))]
        out.append({"rect": src, "kind": kind, "motion": round(motion, 1)})
    wins = (game or {}).get("windows") or []
    for gw in wins:   # a game window found by its movement and sharpened to its border beats the panel guessed for it
        out = [r for r in out if _iou(r["rect"], gw["rect"]) < 0.55 and not _inside(gw["rect"], r["rect"], 0.9)]
    for gw in wins:
        x, y, rw, rh = (int(round(v * s)) for v in gw["rect"])
        out.insert(0, {"rect": list(gw["rect"]), "kind": "video", "game": True,
                       "motion": round(float(np.mean(var[y:y + rh, x:x + rw])) if rw and rh else 0.0, 1)})
    if not out:
        return []
    # best for the bottom pane: not the webcam; things that change (gameplay, scrolling pages) first
    rank = {"video": 0, "browser": 1, "panel": 2, "image": 3, "cam": 9}
    def odd_shape(r):
        a = r["rect"][2] / max(1, r["rect"][3])
        return a > 3.2 or a < 0.3      # thin strips (chat boxes, banners) are rarely what you want

    # a panel that barely changes while the rest of the picture moves (a browser left open on one page) is
    # not what people are watching: it goes after the moving ones and isn't picked by itself
    whole = float(np.mean(var))
    moving = [r for r in out if r["kind"] != "cam" and r["motion"] >= max(6.0, 0.6 * whole)]
    for r in out:
        r["static"] = bool(moving) and r["kind"] != "cam" and r not in moving
    if moving:
        out.sort(key=lambda r: (odd_shape(r), r["static"], not r.get("game"), rank[r["kind"]], -r["motion"],
                                -(r["rect"][2] * r["rect"][3])))
    else:
        # nothing really moves (a still scene with a page or picture on it): the biggest panel - the whole
        # scene - shows more than any one window inside it
        out.sort(key=lambda r: (odd_shape(r), r["kind"] == "cam", -(r["rect"][2] * r["rect"][3])))
    for i, r in enumerate(out):
        x, y, rw, rh = r["rect"]
        where = ("top" if y + rh / 2 < sh * 0.4 else "bottom" if y + rh / 2 > sh * 0.6 else "middle") + "-" + \
                ("left" if x + rw / 2 < sw * 0.4 else "right" if x + rw / 2 > sw * 0.6 else "centre")
        r["label"] = f"{i + 1}. {KINDS[r['kind']]} ({where.replace('middle-centre', 'centre')})" + \
            (" - not moving" if r.get("static") else "")
        r["pickable"] = r["kind"] != "cam" and not odd_shape(r) and rw * rh >= sw * sh * 0.12
    return out


def _inside(a, b, share):
    """Is at least `share` of rectangle b inside rectangle a?"""
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy >= share * max(1, b[2] * b[3])


# ------------------------------------------------------------------ game windows and the webcam, by movement + borders
class Edges:
    """Straight lines that stay put through the whole clip (in nearly every sampled frame, not just on average):
    the borders of game windows, webcams and panels. Scrolling scenery and moving things don't count."""

    def __init__(self, colors, thr=24):
        pick = np.linspace(0, len(colors) - 1, min(16, len(colors))).astype(int)
        st = np.stack([colors[i] for i in pick]).astype(np.int16)
        n, h, w = st.shape[:3]
        k = 1 if n > 3 else 0                     # the second weakest frame: one odd frame can't break a line
        gx = np.zeros((h, w), bool)
        gy = np.zeros((h, w), bool)
        gx[:, 1:-1] = np.partition(np.abs(st[:, :, 2:] - st[:, :, :-2]).max(axis=3), k, axis=0)[k] > thr
        gy[1:-1, :] = np.partition(np.abs(st[:, 2:, :] - st[:, :-2, :]).max(axis=3), k, axis=0)[k] > thr
        self.h, self.w = h, w
        self.vc = np.vstack([np.zeros((1, w)), np.cumsum(gx, axis=0)])   # down each column
        self.hc = np.hstack([np.zeros((h, 1)), np.cumsum(gy, axis=1)])   # along each row

    def vcov(self, x, y0, y1):
        """How much of column x (give or take a pixel) between y0 and y1 is a lasting edge."""
        y0, y1 = max(0, int(y0)), min(self.h, int(y1))
        if y1 <= y0:
            return 0.0
        return max((self.vc[y1, c] - self.vc[y0, c]) / (y1 - y0) for c in range(max(0, x - 1), min(self.w, x + 2)))

    def hcov(self, y, x0, x1):
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        if x1 <= x0:
            return 0.0
        return max((self.hc[r, x1] - self.hc[r, x0]) / (x1 - x0) for r in range(max(0, y - 1), min(self.h, y + 2)))

    def snap(self, core, need=0.8, reach=None):
        """Grow a box (x0, y0, x1, y1) out to the lasting border around it on each side. Of the lines found
        within reach, the strongest wins (the nearest if several are as strong). A side with no line stays where
        it is, or goes to the frame edge if that's within reach. Returns [x, y, w, h] or None."""
        w, h = self.w, self.h
        rx, ry = reach or (int(w * 0.3), int(h * 0.3))
        x0, y0, x1, y1 = (int(round(v)) for v in core)

        def pick(cands):
            if not cands:
                return None
            best = max(c for _, c in cands)
            return next(v for v, c in cands if c >= best - 0.04)

        found = 0
        for it in range(2):        # the second time round, each side is judged along the sides found the first time
            ls = [(x, self.vcov(x, y0, y1)) for x in range(x0, max(-1, x0 - rx), -1)]
            rs = [(x, self.vcov(x, y0, y1)) for x in range(x1, min(w, x1 + rx))]
            L, R = pick([c for c in ls if c[1] >= need]), pick([c for c in rs if c[1] >= need])
            xa, xb = (L if L is not None else x0), (R if R is not None else x1)
            ts = [(y, self.hcov(y, xa, xb)) for y in range(y0, max(-1, y0 - ry), -1)]
            bs = [(y, self.hcov(y, xa, xb)) for y in range(y1, min(h, y1 + ry))]
            T, B = pick([c for c in ts if c[1] >= need]), pick([c for c in bs if c[1] >= need])
            found = sum(v is not None for v in (L, R, T, B))
            x0 = L if L is not None else (0 if x0 < rx else x0)
            x1 = R if R is not None else (w - 1 if w - 1 - x1 < rx else x1)
            y0 = T if T is not None else (0 if y0 < ry else y0)
            y1 = B if B is not None else (h - 1 if h - 1 - y1 < ry else y1)
            if it == 0:
                x0, y0, x1, y1 = x0 + 2, y0 + 2, x1 - 2, y1 - 2
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        return [x0, y0, x1 - x0, y1 - y0], found


def activity(grays):
    """How much each pixel changes from one sampled frame to the next (gameplay: a lot; overlays: hardly)."""
    g = np.stack(grays).astype(np.float32)
    return np.mean(np.abs(np.diff(g, axis=0)), axis=0)


def find_cam(colors, face_box, sw, sh, edges=None):
    """The webcam overlay around a face that stays put: the lasting border around it. None if there isn't a
    believable one (a face in a full-screen camera, or no clear border)."""
    if len(colors) < 3:
        return None
    E = edges or Edges(colors)
    s = E.w / sw
    fx, fy, fw, fh = (v * s for v in face_box)
    res = E.snap((fx - fw * 0.1, fy - fh * 0.1, fx + fw * 1.1, fy + fh * 1.1), 0.8, (int(fw * 2.6), int(fh * 2.6)))
    if not res:
        return None
    (x, y, w, h), found = res
    if found < 3 or w < fw * 1.4 or h < fh * 1.4 or w * h > E.w * E.h * 0.4 or not (0.45 < w / h < 2.6):
        return None
    ix, iy = max(1, w * 0.01), max(1, h * 0.01)
    return clamp_box([(x + ix) / s, (y + iy) / s, (w - 2 * ix) / s, (h - 2 * iy) / s], sw, sh)


def _content(colors, act):
    """The picture without black bars (letterbox / pillarbox): dark, still rows and columns at the edges."""
    med = np.median(np.stack(colors[::max(1, len(colors) // 12)]), axis=0).max(axis=2)
    h, w = med.shape
    dark = (med < 20) & (act < 0.6)
    rows, cols = dark.mean(axis=1) > 0.97, dark.mean(axis=0) > 0.97
    y0 = next((i for i in range(h) if not rows[i]), 0)
    y1 = next((i for i in range(h - 1, -1, -1) if not rows[i]), h - 1)
    x0 = next((i for i in range(w) if not cols[i]), 0)
    x1 = next((i for i in range(w - 1, -1, -1) if not cols[i]), w - 1)
    if x1 - x0 < w * 0.3 or y1 - y0 < h * 0.3:
        return [0, 0, w, h]
    return [x0, y0, x1 - x0 + 1, y1 - y0 + 1]


def find_game(colors, grays, sw, sh, cam=None, edges=None):
    """Where the gameplay is, from what moves over the sampled frames.

    Returns {"windows": [{rect, motion}...] (game windows/screens smaller than the picture, best first),
    "content": the picture without black bars, "focus": [x, y] where the action mostly is} in source px,
    or None. The webcam, black bars and things that never move (overlays, frames) are left out; text that
    only changes now and then (a chat box) is too thin and patchy to count as a game window."""
    import cv2
    if len(grays) < 4:
        return None
    E = edges or Edges(colors)
    h, w = E.h, E.w
    s = w / sw
    act = activity(grays)
    content = _content(colors, act)
    a = cv2.blur(act, (5, 5))
    if cam:
        cx, cy, cw, ch = (int(round(v * s)) for v in cam)
        a[max(0, cy - 4):cy + ch + 4, max(0, cx - 4):cx + cw + 4] = 0
    thr = max(2.0, float(np.percentile(a[a > 0], 50)) * 0.5) if np.any(a > 0) else 2.0
    M = cv2.morphologyEx((a > thr).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    if M.sum() < w * h * 0.01:
        return {"windows": [], "content": _src(content, s, sw, sh), "focus": [sw / 2, sh / 2]}
    k = max(5, int(w * 0.05)) | 1
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(cv2.dilate(M, np.ones((k, k), np.uint8)), 8)
    boxes = [list(map(int, stats[i][:4])) for i in range(1, n) if stats[i][2] * stats[i][3] >= w * h * 0.04]
    merged = True
    while merged:            # boxes that overlap are one area (a game with a still sky between moving bits)
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                p, q = boxes[i], boxes[j]
                if p[0] < q[0] + q[2] and q[0] < p[0] + p[2] and p[1] < q[1] + q[3] and q[1] < p[1] + p[3]:
                    x0, y0 = min(p[0], q[0]), min(p[1], q[1])
                    boxes[i] = [x0, y0, max(p[0] + p[2], q[0] + q[2]) - x0, max(p[1] + p[3], q[1] + q[3]) - y0]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    wins = []
    for x, y, bw, bh in boxes:
        ys, xs = np.nonzero(M[y:y + bh, x:x + bw])
        if len(xs) < 20:
            continue
        core = (x + np.percentile(xs, 1), y + np.percentile(ys, 1),
                x + np.percentile(xs, 99), y + np.percentile(ys, 99))
        fill = len(xs) / max(1.0, (core[2] - core[0]) * (core[3] - core[1]))
        if fill < 0.12 or (core[3] - core[1]) > 2.2 * (core[2] - core[0]):
            continue         # patchy or a tall thin strip: chat text, an alert, a ticker - not the game
        res = E.snap(core, 0.85)
        r = res[0] if res else [int(core[0]), int(core[1]), int(core[2] - core[0]), int(core[3] - core[1])]
        r = _clip_to(r, content)
        motion = float(np.mean(act[r[1]:r[1] + r[3], r[0]:r[0] + r[2]]))
        wins.append({"rect": r, "motion": motion, "energy": motion * r[2] * r[3]})
    wins.sort(key=lambda g: -g["energy"])
    full = [g for g in wins if g["rect"][2] * g["rect"][3] >= content[2] * content[3] * 0.8]
    # where the action is: the middle of the movement in the main area (pulled half way to the middle of it)
    main = wins[0]["rect"] if wins else content
    sub = M[main[1]:main[1] + main[3], main[0]:main[0] + main[2]].astype(np.float32)
    if sub.sum() > 0:
        cols, rows = sub.sum(axis=0), sub.sum(axis=1)
        fx = main[0] + float(np.searchsorted(np.cumsum(cols), cols.sum() / 2))
        fy = main[1] + float(np.searchsorted(np.cumsum(rows), rows.sum() / 2))
    else:
        fx, fy = main[0] + main[2] / 2, main[1] + main[3] / 2
    focus = [((main[0] + main[2] / 2) + fx) / 2 / s, ((main[1] + main[3] / 2) + fy) / 2 / s]
    out = [g for g in wins if g not in full and g["rect"][2] * g["rect"][3] >= w * h * 0.06][:3]
    return {"windows": [{"rect": _src(g["rect"], s, sw, sh)} for g in out],
            "content": _src(content, s, sw, sh), "focus": [round(focus[0]), round(focus[1])]}


def _clip_to(r, area):
    x0, y0 = max(r[0], area[0]), max(r[1], area[1])
    x1, y1 = min(r[0] + r[2], area[0] + area[2]), min(r[1] + r[3], area[1] + area[3])
    return [x0, y0, max(8, x1 - x0), max(8, y1 - y0)]


def _src(r, s, sw, sh):
    return clamp_box([r[0] / s, r[1] / s, r[2] / s, r[3] / s], sw, sh)
