"""One clip = one project file (JSON) holding everything about how it's turned
into a reel: crop boxes, transcript, caption style, render and post status."""
import time
import uuid
from pathlib import Path

from . import face, ffmpeg_tools, paths
from .captions import SPEAKER_COLORS
from .layout import clamp_box, default_game_box, fit_aspect, panel_aspect
from .util import load_json, save_json


def new_project(src, settings):
    src = Path(src).resolve()
    info = ffmpeg_tools.probe(src)
    pid = uuid.uuid4().hex[:12]
    proj = {
        "id": pid,
        "source": str(src),
        "name": src.stem,
        "title": src.stem,
        "caption_text": "",
        "added": time.time(),
        "info": info,
        "trim": [0.0, None],
        "layout": {
            "type": settings.get("default_layout", "split_top"),
            "ratio": float(settings.get("default_split", 0.4)),
            "game_mode": settings.get("default_game_mode", "crop"),
            "face_box": None, "game_box": None,
            "face_track": None, "face_follow": False, "face_manual": False, "game_manual": False,
            "face_index": 0, "auto": True,
        },
        "cover_old_captions": False,  # captions already in the clip are left alone (never blurred)
        "edit": {k: v for k, v in (settings.get("default_edit") or {}).items() if k != "auto_cold_open"},
        "analysis": None,
        "transcript": None,
        "style_id": settings.get("default_style", "bold_pop"),
        "style_overrides": {},
        "caption_pos": settings.get("default_caption_pos", "split"),
        "captions_on": True,
        "status": {"face": "pending", "captions": "none", "render": "none"},
        "error": "",
        "output": "",
        "posts": [],
    }
    if info["width"] < info["height"] and proj["layout"]["type"] != "gameplay_only":
        # a vertical clip is usually already a phone/IRL video
        proj["layout"]["game_mode"] = "crop"
    refresh_boxes(proj)
    return proj


def path_for(pid):
    return paths.PROJECTS_DIR / f"{pid}.json"


def save(proj):
    save_json(path_for(proj["id"]), proj)


def load_all():
    out = []
    for p in sorted(paths.PROJECTS_DIR.glob("*.json")):
        d = load_json(p, None)
        if isinstance(d, dict) and d.get("id"):
            # anything left "running" by a crash is reset
            st = d.setdefault("status", {})
            busy = [k for k in ("face", "captions", "render") if st.get(k) in ("running", "queued")]
            if "face" in busy:
                st["face"] = "pending"
            if "captions" in busy:         # not failed: just never finished
                st["captions"] = "done" if d.get("transcript") else "none"
            if "render" in busy:
                st["render"] = "done" if d.get("output") and Path(d["output"]).exists() else "none"
            d["interrupted"] = busy        # the app carries on with these (App._recover_posts), then clears it
            if not d.get("old_captions_v2"):  # 1.5: burned-in captions are no longer blurred or cropped out
                d["cover_old_captions"] = False
                d["old_captions_v2"] = True
            out.append(d)
    out.sort(key=lambda d: d.get("added", 0))
    return out


def delete(pid):
    for suffix in ("", ".bak"):
        p = Path(str(path_for(pid)) + suffix)
        p.unlink(missing_ok=True)


def refresh_boxes(proj):
    """(Re)compute crop boxes for the current layout. Manual boxes are kept but
    re-shaped to the new panel aspect around their centre."""
    lay = proj["layout"]
    info = proj["info"]
    sw, sh = info["width"], info["height"]
    ltype, ratio = lay["type"], float(lay.get("ratio", 0.4))
    fa = panel_aspect(ltype, ratio, "face")
    ga = panel_aspect(ltype, ratio, "game")
    analysis = proj.get("analysis")
    # face
    if fa:
        if lay.get("face_manual") and lay.get("face_box"):
            lay["face_box"] = fit_aspect(lay["face_box"], fa, sw, sh, mode="area")
        else:
            box = face.face_crop(analysis, fa, sw, sh, lay.get("face_index", 0)) if analysis else None
            lay["face_box"] = box or (lay.get("face_box") and fit_aspect(lay["face_box"], fa, sw, sh)) \
                or face.placeholder_face_box(fa, sw, sh)
            tr = face.track_path(analysis, fa, sw, sh, lay.get("face_index", 0)) if analysis else None
            lay["face_track"] = list(tr) if tr else None
            lay["face_follow"] = bool(tr)
    avoid = lay_avoid(proj)
    if fa and lay.get("face_box") and avoid and not lay.get("face_manual"):
        lay["face_box"] = _dodge_face(lay["face_box"], avoid, analysis, lay.get("face_index", 0), sw, sh)
    if fa and lay.get("face_box") and not lay.get("face_manual"):
        lay["face_box"] = _clear_of_panels(lay["face_box"], analysis, lay.get("face_index", 0), sw, sh)
    # gameplay
    if not ga:
        return proj
    exclude = None
    if analysis and analysis.get("cam_rect"):
        exclude = analysis["cam_rect"]
    elif analysis and analysis.get("main") and analysis["main"].get("static"):
        exclude = analysis["main"]["box"]
    region = region_of(proj)
    if region and not lay.get("game_manual"):
        lay["game_box"], mode = region_box(region["rect"], ga, sw, sh)
        if lay.get("region_mode_auto", True):
            lay["game_mode"] = mode
        return proj
    if lay.get("game_mode") == "fit_blur":
        if not (lay.get("game_manual") and lay.get("game_box")):
            lay["game_box"] = [0, 0, sw, sh]
    else:
        if lay.get("game_manual") and lay.get("game_box"):
            lay["game_box"] = fit_aspect(lay["game_box"], ga, sw, sh, mode="area")
        else:
            g = (analysis or {}).get("game") or {}
            lay["game_box"] = default_game_box(sw, sh, ga, exclude if fa else None, g.get("content"), g.get("focus"))
            if avoid:
                lay["game_box"] = _dodge_game(lay["game_box"], avoid, ga, sw, sh)
    return proj


