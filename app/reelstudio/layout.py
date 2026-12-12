"""Reel layouts: where the facecam and gameplay go on the 9:16 canvas, and the
crop boxes in the source clip that feed them."""

OUT_W, OUT_H = 1080, 1920

LAYOUTS = {
    "split_top": "Face on top, gameplay below",
    "cam_only": "Facecam only (full screen)",
    "split_bottom": "Gameplay on top, face below",
    "face_bubble": "Gameplay full screen, face bubble on top",
    "gameplay_only": "Gameplay only (no facecam)",
}
SPLITS = {0.25: "1/4 face (most gameplay)", 0.33: "1/3 face", 0.40: "2/5 face", 0.50: "Half and half",
          0.60: "3/5 face (most face)"}
GAME_MODES = {"crop": "Crop to fill (zoom in)", "fit_blur": "Show it all on a blurred background"}
CAPTION_POSITIONS = {
    "split": "On the split line",
    "lower": "Lower third",
    "upper": "Top of the gameplay",
    "center": "Middle of the screen",
}
BUBBLE = 560          # face bubble size (square, rounded corners)
BUBBLE_TOP = 150
BUBBLE_RADIUS = 70


def even(v):
    return max(2, int(round(v / 2.0)) * 2)


def panels(layout, ratio=0.4):
    """Return the canvas geometry for a layout.

    face/game: (x, y, w, h) on the 1080x1920 canvas, or None.
    split_y: the y of the face/game boundary (for captions)."""
    if layout in ("split_top", "split_bottom"):
        fh = even(OUT_H * ratio)
        gh = OUT_H - fh
        if layout == "split_top":
            return {"face": (0, 0, OUT_W, fh), "game": (0, fh, OUT_W, gh), "split_y": fh}
        return {"face": (0, gh, OUT_W, fh), "game": (0, 0, OUT_W, gh), "split_y": gh}
    if layout == "cam_only":
        return {"face": (0, 0, OUT_W, OUT_H), "game": None, "split_y": OUT_H // 2}
    if layout == "face_bubble":
        x = (OUT_W - BUBBLE) // 2
        return {"face": (x, BUBBLE_TOP, BUBBLE, BUBBLE), "game": (0, 0, OUT_W, OUT_H),
                "split_y": BUBBLE_TOP + BUBBLE}
    return {"face": None, "game": (0, 0, OUT_W, OUT_H), "split_y": OUT_H // 2}


# Lower captions stop here: below it TikTok/Shorts/Reels draw the caption text, buttons and progress bar.
LOWER_MAX = 1340


def caption_y(layout, ratio, pos):
    y = _caption_y(layout, ratio, pos)
    return min(y, LOWER_MAX) if pos not in ("split", "upper", "center") else y


def _caption_y(layout, ratio, pos):
    p = panels(layout, ratio)
    if pos == "center":
        return OUT_H // 2
    if layout == "cam_only":
        return {"upper": int(OUT_H * 0.22), "split": int(OUT_H * 0.62)}.get(pos, int(OUT_H * 0.74))
    gx, gy, gw, gh = p["game"]
    if layout == "split_top":
        if pos == "split":
            return p["split_y"]
        if pos == "upper":
            return gy + int(gh * 0.20)
        return gy + int(gh * 0.72)
    if layout == "split_bottom":
        if pos == "split":
            return p["split_y"]
        if pos == "upper":
            return int(gh * 0.20)
        return int(gh * 0.75)
    if layout == "face_bubble":
        if pos in ("split", "upper"):
            return p["split_y"] + 170
        return int(OUT_H * 0.72)
    # gameplay only
    if pos == "upper":
        return int(OUT_H * 0.25)
    if pos == "split":
        return OUT_H // 2
    return int(OUT_H * 0.72)


def clamp_box(box, src_w, src_h):
    x, y, w, h = box
    w = max(16, min(w, src_w))
    h = max(16, min(h, src_h))
    x = max(0, min(x, src_w - w))
    y = max(0, min(y, src_h - h))
    return [int(round(x)), int(round(y)), int(round(w)), int(round(h))]


def fit_aspect(box, aspect, src_w, src_h, mode="shrink"):
    """Make box have width/height == aspect, keeping its centre.
    mode 'shrink' cuts the longer side; 'grow' extends the shorter one."""
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    if mode == "area":          # same area, new shape (so switching layouts doesn't shrink the box)
        area = w * h
        w, h = (area * aspect) ** 0.5, (area / aspect) ** 0.5
    elif (w / h > aspect) == (mode == "shrink"):
        w = h * aspect
    else:
        h = w / aspect
    # never bigger than the frame
    if w > src_w:
        w = src_w
        h = w / aspect
    if h > src_h:
        h = src_h
        w = h * aspect
    return clamp_box([cx - w / 2, cy - h / 2, w, h], src_w, src_h)


def default_game_box(src_w, src_h, aspect, exclude=None, area=None, focus=None):
    """Full-height crop of the gameplay, centred, nudged away from the facecam.
    area: the part of the picture with the game in it (no black bars); focus: [x, y] where the action
    mostly is - the crop is centred there instead of on the middle (both optional, from face.analyse)."""
    ax, ay, aw, ah = area if area and area[2] > 16 and area[3] > 16 else (0, 0, src_w, src_h)
    h = ah
    w = h * aspect
    if w > aw:
        w = aw
        h = w / aspect
    cx = ax + aw / 2
    cy = ay + ah / 2
    if focus:
        cx = min(max(float(focus[0]), ax + w / 2), ax + aw - w / 2)
        cy = min(max(float(focus[1]), ay + h / 2), ay + ah - h / 2)
    if exclude:
        ex, ey, ew, eh = exclude
        left, right = cx - w / 2, cx + w / 2
        # facecam overlaps the crop: slide away from it if there's room
        if ex < right and ex + ew > left:
            if ex + ew / 2 < ax + aw / 2:
                cx = max(cx, ex + ew + w / 2)
            else:
                cx = min(cx, ex - w / 2)
            cx = min(max(cx, ax + w / 2), ax + aw - w / 2)
    return clamp_box([cx - w / 2, cy - h / 2, w, h], src_w, src_h)


def panel_aspect(layout, ratio, which):
    p = panels(layout, ratio)
    box = p.get(which)
    if not box:
        return None
    return box[2] / box[3]


# ---------------------------------------------------------------------------- chat overlay
CHAT_W = 0.42          # default width of the chat panel (share of the reel's width)
SAFE_X1 = OUT_W - 150  # TikTok / Shorts put their buttons down the right-hand side
SAFE_Y0, SAFE_Y1 = 150, 1300    # the app's top tabs; the caption text and progress bar at the bottom


def chat_panel(layout, ratio, aspect, caption_pos="split", place=None):
    """Where the chat goes on the 1080x1920 reel: (x, y, w, h), its shape kept (aspect = w / h of the chat box).

    place=[cx, cy, w] (shares of the reel, set by dragging it on the preview) puts it there; otherwise it goes
    on the gameplay, on the left, clear of the facecam, the captions and the app's buttons."""
    aspect = max(0.2, min(5.0, float(aspect or 1.0)))
    if place:
        cx, cy, wf = (float(v) for v in place)
        w = max(120.0, min(OUT_W, wf * OUT_W))
        h = w / aspect
        if h > OUT_H * 0.7:
            h = OUT_H * 0.7
            w = h * aspect
        x = min(max(cx * OUT_W - w / 2, 0), OUT_W - w)
        y = min(max(cy * OUT_H - h / 2, 0), OUT_H - h)
        return [even(x), even(y), even(w), even(h)]
    p = panels(layout, ratio)
    area = p["game"] or p["face"]
    ax0, ay0 = max(area[0], 36), max(area[1], SAFE_Y0)
    ax1, ay1 = min(area[0] + area[2], SAFE_X1), min(area[1] + area[3], SAFE_Y1)
    avoid = []
    cy = caption_y(layout, ratio, caption_pos)
    avoid.append((0, cy - 120, OUT_W, 240))
    if layout == "face_bubble":
        fx, fy, fw, fh = p["face"]
        avoid.append((fx - 20, fy - 20, fw + 40, fh + 40))

    def hits(r):
        return any(r[0] < a[0] + a[2] and a[0] < r[0] + r[2] and r[1] < a[1] + a[3] and a[1] < r[1] + r[3]
                   for a in avoid)

    w = OUT_W * CHAT_W
    for _ in range(6):
        h = w / aspect
        if h > OUT_H * 0.3:
            h = OUT_H * 0.3
            w = h * aspect
        ys = [ay0, ay1 - h] + [a[1] + a[3] + 16 for a in avoid] + [a[1] - h - 16 for a in avoid]
        for x in (ax0, ax1 - w):
            for y in sorted(ys):
                r = (x, y, w, h)
                if ax0 <= x and x + w <= ax1 + 1 and ay0 <= y and y + h <= ay1 + 1 and not hits(r):
                    return [even(x), even(y), even(w), even(h)]
        w *= 0.85
    h = w / aspect
    return [even(ax0), even(max(0, min(ay0, OUT_H - h))), even(w), even(h)]
