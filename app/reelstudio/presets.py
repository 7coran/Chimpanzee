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
# Older ready-made sets; if presets.json holds only these, it's swapped for the current set
OLD_STARTERS = {"Cold open + Bold Pop", "Straight in + One Word", "Karaoke, full clip", "Hook first", "Loop it",
                "Build-up and payoff", "Fast and loud", "Title card", "Trial reel", "Clean and sendable",
                "Full context"}
SITE_NAMES = {"all": "Any site", "youtube": "YouTube Shorts", "tiktok": "TikTok", "instagram": "Instagram",
              "facebook": "Facebook"}
# Ready-made presets. They all play the clip as it happened with its title on top (no jumping to the best bit
# first, no fast cutting) and differ in how the captions look, which is what people notice.
_PLAY = {"hook": "title", "cold_open": "off", "tight": "on", "cut_pauses": "clip"}
STARTERS = [
    {"letter": "A", "name": "Tall Yellow", "sites": ["all"],
     "why": "Two words at a time in tall letters; the word being said turns yellow. Punchy but easy to follow.",
     "settings": dict(_PLAY, style_id="condensed")},
    {"letter": "B", "name": "Karaoke", "sites": ["all"],
     "why": "Three words at a time; yellow sweeps across each word as it's said, like a sing-along.",
     "settings": dict(_PLAY, style_id="karaoke")},
    {"letter": "C", "name": "Subtitles", "sites": ["all"],
     "why": "Whole sentences in normal case on a dark band, like TV subtitles. Calm and easy to read.",
     "settings": dict(_PLAY, style_id="subtitle", caption_pos="lower")},
    {"letter": "D", "name": "Word box", "sites": ["all"],
     "why": "A purple box jumps to each word as it's said. Clear on busy backgrounds.",
     "settings": dict(_PLAY, style_id="highlight_box")},
    {"letter": "E", "name": "Who's talking", "sites": ["all"],
     "why": "Each person's words in their own colour with their name. Best when two or more people talk.",
     "settings": dict(_PLAY, style_id="duo_tags")},
    {"letter": "F", "name": "Reveal", "sites": ["all"],
     "why": "A full line appears and fills in word by word as it's spoken, in chunky rounded letters.",
     "settings": dict(_PLAY, style_id="beast")},
    {"letter": "G", "name": "Comic", "sites": ["all"],
     "why": "Tilted comic-book lettering with big words picked out in orange. Fun and loud.",
     "settings": dict(_PLAY, style_id="comic")},
    {"letter": "H", "name": "Bubble", "sites": ["all"],
     "why": "Round, bouncy letters with a thick purple edge; the spoken word turns pink.",
     "settings": dict(_PLAY, style_id="bubble")},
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
