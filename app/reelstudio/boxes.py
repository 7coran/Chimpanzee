"""The face (yellow) and gameplay (blue) boxes a clip could use - every face and game window the detector
found - and quick ways to pick one or swap the two, for Review. Picking works the way Edit's controls do
(face_index / game_region / manual boxes), so Edit shows the same choice afterwards."""
import json
import os
import re
import time

from . import chat as chatmod, face as facemod, project as projmod
from .layout import clamp_box, default_game_box, fit_aspect, panel_aspect

KIND_WORDS = {"video": "Gameplay", "browser": "Web page", "image": "Picture", "panel": "Panel"}


def _aspects(p):
    lay = p["layout"]
    ratio = float(lay.get("ratio", 0.4))
    return panel_aspect(lay["type"], ratio, "face"), panel_aspect(lay["type"], ratio, "game")


def _inside(a, b):
    """Share of rectangle b that's inside rectangle a."""
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, b[2] * b[3])


def _same(a, b, tol=0.06):
    return a and b and all(abs(float(x) - float(y)) <= tol * max(float(a[2]), float(a[3]), 1) for x, y in zip(a, b))


def choices(p):
    """{"face": [...], "game": [...], "face_on", "game_on", "swap", "swapped"}. Each choice: key, rect (the part
    of the clip it shows, source px) and label. The one in use is face_on / game_on ('hand' = a box set by
    hand that isn't one of the found ones). Empty lists when the clip hasn't been looked at yet."""
    lay, info = p["layout"], p["info"]
    an = p.get("analysis") or {}
    sw, sh = info["width"], info["height"]
    fa, ga = _aspects(p)
    faces, games = [], []
    for i, f in enumerate((an.get("faces") or [])[:3]):
        r = facemod.face_crop(an, fa or 0.9, sw, sh, i)
        if r:
            faces.append({"key": f"f{i}", "rect": r, "label": ("Webcam" if i == 0 and an.get("cam_rect") else
                                                                f"Face {i + 1}")})
    regs = an.get("regions") or []
    for i, r in enumerate(regs):
        if r.get("kind") == "cam" or not r.get("pickable", True):
            continue
        seen = [regs[int(g["key"][1:])]["rect"] for g in games]
        if any(_inside(q, r["rect"]) > 0.7 or _inside(r["rect"], q) > 0.7 for q in seen):
            continue          # the same window found twice (or a bit of one): once is enough
        games.append({"key": f"r{i}", "rect": list(r["rect"]),
                      "label": KIND_WORDS.get(r.get("kind"), "Panel") + (" (not moving)" if r.get("static") else "")})
        if len(games) >= 4:
            break
    g = an.get("game") or {}
    exclude = an.get("cam_rect") or ((an.get("main") or {}).get("static") and (an.get("main") or {}).get("box"))
    auto = [0, 0, sw, sh] if lay.get("game_mode") == "fit_blur" else \
        default_game_box(sw, sh, ga or 0.94, exclude if fa else None, g.get("content"), g.get("focus"))
    games.append({"key": "auto", "rect": auto, "label": "Whole picture" if not games else "Automatic"})

    face_on = None
    if fa:
        if lay.get("face_manual"):
            face_on = next((c["key"] for c in faces if _same(c["rect"], lay.get("face_box"))), "hand")
        elif faces:
            face_on = f"f{min(int(lay.get('face_index') or 0), len(faces) - 1)}"
    game_on = None
    if ga:
        if lay.get("game_manual"):
            game_on = "hand"
        elif lay.get("game_region") is not None and any(c["key"] == f"r{lay['game_region']}" for c in games):
            game_on = f"r{lay['game_region']}"
        elif lay.get("game_region") is None:
            game_on = "auto"
        else:
            game_on = "hand"
    if face_on == "hand" and lay.get("face_box"):
        faces.insert(0, {"key": "hand", "rect": list(lay["face_box"]), "label": "Your box"})
    if game_on == "hand" and lay.get("game_box"):
        games.insert(0, {"key": "hand", "rect": list(lay["game_box"]), "label": "Your box"})
    # a one-panel layout still offers the other kind: picking one makes it face-on-top + gameplay (as Edit does)
    one = lay["type"] in ("cam_only", "gameplay_only")
    return {"face": faces if fa or one else [], "game": games if ga or one else [],
            "face_on": face_on, "game_on": game_on,
            "swap": bool(fa and ga and lay.get("face_box") and lay.get("game_box")),
            "swapped": bool(lay.get("swap_back")), "w": sw, "h": sh, "chat": chat_choice(p)}


