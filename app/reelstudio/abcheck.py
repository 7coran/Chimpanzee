"""Checks that an A/B version came out as it should - first the made file, then the post once it's up.

Each check is {"ok": True / False / None (couldn't tell), "what": short name, "detail": plain words}.

The version (before posting):
  * whole clip - the same parts of the clip play as in the clip itself (a preview of the best bit before it is fine)
  * speed      - plays at the clip's own speed
  * frames     - the face and gameplay frames are the ones picked (top and bottom may be swapped)
  * look       - every setting the version was meant to have is in it
  * file       - the made video is the length that adds up to, vertical, with sound

The post (after it's up):
  * public     - anyone can see it (not private, not a draft)
  * title      - its title / caption is the one it was given
  * length     - the site has the whole video"""
import html as htmlmod
import re

from . import ab, edit as edit_mod


def check(ok, what, detail=""):
    return {"ok": ok, "what": what, "detail": detail}


def _get(p, key):
    if "." in key:
        top, sub = key.split(".", 1)
        return (p.get(top) or {}).get(sub)
    return p.get(key)


def _segs_without_preview(p):
    return [tuple(round(float(x), 3) for x in s) for s in edit_mod.segments(ab.apply(p, {"edit.cold_open": None}))]


def expected_length(vp):
    speed = float(edit_mod.settings_of(vp).get("speed") or 1.0)
    return edit_mod.duration(edit_mod.segments(vp)) / max(0.5, min(2.0, speed))


def version(base, vp, changes, video=None, probe=None):
    """base: the clip as it is; vp: the version (base with `changes`); video: its made file."""
    out = []
    want, got = _segs_without_preview(base), _segs_without_preview(vp)
    if got == want:
        co = edit_mod.settings_of(vp).get("cold_open")
        out.append(check(True, "Whole clip", "nothing cut" + (f", with a {float(co[1]) - float(co[0]):.1f} s preview "
                                                         "first" if co else "")))
    else:
        lost = edit_mod.duration(want) - edit_mod.duration(got)
        out.append(check(False, "Whole clip", f"{lost:.1f} s of the clip is cut out" if lost > 0.05
                      else "the clip plays differently"))
    sb, sv = (float(edit_mod.settings_of(x).get("speed") or 1.0) for x in (base, vp))
    out.append(check(abs(sb - sv) < 0.01, "Speed", "its own speed" if abs(sb - sv) < 0.01 else f"{sv:g}× instead of {sb:g}×"))
    lb, lv = base.get("layout") or {}, vp.get("layout") or {}
    same = [k for k in ("face_box", "game_box", "ratio", "game_mode") if lb.get(k) != lv.get(k)]
    swapped = lb.get("type") != lv.get("type")
    zoom = (base.get("edit") or {}).get("zoom") or "", (vp.get("edit") or {}).get("zoom") or ""
    if same or zoom[0] != zoom[1] or (swapped and {lb.get("type"), lv.get("type")} != {"split_top", "split_bottom"}):
        out.append(check(False, "Frames", "changed: " + ", ".join(same + (["zoom"] if zoom[0] != zoom[1] else [])
                                                                + (["layout"] if swapped else []))))
    else:
        out.append(check(True, "Frames", "as picked" + (", top and bottom swapped" if swapped else "")))
    missing = [k for k, v in (changes or {}).items() if k != "title" and _get(vp, k) != v]
    out.append(check(not missing, "Look", f"all {len(changes or {})} settings in" if not missing
                  else "not applied: " + ", ".join(missing)))
    if video:
        try:
            from . import ffmpeg_tools
            info = (probe or ffmpeg_tools.probe)(video)
            exp = expected_length(vp)
            bad = []
            if abs(info["duration"] - exp) > max(0.4, exp * 0.02):
                bad.append(f"{info['duration']:.1f} s long, should be {exp:.1f} s")
            if info["width"] * 16 != info["height"] * 9:
                bad.append(f"{info['width']}×{info['height']}, not 9:16")
            if (base.get("info") or {}).get("has_audio", True) and not info.get("has_audio"):
                bad.append("no sound")
            out.append(check(not bad, "File", "; ".join(bad) or f"{info['duration']:.1f} s, {info['width']}×{info['height']}"))
        except Exception as e:
            out.append(check(None, "File", f"couldn't read it ({str(e)[:80]})"))
    return out


# ------------------------------------------------------------------------------------------ the post
def _norm(t):
    return re.sub(r"[^\w]+", " ", htmlmod.unescape(t or "").lower()).strip()


def post(platform, page, text, title, length=None):
    """What the post's page shows. page: its HTML; text: its visible text."""
    out = []
    blob = (page or "") + "\n" + (text or "")
    low = blob.lower()
    # public
    pub = None
    if platform == "youtube":
        m = re.search(r'"playabilityStatus"\s*:\s*\{\s*"status"\s*:\s*"(\w+)"', blob)
        unl = re.search(r'"isUnlisted"\s*:\s*(true|false)', blob)
        if (m and m.group(1) != "OK") or "this video is private" in low:
            pub = False
        elif unl:
            pub = unl.group(1) == "false"
    elif platform == "tiktok":
        m = re.search(r'"privateItem"\s*:\s*(true|false)', blob)
        if m:
            pub = m.group(1) == "false"
        elif "video currently unavailable" in low:
            pub = False
    elif platform in ("instagram", "facebook"):
        if any(s in low for s in ("this content isn't available", "sorry, this page isn't available",
                                  "content isn't available right now")):
            pub = False
    out.append(check(pub, "Public", {True: "anyone can see it", False: "not public - it's private, a draft or not up yet",
                                  None: "couldn't tell from the page"}[pub]))
    # title
    t = _norm(title)
    if t:
        words = t.split()
        head = " ".join(words[:6])
        found = t in _norm(blob) or (len(words) > 6 and head in _norm(blob))
        out.append(check(True if found else (None if not page else False), "Title",
                      f"“{title[:60]}”" if found else "not on the post's page"))
    # length
    if length:
        sec = None
        for pat in (r'"lengthSeconds"\s*:\s*"?(\d+)', r'"video"\s*:\s*\{[^{}]*?"duration"\s*:\s*(\d+)',
                    r'"video_duration"\s*:\s*([\d.]+)', r'"playable_duration_in_ms"\s*:\s*(\d+)'):
            m = re.search(pat, blob)
            if m:
                sec = float(m.group(1)) / (1000 if "in_ms" in pat else 1)
                break
        if sec is None:
            out.append(check(None, "Length", "the page doesn't say"))
        else:
            ok = abs(sec - float(length)) <= 1.6
            out.append(check(ok, "Length", f"{sec:.0f} s" + ("" if ok else f", the video is {float(length):.0f} s")))
    return out


def summary(checks):
    """('ok' / 'warn' / 'unknown', one line)."""
    if not checks:
        return "unknown", "not checked yet"
    bad = [c for c in checks if c["ok"] is False]
    if bad:
        return "warn", "; ".join(f"{c['what']}: {c['detail']}" for c in bad)
    unk = [c for c in checks if c["ok"] is None]
    good = len(checks) - len(unk)
    return ("ok" if not unk else "unknown"), (f"all {good} checks passed" if not unk else
                                              f"{good} passed, {len(unk)} couldn't be told")