def face_scanned(proj):
    """True once the face search has run (the analysis can also hold just the chat search)."""
    return "faces" in (proj.get("analysis") or {})


def region_of(proj):
    """The panel chosen for the bottom pane (None = automatic crop)."""
    idx = proj["layout"].get("game_region")
    regs = (proj.get("analysis") or {}).get("regions") or []
    if idx is None or not isinstance(idx, int) or idx >= len(regs):
        return None
    return regs[idx]


def region_box(rect, aspect, sw, sh):
    """Box for showing a panel in the bottom pane. Crops inside the panel when that
    keeps most of it; otherwise shows the whole panel on a blurred background."""
    x, y, w, h = rect
    if w / h > aspect:
        cw, ch = h * aspect, h
    else:
        cw, ch = w, w / aspect
    if (cw * ch) / (w * h) >= 0.65:
        return clamp_box([x + (w - cw) / 2, y + (h - ch) / 2 if w / h > aspect else y, cw, ch], sw, sh), "crop"
    return clamp_box([x, y, w, h], sw, sh), "fit_blur"


def lay_avoid(proj):
    """Captions already burned into the clip (to keep out of the crops and blur over)."""
    if not proj.get("cover_old_captions", False):
        return None
    if proj.get("cover_rect"):
        return proj["cover_rect"]
    a = proj.get("analysis") or {}
    return a.get("burned_captions")


def _overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def _dodge_face(box, avoid, analysis, idx, sw, sh):
    """Slide the face crop up (or down) so old captions aren't in it, as long as
    the face itself stays inside the crop."""
    if not _overlap(box, avoid):
        return box
    x, y, w, h = box
    faces = (analysis or {}).get("faces") or []
    fy0 = fy1 = None
    if faces:
        f = faces[min(idx, len(faces) - 1)]["box"]
        fy0, fy1 = f[1] - f[3] * 0.25, f[1] + f[3] * 1.1
    for ny in (avoid[1] - h, avoid[1] + avoid[3]):
        ny = max(0, min(ny, sh - h))
        cand = [x, ny, w, h]
        if _overlap(cand, avoid):
            continue
        if fy0 is None or (ny <= fy0 and ny + h >= fy1):
            return clamp_box(cand, sw, sh)
    return box


def _clear_of_panels(box, analysis, idx, sw, sh):
    """Slide the face crop sideways so it doesn't pull in a browser/picture panel
    next to the webcam, as long as the face stays fully inside."""
    regs = [r for r in (analysis or {}).get("regions") or [] if r.get("kind") != "cam"]
    faces = (analysis or {}).get("faces") or []
    if not regs or not faces:
        return box
    fx, fy, fw, fh = faces[min(idx, len(faces) - 1)]["box"]
    x, y, w, h = box
    for r in regs:
        rx, ry, rw, rh = r["rect"]
        if not _overlap([x, y, w, h], r["rect"]):
            continue
        if rx > fx + fw:                       # panel is to the right of the face
            nx = rx - w
            if nx <= fx - fw * 0.15:
                x = max(0, nx)
        elif rx + rw < fx:                     # panel is to the left
            nx = rx + rw
            if nx + w >= fx + fw * 1.15:
                x = min(sw - w, nx)
    return clamp_box([x, y, w, h], sw, sh)


