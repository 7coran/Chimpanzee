"""Presets A–Z: named bundles of the settings that affect how a reel does
(caption style, hook, cold open, pacing, face size, length, hashtags...).

Each account is given one preset letter. Every clip posted to that account is
rendered with its preset, so two accounts on the same site with different presets
are a running A/B test. Results entered for posts are averaged per preset."""
from . import ab, paths
from .util import load_json, save_json

FILE = paths.CONFIG_DIR / "presets.json"
REMOVED_FILE = paths.CONFIG_DIR / "presets_removed.json"   # ready-made looks someone removed: never added back
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"   # A-P were the first 16; the rest came later (never renumbered)
MY_STYLE = "My Style"   # everyone starts with one look of their own

# Ready-made recipes, per site. Each one leans on what that site's feed rewards right now: people not
# swiping away in the first 1-2 seconds, watching to the end (and replaying), and sending it on.
# Older ready-made sets; if presets.json holds only these, it's swapped for the current set
OLD_STARTERS = {"Cold open + Bold Pop", "Straight in + One Word", "Karaoke, full clip", "Hook first", "Loop it",
                "Build-up and payoff", "Fast and loud", "Title card", "Trial reel", "Clean and sendable",
                "Full context", "Tall Yellow", "Karaoke", "Subtitles", "Word box", "Who's talking", "Reveal",
                "Comic", "Bubble"}
SITE_NAMES = {"all": "Any site", "youtube": "YouTube Shorts", "tiktok": "TikTok", "instagram": "Instagram",
              "facebook": "Facebook"}


def _p(style, **kw):
    """Every ready-made preset plays the clip as it happened (no title on screen unless you turn it on, no
    jumping to the best bit, no fast cutting); they differ in the captions AND the look around them."""
    s = {"hook": "off", "cold_open": "off", "tight": "on", "cut_pauses": "clip", "style_id": style,
         "stream_chat": "off", "chat_theme": "classic",
         "people": "off"}   # one colour for everyone: who's talking makes mistakes (the Who's Talking look's
    #                         own caption style still colours each person)
    s.update(kw)
    return s


