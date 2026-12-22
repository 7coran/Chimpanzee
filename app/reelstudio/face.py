"""Finds the facecam in a gaming clip.

1. Decode the clip at a few frames per second (one FFmpeg pass, GPU-decoded when
   possible) and run the YuNet face detector on every sampled frame.
2. Group the detections by position; the biggest group is the streamer's face.
3. If the face stays put, it's a webcam overlay: look for the overlay's border
   (edges that stay still while the gameplay around them changes) and crop
   inside it. If the face moves around, build a smooth tracking path instead.
"""
import math
import subprocess

import numpy as np

from . import ffmpeg_tools, paths
from .layout import clamp_box, fit_aspect
from .util import Cancelled, log

MODEL = paths.MODELS_DIR / "face_detection_yunet_2023mar.onnx"
ANALYSE_FPS = 4.0


def _frames(src, info, width, fps, start=0.0, end=None):
    """Yield (t, rgb uint8 frame) from one ffmpeg decode."""
    w = min(width, info["width"])
    h = int(round(info["height"] * w / info["width"] / 2)) * 2
    args = [ffmpeg_tools.ffmpeg(), "-hide_banner", "-loglevel", "error"]
    if start:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", str(src)]
    if end:
        args += ["-t", f"{end - start:.3f}"]
    args += ["-an", "-vf", f"fps={fps},scale={w}:{h}:flags=area", "-f", "rawvideo",
             "-pix_fmt", "bgr24", "-"]
    proc = subprocess.Popen([str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000 if paths.IS_WINDOWS else 0)
    size = w * h * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield start + i / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        proc.kill()
        proc.wait()


def _detector(w, h):
    import cv2
    return cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), 0.62, 0.3, 50)


def analyse(src, info, progress=None, cancel=None):
    """Return a dict describing where faces are. Coordinates are source pixels."""
    import cv2
    sw, sh = info["width"], info["height"]
    aw = min(1280, sw)
    scale = sw / aw
    dur = max(0.5, info.get("duration") or 1)
    fps = ANALYSE_FPS if dur <= 240 else max(0.5, 960 / dur)
    det = None
    samples = []          # (t, [ (x,y,w,h,score) ... ]) in source px
    gx_frames, gy_frames, grays, colors = [], [], [], []
    edge_every = max(1, int(round((dur * fps) / 48)))
    text_heat = None
    prev_text = None
    n_text = 0
    n_expected = max(1, int(dur * fps))
    for i, (t, frame) in enumerate(_frames(src, info, aw, fps)):
        if cancel and cancel.cancelled:
            raise Cancelled()
        fh, fw = frame.shape[:2]
        if det is None:
            det = _detector(fw, fh)
        _, faces = det.detect(frame)
        found = []
        if faces is not None:
            for f in faces:
                x, y, w, h = (float(v) * scale for v in f[:4])
                found.append((x, y, w, h, float(f[-1])))
        samples.append((t, found))
        small = cv2.resize(frame, (640, int(640 * fh / fw)), interpolation=cv2.INTER_AREA)
        tm = _text_mask(small)
        if prev_text is not None:
            changed = cv2.bitwise_xor(tm, prev_text)
            text_heat = changed.astype(np.float32) / 255 if text_heat is None else text_heat + changed / 255.0
            n_text += 1
        prev_text = tm
        if i % edge_every == 0:
            g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            gx_frames.append(cv2.convertScaleAbs(cv2.Sobel(g, cv2.CV_16S, 1, 0, ksize=3)))
            gy_frames.append(cv2.convertScaleAbs(cv2.Sobel(g, cv2.CV_16S, 0, 1, ksize=3)))
            grays.append(g)
            colors.append(small)
        if progress and i % 8 == 0:
            progress(min(0.95, i / n_expected), "Looking for the facecam…")
    result = {"faces": [], "main": None, "cam_rect": None, "samples": len(samples),
              "size": [sw, sh], "burned_captions": None}
    if text_heat is not None and n_text >= 4:
        try:
            result["burned_captions"] = _find_burned_captions(text_heat / n_text, sw, sh)
        except Exception as e:
            log.warning("Caption search failed: %s", e)
    clusters = _cluster(samples)
    edges = None
    if len(colors) >= 4:
        try:
            from .regions import Edges
            edges = Edges(colors)
        except Exception as e:
            log.warning("Border search failed: %s", e)
    if not clusters:
        result["game"] = _game(colors, grays, sw, sh, None, edges)
        try:
            from .regions import find_regions
            result["regions"] = find_regions(colors, grays, sw, sh, [], result["game"], edges)
        except Exception:
            result["regions"] = []
        return result
    total = len(samples)
    for c in clusters[:6]:
        boxes = np.array([d[:4] for _, d in c["hits"]])
        med = np.median(boxes, axis=0)
        centers = boxes[:, :2] + boxes[:, 2:] / 2
        spread = float(np.mean(np.std(centers, axis=0))) / max(1.0, med[2])
        entry = {
            "box": [float(v) for v in med],
            "presence": len(c["hits"]) / max(1, total),
            "score": c["score"],
            "static": bool(spread < 0.25),
            "track": _track(c["hits"], samples, sw, sh) if spread >= 0.25 else None,
        }
        result["faces"].append(entry)
    result["faces"] = _merge_faces(result["faces"])[:3]
    result["main"] = result["faces"][0]
    if result["main"]["static"] and gx_frames:
        try:
            from .regions import find_cam
            result["cam_rect"] = find_cam(colors, result["main"]["box"], sw, sh, edges) if edges else None
        except Exception as e:  # never fatal
            log.warning("Webcam border search failed: %s", e)
        if not result["cam_rect"]:
            try:
                result["cam_rect"] = _find_overlay(result["main"]["box"], gx_frames, gy_frames, grays, sw, sh)
            except Exception as e:  # never fatal
                log.warning("Overlay search failed: %s", e)
    result["game"] = _game(colors, grays, sw, sh, result["cam_rect"], edges)
    try:
        from .regions import find_regions
        result["regions"] = find_regions(colors, grays, sw, sh, result["faces"], result["game"], edges,
                                         result["cam_rect"])
    except Exception as e:
        log.warning("Panel search failed: %s", e)
        result["regions"] = []
    log.info("Face analysis: %d samples, %d clusters, main=%s, cam=%s", total, len(clusters),
             result["main"]["box"], result["cam_rect"])
    return result