def _dodge_game(box, avoid, aspect, sw, sh):
    """If old captions sit along the bottom of the gameplay crop, crop just above
    them (a small zoom) instead of showing them blurred."""
    if not _overlap(box, avoid):
        return box
    x, y, w, h = box
    ay = avoid[1]
    if ay < sh * 0.7:
        return box
    nh = ay - y
    if nh < h * 0.78:
        return box
    nw = nh * aspect
    cx = x + w / 2
    return clamp_box([cx - nw / 2, y, nw, nh], sw, sh)


def auto_layout(proj):
    """Pick the layout that suits what's in the clip."""
    lay = proj["layout"]
    if not lay.get("auto", True):
        return proj
    info = proj["info"]
    sw, sh = info["width"], info["height"]
    a = proj.get("analysis") or {}
    faces = a.get("faces") or []
    main = faces[0] if faces else None
    if sw / sh < 0.8:
        # already vertical: keep the whole frame
        lay["type"] = "gameplay_only"
        lay["game_mode"] = "crop"
        proj["caption_pos"] = "lower"
    elif not main:
        lay["type"] = "gameplay_only"
        proj["caption_pos"] = "lower"
    elif a.get("cam_rect") or any(r.get("pickable") and not r.get("static") for r in a.get("regions") or []):
        lay["type"] = "split_top"
        proj["caption_pos"] = "split"
    elif main["box"][3] > sh * 0.16:
        # a big face and no webcam box around it: the camera IS the video
        lay["type"] = "cam_only"
        proj["caption_pos"] = "lower"
    else:
        lay["type"] = "split_top"
        proj["caption_pos"] = "split"
    # several panels next to the webcam: show the best one in the bottom pane
    picks = [i for i, r in enumerate(a.get("regions") or []) if r.get("pickable") and not r.get("static")]
    lay["game_region"] = picks[0] if (picks and lay["type"] != "gameplay_only" and sw / sh >= 0.8) else None
    return proj


def set_transcript(proj, words, language="", engine=""):
    """Store words; number speakers S1.. in order of first appearance and keep
    names/colours the user already gave (matched by order)."""
    order = []
    for w in words:
        s = w.get("spk") or "S1"
        if s not in order:
            order.append(s)
    remap = {old: f"S{i + 1}" for i, old in enumerate(order)}
    for w in words:
        w["spk"] = remap.get(w.get("spk") or "S1", "S1")
    old = ((proj.get("transcript") or {}).get("speakers")) or {}
    speakers = {}
    for i in range(max(1, len(order))):
        sid = f"S{i + 1}"
        prev = old.get(sid) or {}
        speakers[sid] = {"name": prev.get("name") or f"Speaker {i + 1}",
                         "color": prev.get("color") or SPEAKER_COLORS[i % len(SPEAKER_COLORS)]}
    proj["transcript"] = {"words": words, "speakers": speakers, "language": language,
                          "engine": engine, "time": time.time()}
    return proj


def transcript_lines(proj, gap=0.9):
    """Group words into editable lines (same speaker, no long pause, sentence end)."""
    words = (proj.get("transcript") or {}).get("words") or []
    lines, cur = [], []
    for i, w in enumerate(words):
        if cur:
            prev = words[cur[-1]]
            if (w.get("spk") != prev.get("spk") or float(w["s"]) - float(prev["e"]) > gap
                    or len(cur) >= 14 or prev.get("w", "").rstrip().endswith((".", "?", "!"))):
                lines.append(cur)
                cur = []
        cur.append(i)
    if cur:
        lines.append(cur)
    return lines


def edit_line(proj, idxs, new_text, new_spk=None):
    """Replace the words of one line with new text, keeping its timing.
    Same word count keeps each word's timing; otherwise times are spread by length."""
    words = proj["transcript"]["words"]
    old = [words[i] for i in idxs]
    s0, e0 = float(old[0]["s"]), float(old[-1]["e"])
    spk = new_spk or old[0].get("spk") or "S1"
    toks = new_text.split()
    if not toks:
        new = []
    elif len(toks) == len(old):
        new = [dict(o, w=t, spk=spk) for o, t in zip(old, toks)]
    else:
        total = sum(len(t) + 1 for t in toks)
        new, t = [], s0
        for tok in toks:
            d = (e0 - s0) * (len(tok) + 1) / total
            new.append({"w": tok, "s": round(t, 3), "e": round(t + d * 0.92, 3), "spk": spk})
            t += d
    proj["transcript"]["words"] = words[:idxs[0]] + new + words[idxs[-1] + 1:]
    if new_spk and new_spk not in proj["transcript"]["speakers"]:
        n = len(proj["transcript"]["speakers"])
        proj["transcript"]["speakers"][new_spk] = {"name": f"Speaker {n + 1}",
                                                   "color": SPEAKER_COLORS[n % len(SPEAKER_COLORS)]}
    return proj
