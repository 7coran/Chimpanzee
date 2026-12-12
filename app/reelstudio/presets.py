"""Presets A–L: named bundles of the settings that affect how a reel does
(caption style, hook, cold open, pacing, face size, length, hashtags...).

Each account is given one preset letter. Every clip posted to that account is
rendered with its preset, so two accounts on the same site with different presets
are a running A/B test. Results entered for posts are averaged per preset."""
from . import ab, paths
from .util import load_json, save_json

FILE = paths.CONFIG_DIR / "presets.json"
LETTERS = "ABCDEFGHIJKL"

# Ready-made recipes, per site. Each one leans on what that site's feed rewards right now: people not
# swiping away in the first 1-2 seconds, watching to the end (and replaying), and sending it on.
OLD_STARTERS = {"Cold open + Bold Pop", "Straight in + One Word", "Karaoke, full clip"}
SITE_NAMES = {"all": "Any site", "youtube": "YouTube Shorts", "tiktok": "TikTok", "instagram": "Instagram",
              "facebook": "Facebook"}
STARTERS = [
    {"letter": "A", "name": "Hook first", "sites": ["all"],
     "why": "Opens on the funniest moment with a big title, and cuts the pauses. Stops people swiping away.",
     "settings": {"style_id": "bold_pop", "hook": "title", "cold_open": "auto", "tight": "on", "cut_pauses": "0.7"}},
    {"letter": "B", "name": "Loop it", "sites": ["youtube"],
     "why": "Under 30 s and ends right on the last word, so it replays by itself. Replays count as watch time.",
     "settings": {"style_id": "one_word", "hook": "off", "cold_open": "off", "tight": "on", "cut_pauses": "0.7",
                  "max_len": 30}},
    {"letter": "C", "name": "Build-up and payoff", "sites": ["youtube"],
     "why": "Keeps the whole story with a title up front, so people stay to the punchline.",
     "settings": {"style_id": "karaoke", "hook": "title", "cold_open": "off", "tight": "on", "cut_pauses": "1.0",
                  "max_len": 58}},
    {"letter": "D", "name": "Fast and loud", "sites": ["tiktok"],
     "why": "Big bold captions, opens on the best bit, no dead air, kept short.",
     "settings": {"style_id": "beast", "hook": "clip", "cold_open": "auto", "tight": "on", "cut_pauses": "0.7",
                  "max_len": 35}},
    {"letter": "E", "name": "Title card", "sites": ["tiktok"],
     "why": "Plays the clip as it happened, with a title that says why to keep watching.",
     "settings": {"style_id": "condensed", "hook": "title", "cold_open": "off", "tight": "on", "cut_pauses": "clip"}},
    {"letter": "F", "name": "Trial reel", "sites": ["instagram"],
     "why": "Shown to people who don't follow you first - a safe way to find what works. Short, opens on the best bit.",
     "settings": {"style_id": "condensed", "hook": "title", "cold_open": "auto", "tight": "on", "cut_pauses": "0.7",
                  "max_len": 30, "trial": True}},
    {"letter": "G", "name": "Clean and sendable", "sites": ["instagram"],
     "why": "Tidy captions and a short title. Instagram pushes reels that people send to friends.",
     "settings": {"style_id": "minimal", "hook": "title", "cold_open": "off", "tight": "on", "cut_pauses": "0.7"}},
    {"letter": "H", "name": "Full context", "sites": ["facebook"],
     "why": "The whole moment with easy-to-read captions. Facebook's viewers watch longer, so context wins.",
     "settings": {"style_id": "karaoke", "hook": "title", "cold_open": "off", "tight": "off", "cut_pauses": "clip"}},
]


def sites_text(p):
    return ", ".join(SITE_NAMES.get(x, x) for x in (p.get("sites") or ["all"]))


def fits(p, platform):
    sites = p.get("sites") or ["all"]
    return "all" in sites or platform in sites


def load():
    data = load_json(FILE, None)
    if not isinstance(data, list) or {p.get("name") for p in data} <= OLD_STARTERS:
        data = [dict(p, settings=dict(p["settings"])) for p in STARTERS]   # first run, or only the old starters
        save(data)
    elif not any(p.get("sites") for p in data):   # someone's own presets: add the site recipes in the free letters
        have = {p.get("name") for p in data}
        for st in STARTERS:
            letter = next_letter(data)
            if letter and st["name"] not in have:
                data.append(dict(st, letter=letter, settings=dict(st["settings"])))
        save(data)
    return sorted([p for p in data if p.get("letter") in LETTERS], key=lambda p: p["letter"])


def save(items):
    save_json(FILE, sorted(items, key=lambda p: p["letter"]))


def get(letter, items=None):
    return next((p for p in (items if items is not None else load()) if p["letter"] == letter), None)


def next_letter(items):
    used = {p["letter"] for p in items}
    return next((x for x in LETTERS if x not in used), None)


def new(items, name=None, settings=None):
    letter = next_letter(items)
    if not letter:
        raise RuntimeError("There are already 12 presets (A to L).")
    p = {"letter": letter, "name": name or f"Preset {letter}", "settings": dict(settings or {})}
    items.append(p)
    save(items)
    return p


def label(p):
    return f"{p['letter']} · {p['name']}" if p else "No preset (clip's own settings)"


def suggest_for(account, accounts, items=None):
    """A new account gets the first preset not already used by another account on the
    same site, so two YouTube accounts end up on A and B without any setup."""
    items = items if items is not None else load()
    taken = {a.get("preset") for a in accounts if a is not account and a["platform"] == account["platform"]}
    for want in ("site", "any"):   # this site's own recipes first, then the ones for any site
        for p in items:
            if p["letter"] in taken:
                continue
            if (want == "site" and account["platform"] in (p.get("sites") or [])) or \
                    (want == "any" and fits(p, account["platform"])):
                return p["letter"]
    for p in items:
        if p["letter"] not in taken:
            return p["letter"]
    return items[0]["letter"] if items else ""


def results(items, accounts, projects):
    """Average results per preset across every post made with it."""
    out = {}
    for p in items:
        accs = {a["id"] for a in accounts if a.get("preset") == p["letter"]}
        made = [x for pr in projects.values() for x in (pr.get("posts") or [])
                if (x.get("preset") == p["letter"] or (not x.get("preset") and x.get("account") in accs))
                and x.get("status") in ("posted", "unconfirmed")]
        posts = [x for x in made if x.get("metrics")]
        avg = {}
        for k in ab.METRICS:
            vals = [float(x["metrics"][k]) for x in posts if x["metrics"].get(k) not in (None, "")]
            if vals:
                avg[k] = round(sum(vals) / len(vals), 1)
        out[p["letter"]] = {"posts": len(made), "with_results": len(posts), "metrics": avg}
    return out
