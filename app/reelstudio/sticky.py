"""Sticky settings: a look and pacing that always go with one account.

Give each of your accounts on a site its own sticky settings (say a main TikTok
with Bold Pop + cold opens, and a second TikTok with One Word + no hook title).
Every clip posted to that account is rendered with them, so over a few weeks the
accounts become a long-running A/B test of those settings."""
import hashlib
import json

from . import ab, edit as edit_mod

DEFAULT = {
    "enabled": False,
    "style_id": "",            # "" = keep the clip's own
    "caption_pos": "",
    "hook": "clip",            # off / clip (the clip's hook title) / title (the clip's post title)
    "hook_style": "",
    "cold_open": "clip",       # clip / off / auto
    "tight": "clip",           # clip / on / off
    "cut_pauses": "clip",      # clip / off / ends (start and end only) / 0.7 / 1.0
    "ratio": "",               # "" = clip's, else 0.33 / 0.4 / 0.5
    "layout": "",              # "" = clip's, else split_top / split_bottom / face_bubble
    "game_mode": "",           # "" = clip's, else crop / fit_blur
    "zoom": "",                # "" none / punch (zoom in on the loudest moments) / push (slow push-in)
    "progress": False,         # progress bar along the top
    "chat": "",                # "" keep / on / off: chat read out by TTS shown in a little window
    "chat_theme": "",          # "" keep / classic / twitch / light / minimal: how that little window looks
    "stream_chat": "",         # "" keep / on / off: the stream's own chat (found on screen) shown in the reel
    "sounds": "",              # "" keep / on / off: sounds as small captions, (laughing)
    "people": "",              # "" keep / on / off: each person talking in their own colour
    "speed": "",               # "" keep / "1.0" / "1.1" / "1.2" / "1.25": play the reel faster
    "max_len": 0,              # 0 = no limit, else seconds
    "hashtags": "",            # "" = clip/default hashtags
    "trial": False,            # Instagram: post as a Trial Reel
    "note": "",
}


def of(account):
    """The settings that go with this account: its preset (A-L) if it has one,
    otherwise its own sticky settings."""
    s = dict(DEFAULT)
    letter = account.get("preset")
    if letter:
        from . import presets
        p = presets.get(letter)
        if p:
            s.update(p.get("settings") or {})
            s["enabled"] = True
            s["preset"] = letter
            if account.get("platform") != "instagram":
                s["trial"] = False
            return s
    s.update(account.get("sticky") or {})
    return s


# A/B versions keep the clip itself: no part of it is cut, it plays at its own speed, and the face and gameplay
# frames stay exactly as picked. What a version MAY change: a preview of the best bit before the clip, the captions'
# look, the title on screen, the little extras on top (progress bar, chat window, sound tags) - and swapping
# which frame is on top.
CUTS_CLIP = ("edit.tight", "edit.cut_pauses", "edit.pause", "edit.speed", "trim")
MOVES_FRAMES = ("layout.ratio", "layout.game_mode", "edit.zoom")
SWAPS = {"split_top", "split_bottom"}


def keep_clip(changes, project, account=None):
    """changes_for's changes without anything that cuts the clip or changes its frames."""
    out = {k: v for k, v in changes.items() if k not in CUTS_CLIP and k not in MOVES_FRAMES}
    lay = (project.get("layout") or {}).get("type")
    new = out.pop("layout.type", None)
    if not new and account is not None:      # a layout set by hand is still swapped: its frames stay as picked
        s = of(account)
        new = s["layout"] if s["enabled"] else None
    if new and new != lay and {new, lay} <= SWAPS:
        out["layout.type"] = new          # top <-> bottom: the same two frames, just swapped over
    return out


