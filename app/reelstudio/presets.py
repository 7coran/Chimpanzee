"""Presets A–L: named bundles of the settings that affect how a reel does
(caption style, hook, cold open, pacing, face size, length, hashtags...).

Each account is given one preset letter. Every clip posted to that account is
rendered with its preset, so two accounts on the same site with different presets
are a running A/B test. Results entered for posts are averaged per preset."""
from . import ab, paths
from .util import load_json, save_json

FILE = paths.CONFIG_DIR / "presets.json"
LETTERS = "ABCDEFGHIJKL"

# Starting points, based on what the short-form algorithms reward most: holding
# viewers through the first 1-3 seconds, and watch time overall.
STARTERS = [
    {"letter": "A", "name": "Cold open + Bold Pop",
     "settings": {"style_id": "bold_pop", "hook": "title", "cold_open": "auto", "tight": "on", "cut_pauses": "clip"}},
    {"letter": "B", "name": "Straight in + One Word",
     "settings": {"style_id": "one_word", "hook": "off", "cold_open": "off", "tight": "on", "cut_pauses": "0.7"}},
    {"letter": "C", "name": "Karaoke, full clip",
     "settings": {"style_id": "karaoke", "hook": "clip", "cold_open": "clip", "tight": "clip", "cut_pauses": "clip"}},
]


def load():
    data = load_json(FILE, None)
    if not isinstance(data, list):
        data = [dict(p, settings=dict(p["settings"])) for p in STARTERS]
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
