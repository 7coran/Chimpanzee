"""A/B tests: render 2-3 versions of a clip that differ in ONE thing, post them,
record how each did, and keep score of what wins.

What gets tested follows how the short-form feeds rank videos right now:
the first 1-3 seconds decide whether people swipe away, and how much of the
video they watch (and whether it loops) decides how far it's pushed. So the
presets test the opening (cold open, hook title, dead air) first, then the look.
"""
import copy
import time
import uuid

from . import edit as edit_mod, paths
from .util import load_json, save_json

TESTS_FILE = paths.CONFIG_DIR / "ab_tests.json"

# metric key -> (label, help, platforms that show it)
METRICS = {
    "views": ("Views", "Plays shown in the app's stats", "all"),
    "hook": ("Stayed %", "YouTube: 'Viewed vs swiped away' (viewed %). Others: % still watching at 3 s", "all"),
    "watched": ("Avg watched %", "Average percentage viewed / completion rate", "all"),
    "likes": ("Likes", "", "all"),
    "comments": ("Comments", "", "all"),
    "shares": ("Shares", "Shares + sends", "all"),
    "saves": ("Saves", "Saves / favourites", "all"),
    "follows": ("Follows", "New followers/subscribers from this video", "all"),
}

PRESETS = {
    "cold_open": {
        "name": "Opening: start on the best moment",
        "why": "The first seconds decide the swipe. B opens with the loudest/funniest bit, then plays the clip.",
        "variable": "Best bit first",
    },
    "hook_text": {
        "name": "Opening: a title over the first seconds",
        "why": "A big title for the first 2.5 s gives people a reason to stay. B adds one.",
        "variable": "Title on the video",
    },
    "dead_air": {          # retired: an A/B version never cuts the clip (kept so older tests still show)
        "name": "Pace: cut the silences",
        "why": "Pauses are where people swipe; a tight end also loops better. B starts on the first word "
               "and cuts silences over 0.7 s.",
        "variable": "Silences", "retired": True,
    },
    "max_retention": {
        "name": "Everything for retention",
        "why": "B stacks the tricks that keep people watching without cutting anything: a preview of the best bit "
               "first, then the whole clip, with a title over the opening.",
        "variable": "Retention package",
    },
    "caption_style": {
        "name": "Caption style",
        "why": "Captions carry comedy with the sound off. B uses another style.",
        "variable": "Caption style",
    },
    "layout": {
        "name": "Frames: swap top and bottom",
        "why": "Face on top or gameplay on top. B swaps them over - the frames themselves stay exactly as you "
               "picked them.",
        "variable": "Layout",
    },
    "custom": {"name": "Custom (set each version yourself)", "why": "", "variable": "Custom"},
}


# ------------------------------------------------------------------ mixed versions
# Every version a little different, the clip itself never touched: its own captions font/style, where the captions
# sit, which frame is on top, how the title on the video looks, a progress bar or not - and a preview of the best
# bit before the clip on one of them. Timing, cuts, speed and the frames themselves stay exactly as they are.
MIX_STYLES = ["bold_pop", "highlight_box", "beast", "one_word", "condensed", "comic", "karaoke", "minimal", "bubble",
              "tiktok", "neon", "rainbow", "big_word", "hormozi", "mrbeast", "green_box", "gamer_glow", "spotlight"]
MIX_POS = ["split", "lower", "upper"]
MIX_HOOK = ["box", "red", "bold"]


def _sig(ch):
    return tuple(sorted((k, str(v)) for k, v in ch.items()))


