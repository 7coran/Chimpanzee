"""Look for clips (in the window): every clip on a channel in a time range, with who clipped it, views, length
and age. Tick the good ones, then get them (and post them) in one go. Was the classic ClipFinder window."""
from .. import importer

CACHE = {}     # (channel, hours) -> clips


def listing(app, bridge, channel, hours, refresh=False):
    """Runs on the request's own thread (it asks Twitch)."""
    ch = importer.channel_name(channel or "")
    if not ch:
        return {"error": "Type the Twitch channel on Home first.", "clips": []}
    key = (ch, int(hours))
    if refresh or key not in CACHE:
        try:
            CACHE[key] = importer.list_twitch_all(ch, int(hours))
        except Exception as e:
            return {"error": str(e)[:200], "clips": [], "channel": ch}
    clips = CACHE[key]
    done = importer.load_imported()             # what's been got since the list was made
    for c in clips:
        c["imported"] = c["key"] in done
    stars = importer.stars([c for c in clips if not c.get("imported")])
    out = [{"key": c["key"], "title": c.get("title", ""), "by": c.get("by") or "", "by_login": c.get("by_login") or "",
            "game": c.get("game") or "",
            "views": c.get("views") or 0, "dur": c.get("duration") or 0, "created": c.get("created") or 0,
            "ago": importer.ago(c.get("created")), "imported": bool(c.get("imported")), "url": c.get("url", ""),
            "star": stars.get(c["key"], ""), "score": importer.score(c)} for c in clips]
    note = ""
    if clips and not any(c.get("by") for c in clips):
        note = "Twitch didn't say who made them this time."
    me = bridge.call(lambda: app.home.me.get().strip().lstrip("@").lower()) if bridge else ""
    who = bridge.call(lambda: app.home.clipper.get().strip()) if bridge else ""
    return {"channel": ch, "clips": out, "note": note, "me": me, "clipper": who,
            "best_n": int(app.settings.get("import_limit") or 5),
            "ranges": [[n, h] for n, h in importer.RANGES], "hours": int(hours)}


def best(channel, hours, n, by=""):
    clips = CACHE.get((importer.channel_name(channel), int(hours))) or []
    clips = [c for c in clips if importer.made_by(c, by)]
    return [c["key"] for c in importer.pick_best(clips, int(n))]


def get(app, channel, hours, keys, post):
    clips = CACHE.get((importer.channel_name(channel), int(hours))) or []
    items = [c for c in clips if c["key"] in set(keys)]
    if not items:
        raise ValueError("Tick at least one clip.")
    home = app.home
    if home.running:
        raise ValueError("Another import is running - try again when it's done.")
    home.start(bool(post), items=items)
    return {"started": len(items)}