def chat_choice(p):
    """The stream chat for Review: {"rect": the part of the clip shown, or None when there's no chat, "on",
    "auto": following the clip's look, "look": what the look says, "manual": a box drawn by hand,
    "scanned": looked for yet}."""
    box, on, auto = chatmod.state(p)
    lay = p.get("layout") or {}
    return {"rect": chatmod.visible(box) if box else None, "on": on, "auto": auto, "look": chatmod.look_on(p),
            "manual": bool(lay.get("chat_manual") and lay.get("chat_box")),
            "scanned": chatmod.scanned(p) is not None}


def _made(p):
    """Which reel is there now (its file's time), to tell whether it was made again in the meantime."""
    try:
        return os.stat(p["output"]).st_mtime if p.get("output") else None
    except OSError:
        return None


def toggle_chat(p, on=None):
    """Chat in the reel on / off for this clip (C in Review). Back to what the look says = following the look
    again. Returns the new on / off, or None when there's no chat to show."""
    lay = p["layout"]
    box, cur, _ = chatmod.state(p)
    if not box:
        return None
    want = (not cur) if on is None else bool(on)
    lay["chat_on"] = None                       # the look's own choice, if that's the one wanted
    if chatmod.state(p)[1] != want:
        lay["chat_on"] = want
    return want


def _sig(lay):
    return json.dumps([lay.get("face_box"), lay.get("game_box")])


STATE_KEYS = ("face_box", "game_box", "face_index", "face_manual", "face_follow", "game_region", "game_manual",
              "region_mode_auto", "game_mode", "type")


def choose(p, which, key):
    """Use one of choices()' face or game boxes, the way Edit's 'Which face' / 'Show' do."""
    lay = p["layout"]
    lay.pop("swap_back", None)
    if which == "face":
        if not re.fullmatch(r"f\d", str(key)):
            return False
        if lay["type"] == "gameplay_only":
            lay["type"] = "split_top"
        lay["face_index"] = int(key[1:])
        lay["face_manual"] = False
    elif which == "game":
        if not re.fullmatch(r"auto|r\d+", str(key)):
            return False
        if lay["type"] in ("gameplay_only", "cam_only"):
            lay["type"] = "split_top"
        lay["game_manual"] = False
        lay["region_mode_auto"] = True
        lay["game_region"] = int(key[1:]) if str(key).startswith("r") else None
    else:
        raise ValueError("face or game")
    projmod.refresh_boxes(p)
    return True


def cycle(p, which, step=1):
    """The next found face / game box after the one in use (B / G in Review)."""
    ch = choices(p)
    keys = [c["key"] for c in ch[which] if c["key"] != "hand"]
    if not keys:
        return False
    cur = ch[f"{which}_on"]
    i = keys.index(cur) if cur in keys else -1
    return choose(p, which, keys[(i + step) % len(keys)])