STARTERS = [
    {"letter": "A", "name": "Tall Yellow", "sites": ["all"],
     "why": "Two tall words at a time, the spoken one turns yellow. Face on top, gameplay below, white title box.",
     "settings": _p("condensed", layout="split_top", ratio=0.4, caption_pos="split", hook_style="box", hook="off")},
    {"letter": "B", "name": "Karaoke", "sites": ["all"],
     "why": "Yellow sweeps across each word like a sing-along; a bar along the top shows how long is left. "
            "Smaller face, more gameplay.",
     "settings": _p("karaoke", layout="split_top", ratio=0.33, caption_pos="split", progress=True, hook="off")},
    {"letter": "C", "name": "Subtitles", "sites": ["all"],
     "why": "Whole sentences on a dark band near the bottom, like TV. Half face, half gameplay, and the whole game "
            "picture is shown on a blurred background instead of zoomed in.",
     "settings": _p("subtitle", layout="split_top", ratio=0.5, game_mode="fit_blur", caption_pos="lower", hook="off")},
    {"letter": "D", "name": "Face Bubble", "sites": ["all"],
     "why": "Gameplay fills the screen with the streamer in a round bubble; a purple box jumps to each word. "
            "Best when the game is the show.",
     "settings": _p("highlight_box", layout="face_bubble", caption_pos="center", hook_style="red", hook="off")},
    {"letter": "E", "name": "Who's Talking", "sites": ["all"],
     "why": "Each person's words in their own colour. Half and half split so both faces read clearly. "
            "Best for chats with guests.",
     "settings": _p("duo_tags", layout="split_top", ratio=0.5, caption_pos="split", hook="off")},
    {"letter": "F", "name": "Push-in", "sites": ["all"],
     "why": "The picture slowly pushes in over the whole clip, building tension; a full line fills in word by "
            "word. Good for stories.",
     "settings": _p("beast", layout="split_top", ratio=0.4, zoom="push", caption_pos="split", hook_style="red", hook="off")},
    {"letter": "G", "name": "Punch-in", "sites": ["all"],
     "why": "Snaps in close on the loudest moments (shouts, laughs, reactions), with tilted comic lettering. "
            "Loud and fun.",
     "settings": _p("comic", layout="split_top", ratio=0.4, zoom="punch", caption_pos="split", hook="off")},
    {"letter": "H", "name": "Game on Top", "sites": ["all"],
     "why": "Flipped: gameplay on top, face below, with round bouncy pink-highlight captions and a progress bar.",
     "settings": _p("bubble", layout="split_bottom", ratio=0.4, caption_pos="split", progress=True, hook="off")},
    {"letter": "I", "name": "TikTok", "sites": ["all"],
     "why": "Black text on white boxes, normal case - the look of text typed in the TikTok app. Feels native, "
            "not edited.",
     "settings": _p("tiktok", layout="split_top", ratio=0.4, caption_pos="lower", hook_style="box", hook="off")},
    {"letter": "J", "name": "Neon", "sites": ["all"],
     "why": "Glowing cyan captions, face in a bubble over the whole game picture on a blurred background, and a "
            "slow push-in.",
     "settings": _p("neon", layout="face_bubble", game_mode="fit_blur", zoom="push", caption_pos="center", hook="off")},
    {"letter": "K", "name": "Rainbow", "sites": ["all"],
     "why": "Two big words at a time in a new colour every time, bouncing in, plus zoom-ins on the big moments "
            "and a progress bar. Maximum energy.",
     "settings": _p("rainbow", layout="split_top", ratio=0.33, zoom="punch", progress=True, caption_pos="split", hook_style="red", hook="off")},
    {"letter": "L", "name": "Big Words", "sites": ["all"],
     "why": "Normal-size captions where the key words (shouts, numbers, swears, hype words) blow up big in red. "
            "Small face, lots of gameplay.",
     "settings": _p("big_word", layout="split_top", ratio=0.33, caption_pos="split", hook="off")},
    {"letter": "M", "name": "Story", "sites": ["all"],
     "why": "Proper subtitles like a long-form gaming channel: full sentences in normal case, each person in "
            "their own colour, sounds in small brackets (laughing), (explosion). No pauses cut.",
     "settings": _p("story", layout="split_top", ratio=0.4, caption_pos="lower",
                    cut_pauses="off", hook="off")},
    # Dec 2026: the looks clipping apps (OpusClip, Submagic, StreamLadder, Eklipse) lead with. Their layout advice:
    # start from a 1/3 face, 2/3 gameplay stack, and keep the words in the middle of the frame.
    {"letter": "N", "name": "Hormozi", "sites": ["all"],
     "why": "Two stacked lines of heavy white capitals, the spoken word yellow and the key word green and a bit "
            "bigger. 1/3 face, 2/3 gameplay, with a progress bar. The most copied caption look right now.",
     "settings": _p("hormozi", layout="split_top", ratio=0.33, caption_pos="split", progress=True,
                    hook_style="box", hook="off")},
    {"letter": "O", "name": "Beast", "sites": ["all"],
     "why": "Chunky rounded letters two words at a time, bouncing in, yellow on the spoken word and red on the "
            "big ones, with zoom-ins on the loud moments. Made for reactions.",
     "settings": _p("mrbeast", layout="split_top", ratio=0.33, zoom="punch", caption_pos="split",
                    hook_style="red", hook="off")},
    {"letter": "P", "name": "Gamer Glow", "sites": ["all"],
     "why": "Tall neon captions that glow cyan, key words in magenta, sliding up. Gameplay fills the screen with "
            "the streamer in a bubble and a slow push-in. Best for big plays.",
     "settings": _p("gamer_glow", layout="face_bubble", zoom="push", caption_pos="center", hook_style="box",
                    hook="off")},
]


def sites_text(p):
    return ", ".join(SITE_NAMES.get(x, x) for x in (p.get("sites") or ["all"]))


def fits(p, platform):
    sites = p.get("sites") or ["all"]
    return "all" in sites or platform in sites