def mix(project, styles, n, rng=None, preview=True):
    """n sets of changes, all different from each other (and from the clip as it is)."""
    import random
    rng = rng or random.Random()
    have = {x["id"] for x in (styles or [])}
    pool = [x for x in MIX_STYLES if x in have or not have]
    cur = project.get("style_id") or "bold_pop"
    pool = [x for x in pool if x != cur] or [cur]
    rng.shuffle(pool)
    lay = (project.get("layout") or {}).get("type")
    can_swap = lay in ("split_top", "split_bottom")
    swaps = [i % 2 == 1 for i in range(n)]          # about half with the frames swapped
    rng.shuffle(swaps)
    hook = bool((edit_mod.settings_of(project).get("hook_text") or "").strip())
    hl = None
    if preview and n >= 2:
        try:
            hl = edit_mod.find_highlight(project)
        except Exception:
            hl = None
    with_preview = rng.randrange(n) if hl else -1    # a preview of the best bit on one of them
    spots = (MIX_POS * n)[:n]
    rng.shuffle(spots)
    out, seen = [], {_sig({})}
    for i in range(n):
        for tries in range(30):
            ch = {"style_id": pool[(i + tries) % len(pool)]}
            if can_swap:          # where the captions sit (split layouts only)
                pos = spots[i] if not tries else rng.choice(MIX_POS)
                if pos != (project.get("caption_pos") or "split"):
                    ch["caption_pos"] = pos
            if can_swap and swaps[i]:
                ch["layout.type"] = "split_bottom" if lay == "split_top" else "split_top"
            if hook:
                ch["edit.hook_style"] = rng.choice(MIX_HOOK)
            if rng.random() < 0.35:
                ch["edit.progress"] = True
            if i == with_preview:
                ch["edit.cold_open"] = list(hl)
            ch = keep_clip_changes(ch, project)
            if _sig(ch) not in seen:
                break
        seen.add(_sig(ch))
        out.append(ch)
    return out


def keep_clip_changes(changes, project):
    """A version's changes, minus anything that would cut the clip or change its frames (see sticky.keep_clip)."""
    from . import sticky
    return sticky.keep_clip(changes, project)


def load_tests():
    data = load_json(TESTS_FILE, [])
    return [t for t in data if isinstance(t, dict) and t.get("id")]


def save_tests(tests):
    save_json(TESTS_FILE, tests)


def apply(project, changes):
    """Project copy with a variant's changes applied (dotted keys go into sub-dicts)."""
    p = copy.deepcopy(project)
    for key, val in (changes or {}).items():
        if "." in key:
            top, sub = key.split(".", 1)
            d = p.setdefault(top, {}) or {}
            p[top] = d
            d[sub] = val
        else:
            p[key] = val
    lay_keys = [k for k in (changes or {}) if k.startswith("layout.")]
    swap_only = lay_keys == ["layout.type"] and {changes["layout.type"], (project.get("layout") or {}).get("type")} \
        <= {"split_top", "split_bottom"}       # top <-> bottom: same panel sizes, so the picked frames stay as they are
    if lay_keys and not swap_only and p.get("info") and p.get("layout"):
        from . import project as projmod   # new face size / layout: reshape the crops so nothing is stretched
        projmod.refresh_boxes(p)
    return p


def describe(changes, styles=None):
    if not changes:
        return "As it is"
    bits = []
    for k, v in changes.items():
        if k == "edit.cold_open" and v:
            bits.append(f"preview of {v[0]:.1f}–{v[1]:.1f}s first")
        elif k == "edit.hook_text" and v:
            bits.append(f"title “{v}”")
        elif k == "edit.tight" and v:
            bits.append("tight start/end")
        elif k == "edit.cut_pauses" and v:
            bits.append("pauses cut")
        elif k == "style_id":
            name = next((s["name"] for s in (styles or []) if s["id"] == v), v)
            bits.append(f"captions: {name}")
        elif k == "layout.type":
            from .layout import LAYOUTS
            bits.append(LAYOUTS.get(v, v))
        elif k == "layout.ratio":
            bits.append(f"face {int(float(v) * 100)}%")
        elif k == "title":
            bits.append(f"title “{v}”")
        elif k == "caption_pos":
            bits.append({"split": "captions in the middle", "lower": "captions low", "upper": "captions high",
                         "center": "captions centred"}.get(v, f"captions {v}"))
        elif k == "edit.hook_style" and v:
            bits.append({"box": "white title box", "red": "red title box", "bold": "big bold title"}.get(v, f"{v} title"))
        elif k == "edit.progress" and v:
            bits.append("progress bar")
    return ", ".join(bits) or "As it is"