def changes_for(account, project, keep=False):
    """Project changes (ab.apply format) for posting this clip to this account.
    keep: an A/B version - the clip is never cut and its frames never change (see keep_clip)."""
    if keep:
        return keep_clip(changes_for(account, project), project, account)
    s = of(account)
    if not s["enabled"]:
        return {}
    ch = {}
    if s["style_id"]:
        ch["style_id"] = s["style_id"]
    if s["caption_pos"]:
        ch["caption_pos"] = s["caption_pos"]
    ed = edit_mod.settings_of(project)
    if s["hook"] == "off":
        ch["edit.hook_text"] = ""
    elif s["hook"] == "title":
        ch["edit.hook_text"] = (project.get("title") or project.get("name") or "")[:60]
    if s["hook_style"]:
        ch["edit.hook_style"] = s["hook_style"]
    if s["cold_open"] == "off":
        ch["edit.cold_open"] = None
    elif s["cold_open"] == "auto" and not ed.get("cold_open"):
        hl = edit_mod.find_highlight(project)
        if hl:
            ch["edit.cold_open"] = list(hl)
    if s["tight"] in ("on", "off"):
        ch["edit.tight"] = s["tight"] == "on"
    if s["cut_pauses"] == "off":
        ch["edit.cut_pauses"] = False
    elif s["cut_pauses"] == "ends":             # trim the silence before the first word and after the last, nothing between
        ch["edit.cut_pauses"] = False
        ch["edit.tight"] = True
    elif s["cut_pauses"] not in ("clip", ""):
        ch["edit.cut_pauses"] = True
        ch["edit.pause"] = float(s["cut_pauses"])
    locked = bool(project.get("layout_locked"))   # set by hand in the editor: a look doesn't change it
    if s["ratio"] and not locked:
        ch["layout.ratio"] = float(s["ratio"])
    lay = project.get("layout") or {}
    has_face, has_game = bool(lay.get("face_box")), bool(lay.get("game_box"))
    if s["layout"] and has_face and has_game and lay.get("type") not in ("cam_only", "gameplay_only") \
            and not locked:
        ch["layout.type"] = s["layout"]   # only swap between layouts that show both face and gameplay
    if s["game_mode"] and has_game and not locked:
        ch["layout.game_mode"] = s["game_mode"]
    ch["edit.zoom"] = s["zoom"] or ""
    ch["edit.progress"] = bool(s["progress"])
    if s.get("sounds") in ("on", "off"):
        ch["sound_tags"] = s["sounds"] == "on"
    if s.get("people") in ("on", "off"):
        ch["speaker_tint"] = s["people"] == "on"
    if s.get("speed"):
        try:
            ch["edit.speed"] = float(s["speed"])
        except ValueError:
            pass
    if s.get("chat") in ("on", "off"):
        ch["chat_window"] = s["chat"] == "on"
    if s.get("chat_theme"):
        ch["chat_theme"] = s["chat_theme"]
    if s.get("stream_chat") in ("on", "off"):      # a clip's own on / off (Edit, Review) still wins: chat.state
        ch["stream_chat"] = s["stream_chat"] == "on"
    if s["hashtags"]:
        ch["hashtags"] = s["hashtags"]
    if s["max_len"]:
        trim = list(project.get("trim") or [0, None])
        t0 = float(trim[0] or 0)
        end = float(trim[1] or project["info"]["duration"])
        if end - t0 > s["max_len"]:
            ch["trim"] = [t0, t0 + float(s["max_len"])]
    return ch


def use_look(project, letter):
    """Give a clip a preset's look for good (its own render, and what the editor shows)."""
    from . import presets
    pr = presets.get(letter)
    if not pr:
        return False
    lt = project.pop("look_trim", None)
    if lt and list(project.get("trim") or []) == lt["set"]:     # the last look's "longest reel" cut goes with it
        project["trim"] = lt["was"]
    ch = changes_for({"preset": letter, "platform": (pr.get("sites") or ["youtube"])[0]}, project)
    if ch.get("trim"):
        project["look_trim"] = {"set": list(ch["trim"]), "was": list(project.get("trim") or [0.0, None])}
    for key, val in ch.items():
        if "." in key:
            top, sub = key.split(".", 1)
            d = project.get(top)
            if not isinstance(d, dict):
                d = project[top] = {}
            d[sub] = val
        else:
            project[key] = val
    project["look"] = letter
    if any(k.startswith("layout.") for k in ch) and project.get("info") and project.get("layout"):
        from . import project as projmod
        projmod.refresh_boxes(project)
    return True


def summary(account, styles=None):
    return describe(of(account), styles)


LAYOUT_WORDS = {"split_top": "face on top", "split_bottom": "gameplay on top, face below",
                "face_bubble": "face bubble over full gameplay"}
ZOOM_WORDS = {"punch": "zooms in on the big moments", "push": "slow push-in"}


def short_note(s, styles=None):
    """A few words on what sets a preset apart (for the comparison video)."""
    s = dict(DEFAULT, **s)
    bits = []
    if s["layout"] == "face_bubble":
        bits.append("face bubble")
    elif s["layout"] == "split_bottom":
        bits.append("game on top")
    elif s["ratio"]:
        bits.append({0.25: "tiny face", 0.33: "small face", 0.4: "face 2/5", 0.5: "half & half",
                     0.6: "big face"}.get(float(s["ratio"]), "split"))
    if s["game_mode"] == "fit_blur":
        bits.append("whole game")
    if s["zoom"]:
        bits.append({"punch": "punch-ins", "push": "push-in"}[s["zoom"]])
    if s["progress"]:
        bits.append("progress bar")
    if s.get("speed") and s["speed"] not in ("1", "1.0"):
        bits.append(f"{s['speed']}× speed")
    if s.get("hook") == "off":
        bits.append("no title")
    if s["caption_pos"] and s["caption_pos"] != "split":
        bits.append({"lower": "low captions", "center": "mid captions", "upper": "high captions"}.get(
            s["caption_pos"], ""))
    return " · ".join(b for b in bits if b)