# names the ready-made presets had before (renamed in place, so accounts keep theirs)
RENAMED = {'Karaoke + bar': 'Karaoke', 'Calm subtitles': 'Subtitles', 'Face bubble': 'Face Bubble', "Who's talking": "Who's Talking", 'Slow push-in': 'Push-in', 'Punch-in zooms': 'Punch-in', 'Game on top': 'Game on Top', 'TikTok classic': 'TikTok', 'Neon bubble': 'Neon', 'Rainbow hype': 'Rainbow', 'Big words': 'Big Words', 'Story subtitles': 'Story'}


STARTERS_REV = 5   # bump when the ready-made recipes change; untouched ready-made presets get the new ones
# 5: People talking = Same colour
TITLE_OFF_REV = 4  # from this one on, no ready-made look puts a title over the first seconds (even one you changed)


def removed_names():
    """Names of the ready-made looks that were removed (under every name they've had)."""
    out = {str(x.get("name")) for x in (load_json(REMOVED_FILE, []) or []) if isinstance(x, dict)}
    return out | {RENAMED[n] for n in out if n in RENAMED} | {k for k, v in RENAMED.items() if v in out}


def remove(letter):
    """Remove a look. A ready-made one is remembered as removed, so updates don't put it back."""
    items = load()
    gone = [p for p in items if p["letter"] == letter]
    items = [p for p in items if p["letter"] != letter]
    save(items)
    if gone and is_ready_made(gone[0]):
        rec = [x for x in (load_json(REMOVED_FILE, []) or []) if isinstance(x, dict)]
        rec.append({"letter": letter, "name": gone[0].get("name")})
        save_json(REMOVED_FILE, rec)
    return items


def load():
    data = load_json(FILE, None)
    removed = removed_names()
    if not isinstance(data, list) or (not removed and {p.get("name") for p in data} <= OLD_STARTERS):
        data = [dict(p, settings=dict(p["settings"]), rev=STARTERS_REV) for p in STARTERS]   # first run / old set
        save(data)
    elif any(p.get("rev", 1) < STARTERS_REV and p.get("name") in {x["name"] for x in STARTERS} for p in data):
        by_name = {x["name"]: x for x in STARTERS}
        for p in data:
            st = by_name.get(p.get("name"))
            if st and p.get("rev", 1) < STARTERS_REV and not p.get("edited"):
                kept = {k: v for k, v in (p.get("settings") or {}).items() if k in ("stream_chat", "chat_theme")}
                p["settings"] = dict(st["settings"], **kept)     # (stream chat came from the old Settings switch)
                p["why"] = st["why"]
            elif st and p.get("rev", 1) < TITLE_OFF_REV:
                p["settings"] = dict(p.get("settings") or {}, hook="off")
            p["rev"] = STARTERS_REV
        save(data)
    elif any(p.get("name") in RENAMED for p in data):
        for p in data:
            p["name"] = RENAMED.get(p.get("name"), p.get("name"))
        save(data)
    elif {p.get("name") for p in data} & {st["name"] for st in STARTERS}:
        # the ready-made set from an earlier version: add any new ready-made ones in their own letters
        used, have = {p["letter"] for p in data}, {p.get("name") for p in data}
        added = False
        for st in STARTERS:
            if st["name"] in have or st["name"] in removed:
                continue
            letter = st["letter"] if st["letter"] not in used else next_letter(data, LETTERS[:16])
            if letter:   # a letter someone already uses for their own preset is left alone
                data.append(dict(st, letter=letter, settings=dict(st["settings"]), rev=STARTERS_REV))
                used.add(letter)
                added = True
        if added:
            save(data)
    elif not any(p.get("sites") for p in data) and not removed:   # someone's own presets: add the site recipes
        have = {p.get("name") for p in data}
        for st in STARTERS:
            letter = next_letter(data)
            if letter and st["name"] not in have:
                data.append(dict(st, letter=letter, settings=dict(st["settings"])))
        save(data)
    _fill_new_keys(data)
    off = FILE.with_name("presets_chat_off.done")
    if not off.exists():                                   # once: the stream's chat starts off in every look
        for p in data:
            p["settings"] = dict(p.get("settings") or {}, stream_chat="off")
        save(data)
        try:
            off.write_text("1", encoding="utf-8")
        except OSError:
            pass
    done = FILE.with_name("presets_same_colour.done")
    if not done.exists():                                  # once: every look starts on Same colour (yours too)
        for p in data:
            p["settings"] = dict(p.get("settings") or {}, people="off")
        save(data)
        try:
            done.write_text("1", encoding="utf-8")
        except OSError:
            pass
    return sorted([p for p in data if p.get("letter") in LETTERS], key=lambda p: p["letter"])