def make_test(project, preset, styles, hook_text="", alt_style=None, alt_layout=None, third=False):
    """Build a test with variants for a preset. Returns the test dict."""
    base_edit = edit_mod.settings_of(project)
    variants = [{"id": "A", "label": "A", "changes": {}}]
    b = {}
    if preset == "cold_open":
        hl = edit_mod.find_highlight(project)
        if not hl:
            raise RuntimeError("Couldn't find a stand-out moment in this clip (it may be too short).")
        b = {"edit.cold_open": list(hl)}
    elif preset == "hook_text":
        b = {"edit.hook_text": hook_text or (project.get("title") or project["name"])[:60]}
    elif preset == "dead_air":
        raise RuntimeError("Cutting the silences isn't an A/B test any more: a version never cuts the clip.")
    elif preset == "max_retention":
        hl = edit_mod.find_highlight(project)
        b = {"edit.hook_text": hook_text or (project.get("title") or project["name"])[:60]}
        if hl:
            b["edit.cold_open"] = list(hl)
    elif preset == "caption_style":
        cur = project.get("style_id") or "bold_pop"
        b = {"style_id": alt_style or ("one_word" if cur != "one_word" else "bold_pop")}
    elif preset == "layout":
        lay = project["layout"]
        if alt_layout:
            b = dict(alt_layout)
        elif lay["type"] in ("split_top", "split_bottom"):
            b = {"layout.type": "split_bottom" if lay["type"] == "split_top" else "split_top"}
        else:
            raise RuntimeError("Swapping the frames needs a clip with the face and gameplay one above the other.")
    b = keep_clip_changes(b, project)
    variants.append({"id": "B", "label": "B", "changes": b})
    if third:
        variants.append({"id": "C", "label": "C", "changes": dict(b)})
    # keep anything the clip already has that the test isn't about
    _ = base_edit
    return {
        "id": uuid.uuid4().hex[:10], "pid": project["id"], "clip": project["name"], "preset": preset,
        "name": f"{project['name']} — {PRESETS[preset]['name']}", "variable": PRESETS[preset]["variable"],
        "created": time.time(), "status": "draft", "variants": variants, "winner": None, "notes": "",
        "check_after_hours": 48,
    }


# ------------------------------------------------------------------ scoring
RATES = {"shares": ("shares", "saves"), "engage": ("likes", "comments"), "follows": ("follows",)}


def _has(m, k):
    return m.get(k) not in (None, "")


def scores(test):
    """Score each variant 0-100 from what's been entered.
    Weights follow the current ranking signals: how much people watch (40%), whether
    they stay past the opening (30%), shares/saves (15%), likes/comments (10%), follows (5%).
    Only numbers every version has count: a site that doesn't show its shares isn't a video nobody shared."""
    vs = test["variants"]
    mets = [v.get("metrics") or {} for v in vs]
    parts = {"watched": 0.40, "hook": 0.30, "shares": 0.15, "engage": 0.10, "follows": 0.05}
    raw = {}
    with_any = [m for m in mets if any(_has(m, k) for k in METRICS)]
    if not with_any:
        return [None] * len(vs)
    for key in parts:
        if key in RATES:
            ks = [k for k in RATES[key] if all(_has(m, k) for m in with_any)]
            if not ks or not all(m.get("views") for m in with_any):
                continue
            vals = [1000.0 * sum(m[k] for k in ks) / m["views"] if m in with_any else None for m in mets]
        else:
            if not all(_has(m, key) for m in with_any):
                continue
            vals = [float(m[key]) / 100 if _has(m, key) else None for m in mets]
        if key not in ("watched", "hook"):
            top = max(x for x in vals if x is not None) or 1.0
            vals = [None if x is None else x / top for x in vals]
        raw[key] = vals
    if not raw:
        return [None] * len(vs)
    out = []
    for i in range(len(vs)):
        tot = wsum = 0.0
        for key, vals in raw.items():
            if vals[i] is not None:
                tot += parts[key] * vals[i]
                wsum += parts[key]
        out.append(round(100 * tot / wsum, 1) if wsum else None)
    return out


def verdict(test, min_views=300):
    """Plain-English result: who's ahead, and whether there's enough data."""
    sc = scores(test)
    vs = test["variants"]
    if not any(_has(v.get("metrics") or {}, k) for v in vs for k in METRICS):
        return None, "No results entered yet."
    views = [(v.get("metrics") or {}).get("views") or 0 for v in vs]
    ranked = sorted([(s, i) for i, s in enumerate(sc) if s is not None], reverse=True)
    if min(views) < min_views:
        ahead = f" {vs[ranked[0][1]]['label']} is ahead so far." if len(ranked) > 1 else ""
        return None, (f"Too early: wait until every version has {min_views}+ views "
                      f"(lowest has {min(views)}).{ahead}")
    if not ranked:
        return None, "Can't compare them yet: the sites don't show the same numbers for every version. " \
                     "Open the test to type in what's missing."
    best_s, best_i = ranked[0]
    if len(ranked) > 1:
        second = ranked[1][0]
        if best_s - second < max(2.0, best_s * 0.05):
            return None, f"Too close to call ({best_s} vs {second}). Run it again on another clip."
    return vs[best_i]["id"], f"{vs[best_i]['label']} wins with {best_s} (" + \
        ", ".join(f"{v['label']} {s}" for v, s in zip(vs, sc) if s is not None) + ")."