def describe(s, styles=None):
    s = dict(DEFAULT, **s)
    if not s["enabled"]:
        return "Uses each clip's own settings"
    bits = []
    if s["style_id"]:
        bits.append(next((x["name"].split(" (")[0] for x in (styles or []) if x["id"] == s["style_id"]),
                         s["style_id"]))
    bits.append({"off": "no title on the video", "clip": "the clip's own title text",
                 "title": "title over the first seconds"}[s["hook"]])
    if s["cold_open"] == "auto":
        bits.append("best bit first")
    elif s["cold_open"] == "off":
        bits.append("plays in order")
    if s["tight"] == "on":
        bits.append("tight")
    if s["cut_pauses"] == "ends":
        bits.append("silence cut at the start and end only")
    elif s["cut_pauses"] not in ("clip", "off", ""):
        bits.append(f"cut pauses >{s['cut_pauses']}s")
    if s["ratio"]:
        bits.append(f"face {int(float(s['ratio']) * 100)}%")
    if s["layout"]:
        bits.append(LAYOUT_WORDS.get(s["layout"], s["layout"]))
    if s["game_mode"] == "fit_blur":
        bits.append("whole gameplay")
    if s["zoom"]:
        bits.append(ZOOM_WORDS[s["zoom"]])
    if s["progress"]:
        bits.append("progress bar")
    if s["max_len"]:
        bits.append(f"≤{s['max_len']}s")
    if s["trial"]:
        bits.append("trial reels on Instagram")
    return ", ".join(bits)


def render_key(project, changes):
    """Fingerprint of everything that affects the rendered video."""
    p = ab.apply(project, changes)
    keys = ("layout", "trim", "style_id", "style_overrides", "caption_pos", "captions_on", "edit",
            "cover_old_captions", "cover_rect")
    d = {k: p.get(k) for k in keys}
    for k in ("chat_window", "chat_theme", "stream_chat", "sound_tags", "speaker_tint"):    # only when set, so older fingerprints stay the same
        if p.get(k) is not None:
            d[k] = p[k]
    blob = json.dumps(d, sort_keys=True, default=str)
    blob += json.dumps((p.get("transcript") or {}).get("words") or [], default=str)[:200000]
    blob += json.dumps((p.get("transcript") or {}).get("speakers") or {}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def account_results(accounts, projects):
    """Per-account averages of the results entered for its posts."""
    out = {}
    for a in accounts:
        posts = [x for p in projects.values() for x in (p.get("posts") or [])
                 if x.get("account") == a["id"] and x.get("metrics")]
        if not posts:
            out[a["id"]] = {"posts": 0, "metrics": {}}
            continue
        avg = {}
        for k in ab.METRICS:
            vals = [float(x["metrics"][k]) for x in posts if x["metrics"].get(k) not in (None, "")]
            if vals:
                avg[k] = round(sum(vals) / len(vals), 1)
        out[a["id"]] = {"posts": len(posts), "metrics": avg}
    return out


def describe_lines(s, styles=None):
    """What a preset changes, one plain line each (for the Presets tab)."""
    s = dict(DEFAULT, **s)
    style = next((x["name"] for x in (styles or []) if x["id"] == s["style_id"]), s["style_id"]) if s["style_id"] \
        else "the clip's own"
    out = [("Captions", style),
           ("Opening", {"auto": "jumps to the best moment first, then plays the clip", "off": "plays from the start",
                        "clip": "as set on the clip"}[s["cold_open"]]),
           ("Title on screen", {"off": "none", "clip": "the clip's own title text",
                                "title": "the clip's title, for the first 2.5 s"}[s["hook"]]),
           ("Pauses", "kept" if s["cut_pauses"] in ("off",) else "as set on the clip" if s["cut_pauses"] in ("clip", "")
            else "kept, only the silence at the start and end is cut" if s["cut_pauses"] == "ends"
            else f"silences over {s['cut_pauses']} s cut out"),
           ("Start and end", "starts on the first word, ends on the last (loops cleanly)"
            if s["tight"] == "on" or s["cut_pauses"] == "ends"
            else "the whole clip" if s["tight"] == "off" else "as set on the clip")]
    if s["max_len"]:
        out.append(("Length", f"cut to {s['max_len']} s at most"))
    if s["layout"]:
        out.append(("Layout", {"split_top": "face on top, gameplay below", "split_bottom": "gameplay on top, face "
                                                                                       "below",
                               "face_bubble": "gameplay full screen, face in a round bubble"}.get(s["layout"],
                                                                                                 s["layout"])))
    if s["ratio"]:
        out.append(("Face size", f"{int(float(s['ratio']) * 100)}% of the screen"))
    if s["game_mode"]:
        out.append(("Gameplay", "the whole picture on a blurred background" if s["game_mode"] == "fit_blur"
                    else "zoomed to fill"))
    if s["zoom"]:
        out.append(("Camera", {"punch": "quick zoom-ins on the loudest moments",
                               "push": "slowly pushes in over the clip"}[s["zoom"]]))
    if s["progress"]:
        out.append(("Progress bar", "fills along the top as it plays"))
    if s.get("stream_chat") == "off":
        out.append(("Stream chat", "left out"))
    if s["trial"]:
        out.append(("Instagram", "posted as a Trial Reel (non-followers first)"))
    return out