def _game(colors, grays, sw, sh, cam, edges):
    """Where the gameplay is (see regions.find_game), or None. Never fatal."""
    try:
        from .regions import find_game
        return find_game(colors, grays, sw, sh, cam, edges)
    except Exception as e:
        log.warning("Gameplay search failed: %s", e)
        return None


def _merge_faces(faces):
    """A face that stays put can be found as several tracks (the detector misses it for a while in between):
    one face in one place is one entry, so picking 'the other face' never picks the same one again."""
    out = []
    for f in faces:
        same = next((o for o in out if o["static"] and f["static"] and _iou(o["box"], f["box"]) > 0.4), None)
        if same:
            same["presence"] = min(1.0, same["presence"] + f["presence"])
            same["score"] += f["score"]
        else:
            out.append(f)
    return out


def _iou(a, b):
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / max(1e-6, a[2] * a[3] + b[2] * b[3] - inter)


def _text_mask(small):
    """Pixels that look like caption text: near-white with a dark outline/shadow next to them."""
    import cv2
    b, g, r = cv2.split(small)
    mx = cv2.max(cv2.max(b, g), r)
    mn = cv2.min(cv2.min(b, g), r)
    white = cv2.inRange(mn, 205, 255) & cv2.inRange(cv2.subtract(mx, mn), 0, 45)
    dark = cv2.inRange(mx, 0, 70)
    near_dark = cv2.dilate(dark, np.ones((5, 5), np.uint8))
    return cv2.bitwise_and(white, near_dark)


