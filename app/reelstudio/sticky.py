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
    "cut_pauses": "clip",      # clip / off / 0.7 / 1.0
    "ratio": "",               # "" = clip's, else 0.33 / 0.4 / 0.5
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


def changes_for(account, project):
    """Project changes (ab.apply format) for posting this clip to this account."""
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
    elif s["cut_pauses"] not in ("clip", ""):
        ch["edit.cut_pauses"] = True
        ch["edit.pause"] = float(s["cut_pauses"])
    if s["ratio"]:
        ch["layout.ratio"] = float(s["ratio"])
    if s["hashtags"]:
        ch["hashtags"] = s["hashtags"]
    if s["max_len"]:
        trim = list(project.get("trim") or [0, None])
        t0 = float(trim[0] or 0)
        end = float(trim[1] or project["info"]["duration"])
        if end - t0 > s["max_len"]:
            ch["trim"] = [t0, t0 + float(s["max_len"])]
    return ch


def summary(account, styles=None):
    return describe(of(account), styles)


def describe(s, styles=None):
    s = dict(DEFAULT, **s)
    if not s["enabled"]:
        return "Uses each clip's own settings"
    bits = []
    if s["style_id"]:
        bits.append(next((x["name"].split(" (")[0] for x in (styles or []) if x["id"] == s["style_id"]),
                         s["style_id"]))
    bits.append({"off": "no hook title", "clip": "clip's hook title", "title": "title as hook"}[s["hook"]])
    if s["cold_open"] == "auto":
        bits.append("cold open")
    elif s["cold_open"] == "off":
        bits.append("no cold open")
    if s["tight"] == "on":
        bits.append("tight")
    if s["cut_pauses"] not in ("clip", "off", ""):
        bits.append(f"cut pauses >{s['cut_pauses']}s")
    if s["ratio"]:
        bits.append(f"face {int(float(s['ratio']) * 100)}%")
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
    blob = json.dumps({k: p.get(k) for k in keys}, sort_keys=True, default=str)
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
           ("Title on screen", {"off": "none", "clip": "the clip's own hook title",
                                "title": "the clip's title, for the first 2.5 s"}[s["hook"]]),
           ("Pauses", "kept" if s["cut_pauses"] in ("off",) else "as set on the clip" if s["cut_pauses"] in ("clip", "")
            else f"silences over {s['cut_pauses']} s cut out"),
           ("Start and end", "starts on the first word, ends on the last (loops cleanly)" if s["tight"] == "on"
            else "the whole clip" if s["tight"] == "off" else "as set on the clip")]
    if s["max_len"]:
        out.append(("Length", f"cut to {s['max_len']} s at most"))
    if s["ratio"]:
        out.append(("Face size", f"{int(float(s['ratio']) * 100)}% of the screen"))
    if s["trial"]:
        out.append(("Instagram", "posted as a Trial Reel (non-followers first)"))
    return out