def _fill_new_keys(data):
    """Looks saved before 'Stream chat' was a look setting get it. It used to be one switch for every reel
    (Settings → Videos → Show stream chat in reels): someone who'd turned that off gets it off in every look."""
    todo = [p for p in data if "stream_chat" not in (p.get("settings") or {})]
    # a My Style made before People talking defaulted to Same colour, never set by hand (saving sets it)
    mine = [p for p in data if p.get("name") == MY_STYLE and "people" not in (p.get("settings") or {})]
    if not todo and not mine:
        return
    for p in todo:
        p["settings"] = dict(p.get("settings") or {}, stream_chat="off")      # off unless turned on
    for p in mine:
        p["settings"] = dict(p.get("settings") or {}, people="off")
    save(data)


def is_ready_made(p):
    """One of the looks that come with Chimpanzee (under any name it's had)."""
    return bool(p) and (p.get("name") in {x["name"] for x in STARTERS} or p.get("name") in RENAMED
                        or p.get("name") in OLD_STARTERS)


def ensure_my_style(settings):
    """Everyone starts with one look of their own, "My Style". Runs once. A fresh install gets a copy of
    the ★ ready-made look (A · Tall Yellow) and it becomes the ★ default; someone updating who has only
    ready-made looks gets a copy of their ★ look (made the ★ one only if that was a ready-made look).
    Anyone with a look of their own already is left as they are. Returns the new letter, or None."""
    if settings.get("my_style_done"):
        return None
    items = load()
    settings.set("my_style_done", True)
    if any(not is_ready_made(p) for p in items):
        return None
    src = get(settings.get("default_preset") or "", items) or get("A", items) or (items[0] if items else None)
    used = {p["letter"] for p in items}
    # after the ready-made letters, so nothing an account or an old post points at changes meaning
    after = max((LETTERS.index(x) for x in used if x in LETTERS), default=-1) + 1
    letter = next((x for x in LETTERS[after:] if x not in used), None) or next_letter(items)
    if not letter:
        return None
    items.append({"letter": letter, "name": MY_STYLE, "why": "Your own look. Change anything, then Save.",
                  "settings": dict((src or {}).get("settings") or {}), "edited": True})
    save(items)
    if src is None or is_ready_made(src):
        settings.set("default_preset", letter)
    return letter


def save(items):
    save_json(FILE, sorted(items, key=lambda p: p["letter"]))


def get(letter, items=None):
    return next((p for p in (items if items is not None else load()) if p["letter"] == letter), None)


def next_letter(items, letters=LETTERS):
    used = {p["letter"] for p in items}
    return next((x for x in letters if x not in used), None)


def new(items, name=None, settings=None):
    letter = next_letter(items)
    if not letter:
        raise RuntimeError(f"There are already {len(LETTERS)} looks (A to Z).")
    p = {"letter": letter, "name": name or f"Preset {letter}", "settings": dict(settings or {})}
    items.append(p)
    save(items)
    return p


def label(p):
    return f"{p['letter']} · {p['name']}" if p else "No preset (clip's own settings)"


def suggest_for(account, accounts, items=None, default=None):
    """A new account gets the ★ default look (My Style) unless another account on the same site already
    uses it; then the first preset not already used by another account on the same site, so two YouTube
    accounts end up on different looks without any setup."""
    items = items if items is not None else load()
    taken = {a.get("preset") for a in accounts if a is not account and a["platform"] == account["platform"]}
    if default and default not in taken and get(default, items):
        return default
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