def learnings(tests):
    """What has won so far, grouped by what was tested."""
    out = {}
    for t in tests:
        if not t.get("winner"):
            continue
        var = t.get("variable", "Custom")
        d = out.setdefault(var, {"tests": 0, "b_wins": 0, "a_wins": 0})
        d["tests"] += 1
        if t["winner"] == "A":
            d["a_wins"] += 1
        else:
            d["b_wins"] += 1
    return out


# ------------------------------------------------------------------ one-click tests
QUICK_ORDER = ["cold_open", "hook_text", "caption_style", "layout", "max_retention"]


def suggest_preset(tests):
    """What to test next: whatever has been tested least (so every lesson gets learnt), openings first."""
    done = {}
    for t in tests:
        done[t.get("preset")] = done.get(t.get("preset"), 0) + 1
    return min(QUICK_ORDER, key=lambda k: (done.get(k, 0), QUICK_ORDER.index(k)))


def _posted_at(post):
    try:
        return time.mktime(time.strptime(post["posted"][:16], "%Y-%m-%d %H:%M"))
    except (KeyError, ValueError, TypeError):
        return post.get("due") or 0


def next_step(test, rendering=False):
    """(key, plain-English next step) for a test: render / rendering / post / posting / wait / results / winner /
    done."""
    vs = test["variants"]
    if test.get("winner"):
        return "done", f"Done: {test['winner']} won"
    if any(v.get("metrics") for v in vs):
        auto, _ = verdict(test)
        return "winner", ("Pick the winner" if auto else "Add more results, or pick the winner")
    posts = [p for v in vs for p in v.get("posts", [])]
    if rendering or any(v.get("waiting_render") for v in vs):
        return "rendering", "Rendering…" + (" then posting" if posts else "")
    if posts:
        if any(p.get("status") in ("scheduled", "queued", "posting") for p in posts):
            due = [p.get("due", 0) for p in posts if p.get("status") == "scheduled"]
            if due and min(due) > time.time() + 60:
                return "posting", f"Next post in {(min(due) - time.time()) / 3600:.0f} h"
            return "posting", "Posting…"
        last = max(_posted_at(p) for p in posts)
        wait = float(test.get("check_after_hours", 48)) * 3600 - (time.time() - last)
        if wait > 0:
            return "wait", f"Check results in {wait / 3600:.0f} h"
        return "results", "Enter results"
    if rendering or any(v.get("waiting_render") for v in vs):
        return "rendering", "Rendering…"
    if all(v.get("output") for v in vs):
        return "post", "Post the versions"
    return "render", "Render the versions"


def plan_posts(test, accounts, review=True, gap_hours=24.0):
    """Spread the versions over the ticked accounts as fairly as possible.

    2+ accounts: account i gets version i (at the same time - fairest). 1 account: every version goes there,
    as Instagram Trial Reels at once, or a gap apart elsewhere."""
    vs = test["variants"]
    now = time.time()
    if not accounts:
        return 0
    n = 0
    if len(accounts) >= 2:
        for i, a in enumerate(accounts):
            v = vs[i % len(vs)]
            v.setdefault("posts", []).append({"account": a["id"], "platform": a["platform"], "label": a["label"],
                                              "trial": a["platform"] == "instagram", "due": now,
                                              "status": "scheduled", "review": review})
            n += 1
    else:
        a = accounts[0]
        trial = a["platform"] == "instagram"
        for j, v in enumerate(vs):
            v.setdefault("posts", []).append({"account": a["id"], "platform": a["platform"], "label": a["label"],
                                              "trial": trial, "due": now if trial else now + j * gap_hours * 3600,
                                              "status": "scheduled", "review": review})
            n += 1
    test["status"] = "posted"
    return n