def swap(p):
    """Face box <-> gameplay box, for when the detector got them the wrong way round. Swapping again (with
    nothing changed in between) puts back exactly what was there."""
    lay, info = p["layout"], p["info"]
    sw, sh = info["width"], info["height"]
    back = lay.get("swap_back")
    if back and back.get("after") == _sig(lay):
        for k, v in back["before"].items():
            if v is None:
                lay.pop(k, None)
            else:
                lay[k] = v
        lay.pop("swap_back", None)
        remade = p.get("output") and back.get("made", -1) != _made(p)     # (-1: swapped before this was kept)
        if (p.get("status") or {}).get("render") in ("queued", "running") or remade:
            # it's being made (or was already made again) with the swapped boxes: needs making once more
            p["reel_stale"] = time.time()
            return True
        if back.get("stale"):
            p["reel_stale"] = back["stale"]
        else:
            p.pop("reel_stale", None)          # back to the boxes the reel was made with
        return "back"
    fa, ga = _aspects(p)
    if not (fa and ga and lay.get("face_box") and lay.get("game_box")):
        return False
    before = {k: lay.get(k) for k in STATE_KEYS}
    an = p.get("analysis") or {}
    face_src = lay["face_box"]
    if not lay.get("face_manual") and int(lay.get("face_index") or 0) == 0 and an.get("cam_rect"):
        face_src = an["cam_rect"]                       # the whole webcam, not just the crop of it
    region = projmod.region_of(p)
    game_src = region["rect"] if region and not lay.get("game_manual") else lay["game_box"]
    lay["face_box"] = fit_aspect(list(game_src), fa, sw, sh, mode="shrink")
    lay["face_manual"], lay["face_follow"] = True, False
    gb = fit_aspect(list(face_src), ga, sw, sh, mode="shrink") if lay.get("game_mode") != "fit_blur" else \
        clamp_box(list(face_src), sw, sh)
    lay["game_box"], lay["game_manual"], lay["game_region"] = gb, True, None
    lay["swap_back"] = {"before": before, "after": _sig(lay), "stale": p.get("reel_stale"), "made": _made(p)}
    return True


def apply(app, pid, op, which=None, key=None):
    """Review's box buttons and keys: op 'pick' / 'next' / 'prev' / 'swap', or 'chat' (on / off; which = True /
    False / None to switch it). Saves the clip, and if its reel
    was already made, marks it out of date (posting makes it again; Review remakes it a moment later)."""
    p = app.projects[pid]
    if op == "chat":
        _chat(p, which)
        app.project_changed(pid)
        return choices(p)
    before = _sig(p["layout"]) + str(p["layout"].get("type"))
    if op == "pick":
        changed = choose(p, which, key)
    elif op in ("next", "prev"):
        changed = cycle(p, which, 1 if op == "next" else -1)
    elif op == "swap":
        changed = swap(p)
    else:
        raise ValueError(f"unknown box action {op}")
    if changed and _sig(p["layout"]) + str(p["layout"].get("type")) != before:
        if p.get("output") and changed != "back":
            p["reel_stale"] = time.time()
        app.project_changed(pid)
    return choices(p)


def _chat(p, on=None):
    """Chat on / off, and whether the reel needs making again: switching straight back (nothing else changed,
    the reel not made again in between) puts back how things were, as swapping back does."""
    lay = p["layout"]
    was = chatmod.state(p)[1]
    now = toggle_chat(p, on)
    if now is None or now == was:
        return False
    sig = _sig(lay) + str(lay.get("type"))
    back = lay.get("chat_back")
    busy = (p.get("status") or {}).get("render") in ("queued", "running")
    if back and back.get("on") == now and back.get("sig") == sig and back.get("made") == _made(p) and not busy:
        if back.get("stale"):
            p["reel_stale"] = back["stale"]
        else:
            p.pop("reel_stale", None)       # back to what the reel was made with
        lay.pop("chat_back", None)
        return "back"
    lay["chat_back"] = {"on": was, "sig": sig, "made": _made(p), "stale": p.get("reel_stale")}
    if p.get("output"):
        p["reel_stale"] = time.time()
    return True


def remake(app, pid):
    """Make the reel again if its boxes changed since it was made (and it isn't being made right now)."""
    p = app.projects.get(pid)
    if not p or not p.get("reel_stale"):
        return False
    st = p.get("status") or {}
    if st.get("render") in ("queued", "running") or st.get("captions") != "done":
        return False         # it's on its way anyway (and gets made with the new boxes)
    app.render(pid)
    return True
