"""Finds the separate panels in a stream layout (webcam, a shared image, a browser
window, gameplay...) so you can pick which one goes in the bottom pane.

Works on a median frame of the clip (moving things blur out, panel borders stay)
plus how much each pixel changes over time. A panel border is a long straight
line where the colour changes on either side; each panel is a rectangle whose four
sides all sit on such lines (or the frame edge)."""
import numpy as np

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


def _kind(med, var, rect, face_boxes_small):
    """Guess what a panel is. Web pages are low-colour with lots of horizontal
    structure (text lines, rows, bars); pictures are colourful and still; gameplay moves."""
    x, y, w, h = rect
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


def find_regions(colors, grays, sw, sh, faces=None):
    """colors: list of small BGR frames (same size). Returns regions as dicts
    {rect (source px), kind, label, motion} sorted best-for-bottom-pane first."""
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
    keep = [r for r in keep if r[2] * r[3] >= w * h * 0.08]
    out = []
    for r in keep:
        kind, motion = _kind(med, var, r, fsmall)
        src = [int(round(r[0] / s)), int(round(r[1] / s)), int(round(r[2] / s)), int(round(r[3] / s))]
        out.append({"rect": src, "kind": kind, "motion": round(motion, 1)})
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
        out.sort(key=lambda r: (odd_shape(r), r["static"], rank[r["kind"]], -r["motion"],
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