def _find_burned_captions(heat, sw, sh):
    """Captions already burned into the clip show up as centred text that keeps
    changing in the same horizontal band. Returns [x, y, w, h] in source px or None.
    (Static HUD text doesn't change; chat overlays aren't centred.)"""
    import cv2
    h, w = heat.shape
    heat = cv2.GaussianBlur(heat, (0, 0), 1.5)
    centre = heat[:, int(w * 0.3):int(w * 0.7)]
    rows = centre.mean(axis=1)
    peak = float(rows.max())
    if peak < 0.012:
        return None
    on = rows > peak * 0.30
    # bridge small gaps (between the top and bottom of letters, or two caption lines)
    gap = max(2, int(h * 0.02))
    idx = np.where(on)[0]
    for a, b in zip(idx[:-1], idx[1:]):
        if 1 < b - a <= gap:
            on[a:b] = True
    # largest contiguous band of "on" rows
    best, cur = None, None
    for y, v in enumerate(on):
        if v:
            cur = [y, y] if cur is None else [cur[0], y]
        elif cur:
            if best is None or (cur[1] - cur[0]) > (best[1] - best[0]):
                best = cur
            cur = None
    if cur and (best is None or (cur[1] - cur[0]) > (best[1] - best[0])):
        best = cur
    if not best:
        return None
    y0, y1 = best
    if (y1 - y0) < h * 0.012 or (y1 - y0) > h * 0.35:
        return None
    cols = heat[y0:y1 + 1].mean(axis=0)
    cpeak = float(cols.max())
    xs = np.where(cols > cpeak * 0.12)[0]
    if len(xs) == 0:
        return None
    x0, x1 = int(xs.min()), int(xs.max())
    mid = (x0 + x1) / 2
    if abs(mid - w / 2) > w * 0.15 or (x1 - x0) < w * 0.12:
        return None           # not centred: probably a chat box or HUD
    pad_x, pad_y = w * 0.03, (y1 - y0) * 0.35 + h * 0.01
    sx, sy = sw / w, sh / h
    return clamp_box([(x0 - pad_x) * sx, (y0 - pad_y) * sy, (x1 - x0 + 2 * pad_x) * sx,
                      (y1 - y0 + 2 * pad_y) * sy], sw, sh)


def _cluster(samples):
    """Link detections into face tracks: each detection joins the track whose
    most recent position is nearest (so a face that moves still stays one track)."""
    clusters = []
    for t, found in samples:
        taken = set()
        for d in sorted(found, key=lambda d: -d[4]):
            x, y, w, h, s = d
            cx, cy = x + w / 2, y + h / 2
            best = None
            for ci, c in enumerate(clusters):
                if ci in taken or t - c["lt"] > 1.5:
                    continue
                dist = math.hypot(cx - c["lx"], cy - c["ly"])
                if dist < max(w, c["w"]) * 1.6 and (best is None or dist < best[0]):
                    best = (dist, ci)
            if best:
                c = clusters[best[1]]
                taken.add(best[1])
                c["hits"].append((t, d))
                c["lx"], c["ly"], c["lt"] = cx, cy, t
                c["w"] += (w - c["w"]) / len(c["hits"])
                c["score"] += s
            else:
                clusters.append({"lx": cx, "ly": cy, "lt": t, "w": w, "hits": [(t, d)], "score": s})
                taken.add(len(clusters) - 1)
    for c in clusters:
        # weight: how often it's there, how confident, a little bonus for size
        c["rank"] = c["score"] * (1 + min(c["w"], 300) / 600)
    clusters.sort(key=lambda c: c["rank"], reverse=True)
    return [c for c in clusters if len(c["hits"]) >= 2]


def _track(hits, samples, sw, sh):
    """Smoothed face-centre path [[t, cx, cy, size], ...] for a moving face."""
    by_t = {}
    for t, d in hits:
        prev = by_t.get(t)
        if prev is None or d[4] > prev[4]:
            by_t[t] = d
    times = [t for t, _ in samples]
    pts = []
    last = None
    for t in times:
        d = by_t.get(t)
        if d:
            last = (d[0] + d[2] / 2, d[1] + d[3] / 2, d[3])
        if last:
            pts.append([t, *last])
    if not pts:
        return None
    # fill the start with the first known position
    first_t = pts[0][0]
    pts = [[t, *pts[0][1:]] for t in times if t < first_t] + pts
    arr = np.array(pts, dtype=float)
    # gaussian smoothing over ~0.8 s
    sigma = max(1.0, 0.8 * ANALYSE_FPS)
    k = np.arange(-3 * int(sigma), 3 * int(sigma) + 1)
    kern = np.exp(-(k ** 2) / (2 * sigma ** 2))
    kern /= kern.sum()
    for col in (1, 2, 3):
        padded = np.pad(arr[:, col], (len(k) // 2, len(k) // 2), mode="edge")
        arr[:, col] = np.convolve(padded, kern, mode="valid")[: len(arr)]
    return [[round(a, 3) for a in row] for row in arr.tolist()]


def _find_overlay(face_box, gx_frames, gy_frames, grays, sw, sh):
    """Find the webcam overlay rectangle around a static face.

    A side of the overlay is a straight line that stays an edge for most of the
    clip, usually with a different amount of movement on each side of it (the
    gameplay changes in a different way from the webcam picture). Each side picks
    its strongest such line; the user can always drag the box if it's wrong."""
    gx = np.percentile(np.stack(gx_frames), 30, axis=0).astype(np.float32)
    gy = np.percentile(np.stack(gy_frames), 30, axis=0).astype(np.float32)
    var = np.std(np.stack(grays).astype(np.float32), axis=0) if len(grays) >= 3 else None
    eh, ew = gx.shape
    s = ew / sw
    fx, fy, fw, fh = (v * s for v in face_box)
    thr = 40.0
    band = 8

    def cov_col(x, y0, y1):
        y0, y1 = max(0, int(y0)), min(eh, int(y1))
        if y1 <= y0 or not (0 <= x < ew):
            return 0.0
        return float(np.mean(gx[y0:y1, x] > thr))

    def cov_row(y, x0, x1):
        x0, x1 = max(0, int(x0)), min(ew, int(x1))
        if x1 <= x0 or not (0 <= y < eh):
            return 0.0
        return float(np.mean(gy[y, x0:x1] > thr))

    def step_col(x, y0, y1, outward):
        if var is None:
            return 2.0
        y0, y1 = max(0, int(y0)), min(eh, int(y1))
        a = var[y0:y1, max(0, x - band):x]
        b = var[y0:y1, x + 1:min(ew, x + 1 + band)]
        if a.size == 0 or b.size == 0:
            return 0.0
        ma, mb = float(np.mean(a)), float(np.mean(b))
        return (max(ma, mb) + 1.0) / (min(ma, mb) + 1.0)

    def step_row(y, x0, x1, outward):
        if var is None:
            return 2.0
        x0, x1 = max(0, int(x0)), min(ew, int(x1))
        a = var[max(0, y - band):y, x0:x1]
        b = var[y + 1:min(eh, y + 1 + band), x0:x1]
        if a.size == 0 or b.size == 0:
            return 0.0
        ma, mb = float(np.mean(a)), float(np.mean(b))
        return (max(ma, mb) + 1.0) / (min(ma, mb) + 1.0)

    def best(cands, cov, step):
        # strongest "still line with moving gameplay outside it" wins
        scored = []
        for v in cands:
            c = cov(v)
            r = step(v)
            if (c > 0.5 and r >= 1.15) or c >= 0.85:
                scored.append((c * min(r, 4.0), v))
            elif r >= 3.0:
                # no visible border, but the movement changes sharply here (a still
                # webcam next to moving gameplay)
                scored.append((0.45 * min(r, 6.0), v))
        return max(scored)[1] if scored else None

    reach = 4.5
    ys0, ys1 = fy - fh * 0.5, fy + fh * 1.5
    left = best(range(int(fx) - 2, max(0, int(fx - fw * reach)), -1),
                lambda x: cov_col(x, ys0, ys1), lambda x: step_col(x, ys0, ys1, -1))
    right = best(range(int(fx + fw) + 2, min(ew - 1, int(fx + fw * (1 + reach)))),
                 lambda x: cov_col(x, ys0, ys1), lambda x: step_col(x, ys0, ys1, +1))
    # a side can also be the edge of the frame
    if left is None and fx < fw * reach:
        left = 0
    if right is None and (ew - fx - fw) < fw * reach:
        right = ew - 1
    if left is None or right is None:
        return None
    xs0, xs1 = left + 2, right - 2
    top = best(range(int(fy) - 2, max(0, int(fy - fh * reach)), -1),
               lambda y: cov_row(y, xs0, xs1), lambda y: step_row(y, xs0, xs1, -1))
    bottom = best(range(int(fy + fh) + 2, min(eh - 1, int(fy + fh * (1 + reach)))),
                  lambda y: cov_row(y, xs0, xs1), lambda y: step_row(y, xs0, xs1, +1))
    if top is None and fy < fh * reach:
        top = 0
    if bottom is None and (eh - fy - fh) < fh * reach:
        bottom = eh - 1
    if top is None or bottom is None:
        return None
    w, h = right - left, bottom - top
    if w < fw * 1.3 or h < fh * 1.3 or w * h > ew * eh * 0.6:
        return None
    if not (0.45 < w / h < 2.6):
        return None
    inset_x, inset_y = max(2, w * 0.012), max(2, h * 0.012)
    rect = [(left + inset_x) / s, (top + inset_y) / s, (w - 2 * inset_x) / s, (h - 2 * inset_y) / s]
    return clamp_box(rect, sw, sh)


def face_crop(analysis, aspect, sw, sh, face_index=0, tightness=1.0):
    """Static crop box (source px) for the face panel, or None if no face."""
    if not analysis or not analysis.get("faces"):
        return None
    face = analysis["faces"][min(face_index, len(analysis["faces"]) - 1)]
    fx, fy, fw, fh = face["box"]
    fcx, fcy = fx + fw / 2, fy + fh / 2
    cam = analysis.get("cam_rect") if face_index == 0 else None
    if cam:
        cx0, cy0, cw, ch = cam
        if cw / ch > aspect:     # cam is wider: cut the sides, follow the face
            w, h = ch * aspect, ch
            x = min(max(fcx - w / 2, cx0), cx0 + cw - w)
            y = cy0
        else:                    # cam is taller: cut top/bottom, face ~40% down
            w, h = cw, cw / aspect
            x = cx0
            y = min(max(fcy - h * 0.42, cy0), cy0 + ch - h)
        return clamp_box([x, y, w, h], sw, sh)
    # no overlay border found
    if aspect < 0.8:
        # tall panel (facecam-only reel): use the full height, centred on the face
        h = min(sh / max(1.0, tightness), sw / aspect)
        w = h * aspect
        return clamp_box([fcx - w / 2, (sh - h) / 2, w, h], sw, sh)
    # head-and-shoulders framing around the face
    h = fh * 3.0 / max(0.4, tightness)
    w = h * aspect
    box = [fcx - w / 2, fcy - h * 0.42, w, h]
    box = fit_aspect(box, aspect, sw, sh)
    return clamp_box(box, sw, sh)


def track_path(analysis, aspect, sw, sh, face_index=0, tightness=1.0):
    """For a moving face: (w, h, [[t, x, y], ...]) crop path, else None."""
    if not analysis or not analysis.get("faces"):
        return None
    face = analysis["faces"][min(face_index, len(analysis["faces"]) - 1)]
    tr = face.get("track")
    if not tr:
        return None
    size = float(np.median([p[3] for p in tr]))
    h = min(sh, size * 3.0 / max(0.4, tightness))
    w = h * aspect
    if w > sw:
        w = sw
        h = w / aspect
    path = []
    for t, cx, cy, _ in tr:
        x = min(max(cx - w / 2, 0), sw - w)
        y = min(max(cy - h * 0.42, 0), sh - h)
        path.append([round(t, 3), int(x), int(y)])
    return int(w), int(h), path


def placeholder_face_box(aspect, sw, sh):
    """Where to put the face box when nothing was detected (user drags it)."""
    h = min(sh * 0.3, sw / aspect)          # (a wide panel on a vertical clip: the shape matters most)
    w = h * aspect
    return clamp_box([sw * 0.02, sh * 0.68 - h * 0.5, w, h], sw, sh)
